"""Step 9: block-bootstrap standard errors for the paired shortfall gaps.

The t-stats in the README treat the ~600 parent orders as independent. They
are not quite: parents in a segment are spaced evenly through the test half,
so neighbours see the same market moves, and a gap that persists for a while
gets counted many times. This script resamples whole blocks of consecutive
parents (circular block bootstrap, within each segment) and reports the
standard error, t-stat and 95% interval for several block lengths. If the
answer barely moves as the blocks get longer, the plain t-stat was fine.
It also reports segment_t: a t-stat on the per-segment mean gaps alone,
which treats each recording as one observation and makes no assumption
about dependence inside a segment.

Gaps reported (bps, positive = adaptive is better):
  adaptive vs take        IS(take) - IS(adaptive)
  forecast adds value     IS(no forecast) - IS(adaptive)

Input is a per-parent table with columns segment, parent_id, latency_ms,
is_take, is_adaptive, is_no_signal, as written by 08_holdout_test.py. For the
dev segments it can be built here from raw data with --raw-dir.

Usage:
  python scripts/09_block_bootstrap.py --per-parent results/holdout/per_parent.csv
  python scripts/09_block_bootstrap.py --raw-dir data/raw/live --save results/live/per_parent.csv
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BLOCKS = (1, 5, 10, 25)
N_BOOT = 5000
GAPS = {
    "adaptive vs take": ("is_take", "is_adaptive"),
    "forecast adds value": ("is_no_signal", "is_adaptive"),
}


def block_bootstrap_means(series_by_seg: list[np.ndarray], block: int,
                          n_boot: int, rng: np.random.Generator) -> np.ndarray:
    """Bootstrap distribution of the pooled mean.

    Each segment is resampled on its own with circular blocks of `block`
    consecutive parents, keeping its size, so segments keep their weight.
    """
    total = sum(len(x) for x in series_by_seg)
    sums = np.zeros(n_boot)
    for x in series_by_seg:
        n = len(x)
        if n == 0:
            continue
        b = min(block, n)
        k = int(np.ceil(n / b))
        starts = rng.integers(0, n, size=(n_boot, k))
        idx = (starts[:, :, None] + np.arange(b)[None, None, :]) % n
        idx = idx.reshape(n_boot, -1)[:, :n]
        sums += x[idx].sum(axis=1)
    return sums / total


def lag1_autocorr(series_by_seg: list[np.ndarray]) -> float:
    pairs = [(x[:-1], x[1:]) for x in series_by_seg if len(x) > 2]
    a = np.concatenate([p[0] for p in pairs]); b = np.concatenate([p[1] for p in pairs])
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


def analyse(per_parent: pd.DataFrame, n_boot: int = N_BOOT, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for gap, (base, strat) in GAPS.items():
        for L, d in per_parent.groupby("latency_ms"):
            d = d.sort_values(["segment", "parent_id"])
            diff = (d[base] - d[strat])
            ok = diff.notna()
            segs = [diff[ok & (d.segment == s)].to_numpy() for s in d.segment.unique()]
            x = np.concatenate(segs)
            mean = float(x.mean())
            naive_se = float(x.std(ddof=1) / np.sqrt(len(x)))
            row = {"gap": gap, "latency_ms": int(L), "n_parents": len(x),
                   "mean_bps": mean, "naive_t": mean / naive_se,
                   "lag1_autocorr": lag1_autocorr(segs)}
            seg_means = np.array([v.mean() for v in segs if len(v)])
            row["n_segments"] = len(seg_means)
            row["segment_t"] = (float(seg_means.mean() / (seg_means.std(ddof=1) / np.sqrt(len(seg_means))))
                                if len(seg_means) > 1 else float("nan"))
            for b in BLOCKS:
                boot = block_bootstrap_means(segs, b, n_boot, rng)
                se = float(boot.std(ddof=1))
                lo, hi = np.percentile(boot, [2.5, 97.5])
                row[f"t_block{b}"] = mean / se
                row[f"ci95_block{b}"] = f"[{lo:.3f}, {hi:.3f}]"
            rows.append(row)
    return pd.DataFrame(rows)


def per_parent_from_raw(raw_dir: str) -> pd.DataFrame:
    """Reuse the holdout script's per-segment runner (no cutoff) on dev data."""
    spec = importlib.util.spec_from_file_location(
        "holdout", ROOT / "scripts" / "08_holdout_test.py")
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    parts = []
    for f in sorted(Path(raw_dir).glob("*.jsonl")):
        r = h.run_segment(f, 0)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        parts.append(r.assign(segment=f.stem))
    return pd.concat(parts, ignore_index=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--per-parent")
    src.add_argument("--raw-dir")
    ap.add_argument("--save", help="write the per-parent table here (with --raw-dir)")
    ap.add_argument("--out", help="write the bootstrap table here")
    args = ap.parse_args()

    if args.per_parent:
        per_parent = pd.read_csv(args.per_parent)
    else:
        per_parent = per_parent_from_raw(args.raw_dir)
        if args.save:
            per_parent.to_csv(args.save, index=False)
    res = analyse(per_parent)
    if args.out:
        res.to_csv(args.out, index=False)
    pd.set_option("display.width", 220)
    print(res.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
