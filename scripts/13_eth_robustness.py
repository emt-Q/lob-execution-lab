"""Step 13: the BTCUSDT holdout's robustness checks, rerun on ETHUSDT.

The holdout got three follow-up checks after it passed: block-bootstrap
t-stats (step 9), dollars and fees (step 10) and bounds on the queue model's
cancel rule (step 11). This runs the same three on the ETHUSDT test
(holdout/ETH_PLAN.md), with the ETH order sizes from step 12 and on exactly
the segments that test used (the ones in results/eth/per_parent.csv), so the
pre-cutoff and too-short segments stay out.

Nothing in the three scripts changes: this only sets the order sizes, picks
the files, and calls their functions.

Usage:
  python scripts/13_eth_robustness.py --raw-dir data/raw/eth
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

OUT = config.RESULTS_DIR / "eth"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "eth"))
    args = ap.parse_args()

    eth = _load("12_second_symbol.py")
    config.PARENT_QTY = eth.PARENT_QTY
    config.CHILD_QTY = eth.CHILD_QTY

    per_parent = pd.read_csv(OUT / "per_parent.csv")
    used = sorted(per_parent.segment.unique())
    files = [Path(args.raw_dir) / f"{s}.jsonl" for s in used]
    missing = [f.name for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"missing segments in {args.raw_dir}: {missing}")
    print("segments:", ", ".join(used))
    pd.set_option("display.width", 220)

    boot = _load("09_block_bootstrap.py").analyse(per_parent)
    boot.to_csv(OUT / "bootstrap.csv", index=False)
    print(boot.to_string(index=False, float_format="%.3f"), "\n")

    fees = _load("10_fees_and_dollars.py")
    led = pd.concat([fees.ledgers_for_segment(f, 30.0).assign(segment=f.stem)
                     for f in files], ignore_index=True)
    dollars, grid = fees.summarise(led)
    dollars = dollars.rename(columns={"gap_usd_per_btc": "gap_usd_per_unit"})
    dollars.to_csv(OUT / "fees_and_dollars.csv", index=False)
    grid.to_csv(OUT / "fees_and_dollars_fee_grid.csv", index=False)
    print(dollars.to_string(index=False, float_format="%.4f"), "\n")

    cb = _load("11_cancel_bounds.py")
    bounds = cb.summarise(pd.concat(
        [cb.per_parent_for_segment(f, 30.0).assign(segment=f.stem) for f in files],
        ignore_index=True))
    bounds.to_csv(OUT / "cancel_bounds.csv", index=False)
    print(bounds.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
