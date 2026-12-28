"""Step 19: every pre-registered test again, with the missing passive fills (NOT a new test).

Until now a resting order was filled only by trades at exactly its price.
execution/passive_fills.py also fills it when the market trades or quotes
through it. This script puts the BTCUSDT holdout, the ETHUSDT test and the
one-week test through the holdout script's own per-segment procedure with

  full book       execution/backtester_v2.py, no added fills
  passed          added fills when a trade prints through our price or the
                  other side's quote is beyond it
  touched         the same, and also when that quote is at exactly our price

and puts the numbers as they were tested next to them ("as tested").

All of this data has been looked at before, so this removes one known error
from the published numbers and does not test anything. The pre-registered
results stay as they are. The gaps are still too large after it, because the
quotes a parent takes stay in the recorded book (see passive_fills.py).

Usage:
  python scripts/19_passive_fills.py --raw-dir data/raw --jobs 6
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from execution.backtester_v2 import BacktesterV2  # noqa: E402
from execution.passive_fills import PassiveFillBacktester  # noqa: E402

OUT = config.RESULTS_DIR / "passive_fills"
TESTS = {                     # per-parent results of the test, which also name its segments
    "BTCUSDT holdout": "holdout/per_parent.csv",
    "ETHUSDT test": "eth/per_parent.csv",
    "BTCUSDT week": "multiday/btcusdt_per_parent.csv",
    "ETHUSDT week": "multiday/ethusdt_per_parent.csv",
}
RULES = {
    "full book": BacktesterV2,
    "passed": partial(PassiveFillBacktester, at_touch=False),
    "touched": partial(PassiveFillBacktester, at_touch=True),
}
ARMS = ["take", "adaptive", "no_signal"]       # order in which run_segment runs them


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def passive_share(bt) -> pd.Series:
    """Share of each parent that was filled as a maker."""
    share = pd.Series(0.0, index=list(bt.parents))
    for f in bt.fills:
        if f.maker:
            share[f.parent_id] += f.qty / bt.parents[f.parent_id].total
    return share


def run_segment(path: Path) -> pd.DataFrame:
    """Per-parent shortfall and passive share of one segment under each rule."""
    m = _load("16_multiday_test.py")
    h = m._holdout_module()
    config.PARENT_QTY, config.CHILD_QTY = m.SIZES[path.name.split("_")[0].upper()]
    with open(path) as fh:                      # the snapshot is the first line
        snapshot = json.loads(fh.readline())["data"]
    parts = []
    for rule, engine in RULES.items():
        built = []

        def make(events, predictor, strategy, latency):
            built.append(engine(events, predictor, strategy, latency, snapshot))
            return built[-1]

        h.Backtester = make
        out = h.run_segment(path, 0)
        if isinstance(out, str):
            raise RuntimeError(f"{path.name}: {out}")
        runs = iter(built)
        for latency in h.LATENCIES:
            rows = out.latency_ms == latency
            for arm in ARMS:
                out.loc[rows, f"passive_{arm}"] = \
                    out.parent_id[rows].map(passive_share(next(runs)))
        parts.append(out.assign(rule=rule, segment=path.stem))
    return pd.concat(parts, ignore_index=True)


def summarise(h, name: str, old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """The three tests, plus the forecast's value at 100 ms, which was never one."""
    rows = []
    for rule in ("as tested", *RULES):
        d = old if rule == "as tested" else new[new.rule == rule]
        late = d[d.latency_ms == 100].assign(latency_ms=0)     # evaluate looks at 0 ms
        late = h.evaluate(late).tail(1).assign(latency_ms=100)
        for r in pd.concat([h.evaluate(d), late]).itertuples():
            x = d[d.latency_ms == r.latency_ms]
            rows.append({"data": name, "rule": rule, "test": r.test[3:],
                         "latency_ms": r.latency_ms, "n_parents": r.n_parents,
                         "mean_bps": r.mean_bps, "t_stat": r.t_stat,
                         "segments_positive": r.segments_positive,
                         "n_segments": r.n_segments,
                         **{f"passive_pct_{a}": 100 * x[f"passive_{a}"].mean()
                            if f"passive_{a}" in x else np.nan for a in ARMS}})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR))
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    h = _load("08_holdout_test.py")
    h.check_plan()                         # everything but the engine is as in the tests
    files = {f.stem: f for f in Path(args.raw_dir).rglob("*_live_*.jsonl")}
    tables = []
    for name, csv in TESTS.items():
        old = pd.read_csv(config.RESULTS_DIR / csv)
        segments = sorted(old.segment.unique())          # exactly the ones the test used
        missing = [s for s in segments if s not in files]
        if missing:
            raise SystemExit(f"{name}: {len(missing)} segments not in {args.raw_dir}, "
                             f"e.g. {missing[0]}")
        with ProcessPoolExecutor(args.jobs) as pool:
            new = pd.concat(pool.map(run_segment, [files[s] for s in segments]),
                            ignore_index=True)
        minutes = old.groupby("segment").minutes.first()
        if (new.groupby("segment").minutes.first() - minutes).abs().max() > 1e-6:
            raise RuntimeError(f"{name}: segments are not the ones the test used")
        tables.append(summarise(h, name, old, new))
        res = pd.concat(tables, ignore_index=True)       # keep what is done so far
        OUT.mkdir(parents=True, exist_ok=True)
        res.to_csv(OUT / "result.csv", index=False)

    pd.set_option("display.width", 220)
    print(res.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
