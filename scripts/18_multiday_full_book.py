"""Step 18: the recorded week again, with the whole book (NOT a new test).

Same segments, same parent schedule, same forecasts and the holdout script's
own per-segment procedure as the pre-registered one-week test (step 16). The
only thing swapped is the engine: execution/backtester_v2.py instead of the
frozen execution/backtester.py. So every difference comes from the simulated
book. The frozen book left about 0.2% of the parents without any fill; "all
levels, same parents" leaves those out, so it can be compared one to one.

The week has been looked at already, so this says what the 50-level book did
to the results, not whether the strategy works. The pre-registered result
(results/multiday/result.csv) stays as it is.

Usage:
  python scripts/18_multiday_full_book.py --raw-dir data/raw/multiday --jobs 6
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from execution.backtester_v2 import BacktesterV2  # noqa: E402

OUT = config.RESULTS_DIR / "multiday"
SIDES = ["is_take", "is_adaptive", "is_no_signal"]
KEY = ["segment", "parent_id", "latency_ms"]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_segment_full_book(path: Path) -> pd.DataFrame:
    """`08_holdout_test.run_segment` with the engine swapped."""
    m = _load("16_multiday_test.py")
    h = m._holdout_module()
    config.PARENT_QTY, config.CHILD_QTY = m.SIZES[path.name.split("_")[0].upper()]
    with open(path) as fh:                      # the snapshot is the first line
        snapshot = json.loads(fh.readline())["data"]
    h.Backtester = lambda events, predictor, strategy, latency: BacktesterV2(
        events, predictor, strategy, latency, snapshot)
    out = h.run_segment(path, m._ms(m.START_UTC))
    if isinstance(out, str):
        raise RuntimeError(f"{path.name}: {out}")
    return out.assign(segment=path.stem)


def compare(h, old: pd.DataFrame, new: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """M1 to M3 under both engines, plus the largest shortfall in each."""
    filled = old.dropna(subset=SIDES)[KEY]
    rows = []
    for engine, d in (("50 levels (the test)", old), ("all levels", new),
                      ("all levels, same parents", new.merge(filled, on=KEY))):
        res = h.evaluate(d)
        for r in res.itertuples():
            x = d[d.latency_ms == r.latency_ms]
            rows.append({"symbol": symbol, "book": engine,
                         "test": r.test.replace("H", "M", 1), "latency_ms": r.latency_ms,
                         "n_parents": r.n_parents, "mean_bps": r.mean_bps,
                         "t_stat": r.t_stat, "segments_positive": r.segments_positive,
                         "max_abs_is_bps": float(x[SIDES].abs().max().max())})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "multiday"))
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    h = _load("08_holdout_test.py")
    h.check_plan()                         # everything but the engine is as in the test
    files = {f.stem: f for f in Path(args.raw_dir).rglob("*_live_*.jsonl")}
    tables, worst = [], []
    for symbol in ("BTCUSDT", "ETHUSDT"):
        old = pd.read_csv(OUT / f"{symbol.lower()}_per_parent.csv")
        segments = sorted(old.segment.unique())          # exactly the ones the test used
        missing = [s for s in segments if s not in files]
        if missing:
            raise SystemExit(f"{len(missing)} {symbol} segments not in {args.raw_dir}, "
                             f"e.g. {missing[0]}")
        with ProcessPoolExecutor(args.jobs) as pool:
            new = pd.concat(pool.map(run_segment_full_book, [files[s] for s in segments]),
                            ignore_index=True)
        both = old.merge(new[[*KEY, "minutes", *SIDES]], on=KEY, suffixes=("", "_full"))
        if len(both) != len(old) or (both.minutes - both.minutes_full).abs().max() > 1e-6:
            raise RuntimeError(f"{symbol}: segments are not the ones the test used")
        tables.append(compare(h, old, new, symbol))

        cols = [*SIDES, *(f"{c}_full" for c in SIDES)]
        big = both[both[cols].abs().max(axis=1) > 20]     # far off in either engine
        worst.append(big.assign(symbol=symbol)[["symbol", *KEY, *cols]])

    res = pd.concat(tables, ignore_index=True)
    res.to_csv(OUT / "full_book_result.csv", index=False)
    w = pd.concat(worst, ignore_index=True)
    w.to_csv(OUT / "full_book_outliers_over_20bps.csv", index=False)
    pd.set_option("display.width", 220)
    print(res.to_string(index=False, float_format="%.3f"))
    print()
    print(w.to_string(index=False, float_format="%.2f"))


if __name__ == "__main__":
    main()
