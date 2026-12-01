"""Step 6: run the full study on every recorded Binance segment and pool it.

Each segment file written by `python -m data.binance_client` is a
self-contained, sequence-validated session (fresh snapshot, no gaps). The
pipeline (`run_all.run_session`) runs on each one independently: models are
fit on the first half of that segment and every backtest uses only its second
half. Results are then pooled:

  results/live/<segment>/...          per-segment CSVs (same as run_all)
  results/live/segments.csv           what each segment covers
  results/live/summary_pooled.csv     strategy x latency, pooled over parents
  results/live/signal_strength_pooled.csv
  results/live/condition_buckets_pooled.csv
  results/live/alpha_decay_pooled.csv
  results/live/model_evaluation_pooled.csv
  reports/figures/live/               the six figures on pooled results

Usage:
  python scripts/06_live_study.py                       # data/raw/live/*.jsonl
  python scripts/06_live_study.py --raw-dir path/to/segments --min-minutes 30
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from analysis.experiments import bucket_conditions, make_figures  # noqa: E402
from execution.strategies import STRATEGIES  # noqa: E402
from run_all import run_session  # noqa: E402

LIVE_RESULTS = config.RESULTS_DIR / "live"
LIVE_FIGURES = config.FIGURES_DIR / "live"


def _segment_minutes(path: Path) -> float:
    """Exchange-time span of a segment, read from its first and last events."""
    first = last = None
    with open(path) as f:
        for line in f:
            rec = json.loads(line)
            if rec["type"] == "snapshot":
                continue
            ts = rec["data"].get("E")
            if ts is not None:
                first = ts if first is None else first
                last = ts
    return 0.0 if first is None else (last - first) / 60_000


def _utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M")


def _t(x: pd.Series) -> float:
    x = x.dropna()
    if len(x) < 2 or x.std(ddof=1) == 0:
        return np.nan
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def pool_summary(runs: dict[str, dict]) -> pd.DataFrame:
    """Strategy x latency metrics pooled across segments.

    Shortfall, fees and net PnL are pooled over every parent order (paired
    with market_take on the same parent). Order-level metrics (fill
    probability, time-to-fill, markouts) are averaged across segments.
    """
    rows = []
    for latency in config.LATENCIES_MS:
        for name in STRATEGIES:
            pls, advs, seg_adv = [], [], []
            for seg, r in runs.items():
                pl = r["parent_ledgers"][(name, latency)].assign(segment=seg)
                pls.append(pl)
                if name != "market_take":
                    take = r["parent_ledgers"][("market_take", latency)]
                    m = pl.merge(take[["parent_id", "is_bps"]], on="parent_id",
                                 suffixes=("", "_take"))
                    d = m.is_bps_take - m.is_bps
                    advs.append(d)
                    seg_adv.append(d.mean())
            pl = pd.concat(pls, ignore_index=True)
            seg_rows = pd.DataFrame([
                r["summary"].query("strategy == @name and latency_ms == @latency")
                .iloc[0] for r in runs.values()])
            row = {
                "strategy": name, "latency_ms": latency,
                "n_segments": len(runs), "n_parents": int(pl.is_bps.notna().sum()),
                "implementation_shortfall_bps": pl.is_bps.mean(),
                "fees_bps": pl.fees_bps.mean(),
                "net_pnl_bps": -pl.net_cost_bps.mean(),
                "fill_probability": seg_rows.fill_probability.mean(),
                "ttf_ms_median": seg_rows.ttf_ms_median.median(),
                "maker_qty_fraction": seg_rows.maker_qty_fraction.mean(),
                "inventory_dev": seg_rows.inventory_dev.mean(),
            }
            for h in config.HORIZONS:
                row[f"markout{h}_ticks"] = seg_rows[f"markout{h}_ticks"].mean()
            if advs:
                d = pd.concat(advs, ignore_index=True)
                seg_adv = pd.Series(seg_adv)
                row.update({
                    "is_advantage_vs_take_bps": d.mean(),
                    "is_advantage_vs_take_t": _t(d),
                    "segments_beating_take": int((seg_adv > 0).sum()),
                    "is_advantage_t_across_segments": _t(seg_adv),
                })
            rows.append(row)
    return pd.DataFrame(rows)


def pool_signal_strength(runs: dict[str, dict],
                         pooled_summary: pd.DataFrame) -> pd.DataFrame:
    acc = pd.concat([r["accuracy_sweep"].assign(segment=s)
                     for s, r in runs.items()], ignore_index=True)
    take = {s: r["summary"].query("strategy == 'market_take'")
            .set_index("latency_ms").implementation_shortfall_bps
            for s, r in runs.items()}
    acc["beats_take"] = [row.implementation_shortfall_bps
                         < take[row.segment][row.latency_ms]
                         for row in acc.itertuples()]
    out = (acc.groupby(["signal_strength", "latency_ms"])
           .agg(implementation_shortfall_bps=("implementation_shortfall_bps",
                                              "mean"),
                net_pnl_bps=("net_pnl_bps", "mean"),
                segments_beating_take=("beats_take", "sum"),
                n_segments=("segment", "nunique"),
                forecast_sign_accuracy=("forecast_sign_accuracy", "mean"))
           .reset_index())
    out["signal_mix"] = 1.0 - out.signal_strength
    return out


def pool_alpha_decay(runs: dict[str, dict]) -> pd.DataFrame:
    a = pd.concat([r["alpha_decay"] for r in runs.values()], ignore_index=True)
    a["w_fill"] = a.fill_conditioned_ticks * a.n_fills
    g = a.groupby("signal_bucket", sort=False).agg(
        apparent_expected_ticks=("apparent_expected_ticks", "mean"),
        apparent_realized_ticks=("apparent_realized_ticks", "mean"),
        w_fill=("w_fill", "sum"), n_events=("n_events", "sum"),
        n_fills=("n_fills", "sum")).reset_index()
    g["fill_conditioned_ticks"] = g.w_fill / g.n_fills.replace(0, np.nan)
    return g.drop(columns="w_fill")[
        ["signal_bucket", "apparent_expected_ticks", "apparent_realized_ticks",
         "fill_conditioned_ticks", "n_events", "n_fills"]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "live"))
    ap.add_argument("--min-minutes", type=float, default=30.0,
                    help="skip segments shorter than this (too few events)")
    args = ap.parse_args()

    files = sorted(Path(args.raw_dir).glob("*.jsonl"))
    runs: dict[str, dict] = {}
    for f in files:
        minutes = _segment_minutes(f)
        if minutes < args.min_minutes:
            print(f"skip {f.name}: {minutes:.1f} min < {args.min_minutes}")
            continue
        print(f"\n=== {f.name} ({minutes:.1f} min) ===")
        try:
            runs[f.stem] = run_session(str(f), LIVE_RESULTS / f.stem,
                                       fig_dir=None, verbose=False)
        except ValueError as exc:  # sequence problems / too short
            print(f"skip {f.name}: {exc}")
    if not runs:
        raise SystemExit("no usable segments")

    segs = pd.DataFrame([{
        "segment": s, "start_utc": _utc(r["start_ts"]),
        "end_utc": _utc(r["end_ts"]),
        "minutes": (r["end_ts"] - r["start_ts"]) / 60_000,
        "n_events": r["n_events"], "n_depth": r["n_depth"],
        "n_trades": r["n_trades"], "mid_first": r["mid_first"],
        "mid_last": r["mid_last"],
        "mid_change_bps": (r["mid_last"] / r["mid_first"] - 1) * 1e4,
        "spread_ticks_mean": r["spread_ticks_mean"],
    } for s, r in runs.items()])
    LIVE_RESULTS.mkdir(parents=True, exist_ok=True)
    segs.to_csv(LIVE_RESULTS / "segments.csv", index=False)

    summary = pool_summary(runs)
    acc = pool_signal_strength(runs, summary)
    cond = pd.concat([r["condition_analysis"] for r in runs.values()],
                     ignore_index=True)
    cond_buckets = bucket_conditions(cond)
    alpha = pool_alpha_decay(runs)
    evaluation = (pd.concat([r["evaluation"] for r in runs.values()])
                  .groupby("horizon").mean(numeric_only=True).reset_index())

    summary.to_csv(LIVE_RESULTS / "summary_pooled.csv", index=False)
    acc.to_csv(LIVE_RESULTS / "signal_strength_pooled.csv", index=False)
    cond_buckets.to_csv(LIVE_RESULTS / "condition_buckets_pooled.csv",
                        index=False)
    alpha.to_csv(LIVE_RESULTS / "alpha_decay_pooled.csv", index=False)
    evaluation.to_csv(LIVE_RESULTS / "model_evaluation_pooled.csv", index=False)

    LIVE_FIGURES.mkdir(parents=True, exist_ok=True)
    make_figures(summary, acc, cond_buckets, alpha, LIVE_FIGURES)

    pd.set_option("display.width", 200)
    print("\n=== Segments ===")
    print(segs.to_string(index=False, float_format="%.2f"))
    print("\n=== Model evaluation (mean over segments) ===")
    print(evaluation.to_string(index=False, float_format="%.3f"))
    print("\n=== Pooled strategy x latency ===")
    cols = ["strategy", "latency_ms", "n_parents", "fill_probability",
            "markout5_ticks", "markout20_ticks", "implementation_shortfall_bps",
            "is_advantage_vs_take_bps", "is_advantage_vs_take_t",
            "segments_beating_take", "net_pnl_bps"]
    print(summary[cols].to_string(index=False, float_format="%.4f"))
    print(f"\nWritten to {LIVE_RESULTS} and {LIVE_FIGURES}")


if __name__ == "__main__":
    main()
