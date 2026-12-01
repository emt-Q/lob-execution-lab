"""Step 8: one-shot holdout test on data recorded after the analysis was frozen.

The live results in the README come from 3 segments recorded on 30 Nov 2026
(21:44-00:07 UTC). The adaptive thresholds were re-expressed in forecast sd's
after looking at that data, so those numbers are not a clean out-of-sample
test. This script is the clean test. Everything it depends on is fixed in
holdout/plan.json, committed before any holdout data was looked at:

  * the parameters (config values and the adaptive strategy's thresholds),
  * sha256 hashes of every source file the backtest runs through,
  * which data counts as holdout (segments starting after the cutoff),
  * the pass/fail criteria (also written out in holdout/PLAN.md).

If any parameter or hashed file differs from the plan, the script refuses to
run. Run it once, on all holdout segments, and report whatever comes out.

Usage:
  python scripts/08_holdout_test.py --raw-dir data/raw/holdout
  python scripts/08_holdout_test.py --freeze      # only when writing the plan
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
from datetime import datetime, timezone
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
from execution.strategies import STRATEGIES, AdaptiveSignalStrategy  # noqa: E402
from features.features import build_features  # noqa: E402
from model.predictor import MidPredictor  # noqa: E402

PLAN = ROOT / "holdout" / "plan.json"
OUT = config.RESULTS_DIR / "holdout"

# every file the holdout result depends on; changing any of them voids the test
HASHED_FILES = [
    "config.py", "core/orderbook.py", "core/types.py",
    "data/loader.py", "features/features.py", "model/predictor.py",
    "execution/queue_model.py", "execution/backtester.py",
    "execution/strategies.py", "analysis/metrics.py",
    "analysis/experiments.py", "scripts/08_holdout_test.py",
]

# last event of the 3 development segments was 2026-12-01 00:07 UTC
CUTOFF_UTC = "2026-12-01T00:08:00Z"
LATENCIES = (0, 100)
MIN_MINUTES = 30.0
T_PASS = 2.0


def current_params() -> dict:
    strat = {f.name: getattr(AdaptiveSignalStrategy(), f.name)
             for f in dataclasses.fields(AdaptiveSignalStrategy)}
    return {
        "symbol": config.SYMBOL if hasattr(config, "SYMBOL") else None,
        "tick_size": config.TICK_SIZE,
        "maker_fee_bps": config.MAKER_FEE_BPS,
        "taker_fee_bps": config.TAKER_FEE_BPS,
        "horizons": list(config.HORIZONS),
        "primary_horizon": config.PRIMARY_HORIZON,
        "label_deadband_ticks": config.LABEL_DEADBAND_TICKS,
        "n_parent_orders": config.N_PARENT_ORDERS,
        "parent_qty": config.PARENT_QTY,
        "parent_horizon_events": config.PARENT_HORIZON_EVENTS,
        "child_qty": config.CHILD_QTY,
        "random_seed": config.RANDOM_SEED,
        "adaptive_signal": strat,
        "latencies_ms": list(LATENCIES),
        "min_segment_minutes": MIN_MINUTES,
        "t_pass": T_PASS,
    }


def file_hashes() -> dict:
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
            for p in HASHED_FILES}


def freeze() -> None:
    plan = {"cutoff_utc": CUTOFF_UTC, "params": current_params(),
            "sha256": file_hashes()}
    PLAN.parent.mkdir(exist_ok=True)
    PLAN.write_text(json.dumps(plan, indent=2) + "\n")
    print(f"wrote {PLAN}")


def check_plan() -> dict:
    plan = json.loads(PLAN.read_text())
    bad = []
    if plan["params"] != json.loads(json.dumps(current_params())):
        bad.append("parameters differ from holdout/plan.json")
    for p, h in plan["sha256"].items():
        if file_hashes().get(p) != h:
            bad.append(f"{p} changed since the plan was frozen")
    if bad:
        raise SystemExit("holdout test voided:\n  " + "\n  ".join(bad))
    return plan


def _ledger(events, predictor, store, schedule, name, latency) -> pd.DataFrame:
    bt = Backtester(events, predictor, STRATEGIES[name](), latency)
    bt.set_schedule(schedule)
    bt.run()
    attach_markouts(bt.fills, store)
    return parent_ledger(bt.parents, bt.fills, store)[["parent_id", "is_bps"]]


def run_segment(path: Path, cutoff_ms: int) -> pd.DataFrame | str:
    """Per-parent shortfall for take / adaptive / adaptive-without-forecast."""
    snapshot, depths, trades = load_jsonl(str(path))
    depths, problems = align_depths(snapshot, depths)
    if problems or not depths:
        return f"sequence problems: {problems[:1]}"
    if depths[0].ts < cutoff_ms:
        return "starts before the cutoff (development data)"
    minutes = (depths[-1].ts - depths[0].ts) / 60_000
    if minutes < MIN_MINUTES:
        return f"too short ({minutes:.1f} min)"
    events = build_market_events(depths, trades)
    store = build_features(snapshot=snapshot, depths=depths, trades=trades)
    predictor = MidPredictor(store)
    schedule = generate_parent_schedule(
        config.N_PARENT_ORDERS, len(events), predictor.split,
        config.PARENT_HORIZON_EVENTS, config.RANDOM_SEED)
    frames = []
    for L in LATENCIES:
        take = _ledger(events, predictor, store, schedule, "market_take", L)
        adapt = _ledger(events, predictor, store, schedule, "adaptive_signal", L)
        _set_mix(predictor, 1.0)
        nosig = _ledger(events, predictor, store, schedule, "adaptive_signal", L)
        _set_mix(predictor, 0.0)
        m = (take.rename(columns={"is_bps": "is_take"})
             .merge(adapt.rename(columns={"is_bps": "is_adaptive"}), on="parent_id")
             .merge(nosig.rename(columns={"is_bps": "is_no_signal"}), on="parent_id"))
        frames.append(m.assign(latency_ms=L, minutes=minutes))
    return pd.concat(frames, ignore_index=True)


def _t(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 1 else np.nan


def evaluate(per_parent: pd.DataFrame) -> pd.DataFrame:
    """The three pre-registered tests (see holdout/PLAN.md)."""
    rows = []
    tests = [
        ("H1 adaptive beats take", 0, lambda d: d.is_take - d.is_adaptive),
        ("H2 adaptive beats take", 100, lambda d: d.is_take - d.is_adaptive),
        ("H3 forecast adds value", 0, lambda d: d.is_no_signal - d.is_adaptive),
    ]
    for name, L, fn in tests:
        d = per_parent[per_parent.latency_ms == L]
        diff = fn(d)
        seg_means = diff.groupby(d.segment).mean()
        mean, t = float(diff.mean()), _t(diff)
        rows.append({"test": name, "latency_ms": L, "n_parents": int(diff.notna().sum()),
                     "n_segments": int(seg_means.size),
                     "mean_bps": mean, "t_stat": t,
                     "segments_positive": int((seg_means > 0).sum()),
                     "passed": bool(mean > 0 and t >= T_PASS)})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "holdout"))
    ap.add_argument("--freeze", action="store_true")
    args = ap.parse_args()
    if args.freeze:
        freeze()
        return

    plan = check_plan()
    cutoff_ms = int(datetime.fromisoformat(
        plan["cutoff_utc"].replace("Z", "+00:00")).timestamp() * 1000)
    parts = []
    for f in sorted(Path(args.raw_dir).glob("*.jsonl")):
        r = run_segment(f, cutoff_ms)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        print(f"used {f.name} ({r.minutes.iloc[0]:.1f} min)")
        parts.append(r.assign(segment=f.stem))
    if not parts:
        raise SystemExit("no usable holdout segments")
    per_parent = pd.concat(parts, ignore_index=True)
    result = evaluate(per_parent)

    OUT.mkdir(parents=True, exist_ok=True)
    per_parent.to_csv(OUT / "per_parent.csv", index=False)
    result.to_csv(OUT / "result.csv", index=False)
    pd.set_option("display.width", 200)
    print(result.to_string(index=False, float_format="%.4f"))
    print("\nall pre-registered tests passed" if result.passed.all()
          else "\nnot all pre-registered tests passed")


if __name__ == "__main__":
    main()
