"""Step 14: how fast the edge decays with latency, on both test sets.

The pre-registered tests only looked at 0 ms and 100 ms. This reruns the
holdout's per-segment procedure at more latencies, on the BTCUSDT holdout
segments and on the ETHUSDT test segments (same cutoffs, same 30-minute
rule, ETH order sizes from step 12), and reports for each latency:

  adaptive vs take     IS(take) - IS(adaptive)
  forecast value       IS(no forecast) - IS(adaptive)

with the mean, a per-parent t-stat and a t-stat on the segment means.
It is exploratory: none of these latencies beyond 0 and 100 ms were
pre-registered, so the curve is a description, not a test.

Usage:
  python scripts/14_latency_decay.py --btc-dir data/raw/holdout --eth-dir data/raw/eth
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

LATENCIES = (0, 10, 25, 50, 100, 250, 500)
OUT = config.RESULTS_DIR / "latency"
FIG = ROOT / "docs" / "latency_decay.png"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def _t(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 1 else np.nan


def run_symbol(h, raw_dir: str, pattern: str, cutoff_ms: int) -> pd.DataFrame:
    parts = []
    for f in sorted(Path(raw_dir).glob(pattern)):
        r = h.run_segment(f, cutoff_ms)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        print(f"used {f.name}")
        parts.append(r.assign(segment=f.stem))
    return pd.concat(parts, ignore_index=True)


def summarise(pp: pd.DataFrame, symbol: str) -> pd.DataFrame:
    rows = []
    for L, d in pp.groupby("latency_ms"):
        for gap, base in (("adaptive vs take", "is_take"),
                          ("forecast value", "is_no_signal")):
            diff = d[base] - d.is_adaptive
            seg = diff.groupby(d.segment).mean().to_numpy()
            rows.append({"symbol": symbol, "latency_ms": int(L), "gap": gap,
                         "n_parents": int(diff.notna().sum()), "n_segments": len(seg),
                         "mean_bps": float(diff.mean()), "t_stat": _t(diff.to_numpy()),
                         "segment_t": _t(seg), "segments_positive": int((seg > 0).sum())})
    return pd.DataFrame(rows)


def plot(res: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharex=True)
    for ax, gap in zip(axes, ("adaptive vs take", "forecast value")):
        for symbol, colour in (("BTCUSDT", "#1f6feb"), ("ETHUSDT", "#d1495b")):
            d = res[(res.symbol == symbol) & (res.gap == gap)].sort_values("latency_ms")
            se = d.mean_bps / d.t_stat
            x = d.latency_ms.replace(0, 1)          # log axis: plot 0 ms at 1 ms
            ax.plot(x, d.mean_bps, "o-", color=colour, label=symbol)
            ax.fill_between(x, d.mean_bps - 2 * se, d.mean_bps + 2 * se,
                            color=colour, alpha=0.15, linewidth=0)
        ax.axhline(0, color="grey", linewidth=0.8)
        ax.set_xscale("log")
        ax.set_xticks([1, 10, 25, 50, 100, 250, 500])
        ax.set_xticklabels(["0", "10", "25", "50", "100", "250", "500"])
        ax.set_xlabel("one-way latency (ms)")
        ax.set_title({"adaptive vs take": "Adaptive vs market orders",
                      "forecast value": "Value of the forecast"}[gap])
    axes[0].set_ylabel("shortfall saved (bps), ±2 s.e.")
    axes[0].legend(frameon=False)
    fig.tight_layout()
    FIG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG, dpi=150)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--btc-dir", default=str(config.RAW_DIR / "holdout"))
    ap.add_argument("--eth-dir", default=str(config.RAW_DIR / "eth"))
    args = ap.parse_args()

    h = _load("08_holdout_test.py")
    h.LATENCIES = LATENCIES
    btc = run_symbol(h, args.btc_dir, "btcusdt_*.jsonl", _ms(h.CUTOFF_UTC))

    eth_cfg = _load("12_second_symbol.py")
    config.PARENT_QTY, config.CHILD_QTY = eth_cfg.PARENT_QTY, eth_cfg.CHILD_QTY
    eth = run_symbol(h, args.eth_dir, "ethusdt_*.jsonl", _ms(eth_cfg.CUTOFF_UTC))

    res = pd.concat([summarise(btc, "BTCUSDT"), summarise(eth, "ETHUSDT")],
                    ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    res.to_csv(OUT / "latency_decay.csv", index=False)
    plot(res)
    pd.set_option("display.width", 200)
    print(res.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
