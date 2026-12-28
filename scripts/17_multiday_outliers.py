"""Step 17: post-hoc look at the multi-day test's outliers (NOT pre-registered).

The multi-day test (step 16) failed one of its six tests: on BTCUSDT the
forecast's own value (M3) came out at t = 1.7. Its per-parent spread was
dominated by a handful of parents where the adaptive strategy's shortfall was
53 to 1000 bps. The largest was traced by hand (README): during a burst of
188 sell prints (12.5 BTC) in 41 ms without a depth update, the simulated book,
which keeps only the best 50 levels, ran out of bids except a stray order 10%
below the mid, and the parent's deadline market order filled there. Step 18
reruns the week with every level kept.

This script does not change the test result. It shows how M1 to M3 move when
parents whose shortfall in any strategy is beyond a cut-off are left out, for
several cut-offs so no single one is picked, and lists the parents left out
at the loosest cut-off.

Usage:
  python scripts/17_multiday_outliers.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

IN = config.RESULTS_DIR / "multiday"
CUTS = (None, 100, 50, 20)          # max |shortfall| in any strategy, bps
COLS = ["is_take", "is_adaptive", "is_no_signal"]
TESTS = (("M1", 0, "is_take"), ("M2", 100, "is_take"), ("M3", 0, "is_no_signal"))


def _t(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def main() -> None:
    rows, worst = [], []
    for sym in ("BTCUSDT", "ETHUSDT"):
        d = pd.read_csv(IN / f"{sym.lower()}_per_parent.csv")
        m = d[COLS].abs().max(axis=1)
        for cut in CUTS:
            keep = pd.Series(True, index=d.index) if cut is None else (m.isna() | (m <= cut))
            for name, L, base in TESTS:
                x = d[keep & (d.latency_ms == L)]
                gap = x[base] - x.is_adaptive
                rows.append({"symbol": sym, "max_abs_is_bps": "none" if cut is None else cut,
                             "test": name, "latency_ms": L,
                             "parents_left_out": int((~keep & (d.latency_ms == L)).sum()),
                             "n_parents": int(gap.notna().sum()),
                             "mean_bps": float(gap.mean()), "t_stat": _t(gap),
                             "median_bps": float(gap.median())})
        out = d[(m > CUTS[1])].assign(max_abs_is_bps=m[m > CUTS[1]], symbol=sym)
        worst.append(out[["symbol", "segment", "parent_id", "latency_ms", *COLS, "max_abs_is_bps"]])
    res = pd.DataFrame(rows)
    res.to_csv(IN / "outlier_sensitivity.csv", index=False)
    w = pd.concat(worst, ignore_index=True).sort_values("max_abs_is_bps", ascending=False)
    w.to_csv(IN / "outliers_over_100bps.csv", index=False)
    pd.set_option("display.width", 200)
    print(res.to_string(index=False, float_format="%.3f"))
    print()
    print(w.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
