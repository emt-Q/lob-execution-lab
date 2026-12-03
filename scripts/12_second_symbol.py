"""Step 12: rerun the frozen holdout test on a second symbol (ETHUSDT).

See holdout/ETH_PLAN.md, committed before any ETHUSDT data was recorded.
The script checks holdout/plan.json first (same parameters, same source
hashes as the BTCUSDT holdout), then changes only the order sizes so each
parent has about the same dollar size, and reuses the holdout script's
per-segment run and its three tests.

Usage:
  python scripts/12_second_symbol.py --raw-dir data/raw/eth
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402

CUTOFF_UTC = "2026-12-03T06:30:00Z"
PARENT_QTY = 18.0   # ETH, about 0.5 BTC in dollars on 3 Dec 2026
CHILD_QTY = 3.6     # ETH, about 0.1 BTC
SYMBOL = "ETHUSDT"
OUT = config.RESULTS_DIR / "eth"


def _holdout_module():
    spec = importlib.util.spec_from_file_location(
        "holdout_test", ROOT / "scripts" / "08_holdout_test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "eth"))
    args = ap.parse_args()

    h = _holdout_module()
    h.check_plan()                      # frozen code and parameters, or stop
    config.PARENT_QTY = PARENT_QTY      # the only changes (see ETH_PLAN.md)
    config.CHILD_QTY = CHILD_QTY

    cutoff_ms = int(datetime.fromisoformat(
        CUTOFF_UTC.replace("Z", "+00:00")).timestamp() * 1000)
    parts = []
    for f in sorted(Path(args.raw_dir).glob(f"{SYMBOL.lower()}_*.jsonl")):
        r = h.run_segment(f, cutoff_ms)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        print(f"used {f.name} ({r.minutes.iloc[0]:.1f} min)")
        parts.append(r.assign(segment=f.stem))
    if not parts:
        raise SystemExit(f"no usable {SYMBOL} segments in {args.raw_dir}")
    per_parent = pd.concat(parts, ignore_index=True)
    result = h.evaluate(per_parent)
    result["test"] = result.test.str.replace("H", "E", n=1)

    OUT.mkdir(parents=True, exist_ok=True)
    per_parent.to_csv(OUT / "per_parent.csv", index=False)
    result.to_csv(OUT / "result.csv", index=False)
    pd.set_option("display.width", 200)
    print(result.to_string(index=False, float_format="%.4f"))
    print("\nall pre-registered tests passed" if result.passed.all()
          else "\nnot all pre-registered tests passed")


if __name__ == "__main__":
    main()
