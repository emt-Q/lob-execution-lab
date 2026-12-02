"""Step 11: how much do the results lean on the pro-rata cancel assumption?

The queue model can't see who cancels, so it spreads cancels pro-rata over
the queue (see execution/queue_model.py). This reruns the holdout comparison
with the two extremes from execution/cancel_attribution.py:

  ahead   every cancel is in front of us  (most fills, optimistic)
  behind  every cancel is behind us       (fewest fills, pessimistic)

market_take never rests an order, so only the adaptive strategy (with and
without the forecast) changes between modes. If the gap over market orders
stays positive under "behind", the result doesn't depend on queue luck.

Usage:
  python scripts/11_cancel_bounds.py --raw-dir data/raw/holdout --min-minutes 30 --out results/holdout/cancel_bounds.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from analysis.experiments import _set_mix  # noqa: E402
from analysis.metrics import attach_markouts, parent_ledger  # noqa: E402
from data.loader import align_depths, build_market_events, load_jsonl  # noqa: E402
from execution.backtester import Backtester, generate_parent_schedule  # noqa: E402
from execution.cancel_attribution import MODES, AttributedQueueSimulator  # noqa: E402
from execution.strategies import STRATEGIES  # noqa: E402
from features.features import build_features  # noqa: E402
from model.predictor import MidPredictor  # noqa: E402

LATENCIES = (0, 100)
COLS = ["parent_id", "is_bps", "maker_qty", "taker_qty"]


def _run(events, predictor, store, schedule, name, latency, mode) -> pd.DataFrame:
    bt = Backtester(events, predictor, STRATEGIES[name](), latency)
    bt.queues = AttributedQueueSimulator(mode)
    bt.set_schedule(schedule)
    bt.run()
    attach_markouts(bt.fills, store)
    return parent_ledger(bt.parents, bt.fills, store)[COLS]


def per_parent_for_segment(path: Path, min_minutes: float) -> pd.DataFrame | str:
    snapshot, depths, trades = load_jsonl(str(path))
    depths, problems = align_depths(snapshot, depths)
    if problems or not depths:
        return f"sequence problems: {problems[:1]}"
    minutes = (depths[-1].ts - depths[0].ts) / 60_000
    if minutes < min_minutes:
        return f"too short ({minutes:.1f} min)"
    events = build_market_events(depths, trades)
    store = build_features(snapshot=snapshot, depths=depths, trades=trades)
    predictor = MidPredictor(store)
    schedule = generate_parent_schedule(
        config.N_PARENT_ORDERS, len(events), predictor.split,
        config.PARENT_HORIZON_EVENTS, config.RANDOM_SEED)
    out = []
    for L in LATENCIES:
        take = _run(events, predictor, store, schedule, "market_take", L, "pro_rata")
        take = take[["parent_id", "is_bps"]].rename(columns={"is_bps": "is_take"})
        for mode in MODES:
            adap = _run(events, predictor, store, schedule, "adaptive_signal", L, mode)
            _set_mix(predictor, 1.0)
            nosig = _run(events, predictor, store, schedule, "adaptive_signal", L, mode)
            _set_mix(predictor, 0.0)
            m = (take.merge(adap.rename(columns={"is_bps": "is_adaptive"}), on="parent_id")
                 .merge(nosig[["parent_id", "is_bps"]].rename(columns={"is_bps": "is_no_signal"}),
                        on="parent_id"))
            out.append(m.assign(latency_ms=L, mode=mode))
    return pd.concat(out, ignore_index=True)


def _t(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 1 else np.nan


def summarise(pp: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (L, mode), d in pp.groupby(["latency_ms", "mode"], sort=False):
        gap = d.is_take - d.is_adaptive
        fc = d.is_no_signal - d.is_adaptive
        seg = gap.groupby(d.segment).mean()
        filled = (d.maker_qty + d.taker_qty).replace(0, np.nan)
        rows.append({
            "latency_ms": int(L), "mode": mode, "n_parents": int(gap.notna().sum()),
            "adaptive_maker_share": float((d.maker_qty / filled).mean()),
            "adaptive_is_bps": float(d.is_adaptive.mean()),
            "gap_vs_take_bps": float(gap.mean()), "gap_t": _t(gap),
            "segments_positive": f"{int((seg > 0).sum())}/{seg.size}",
            "forecast_value_bps": float(fc.mean()), "forecast_t": _t(fc),
        })
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "holdout"))
    ap.add_argument("--min-minutes", type=float, default=30.0)
    ap.add_argument("--out", help="write the summary here")
    args = ap.parse_args()
    parts = []
    for f in sorted(Path(args.raw_dir).glob("*.jsonl")):
        r = per_parent_for_segment(f, args.min_minutes)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        parts.append(r.assign(segment=f.stem))
    res = summarise(pd.concat(parts, ignore_index=True))
    if args.out:
        res.to_csv(args.out, index=False)
    pd.set_option("display.width", 200)
    print(res.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
