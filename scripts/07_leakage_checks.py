"""Step 7: check that the live-data edge is not look-ahead leakage.

For every recorded segment (same validation as 06_live_study.py):

Model checks (ridge forecast at the primary horizon, test half only)
  baseline      features at the decision update, as used by the strategy
  lag k         features taken k depth updates earlier (k = 1, 2, 5), model
                refit on the lagged features. A genuine microstructure signal
                decays smoothly with k; a leak shows as a cliff at k = 1.
  shuffled y    labels permuted inside the training half, model refit.
                Must fall to chance; anything else means the evaluation
                itself leaks.

Strategy checks (adaptive_signal vs market_take, paired over parents)
  normal        the strategy as reported
  delayed       the forecast from the PREVIOUS depth update (one stale step)
  placebo       forecasts permuted across test-half events: same distribution
                and magnitude, no relation to time. Should lose the edge.
  no signal     forecast switched off (signal_mix = 1)

Writes results/live/leakage_model.csv and results/live/leakage_strategy.csv.

Usage:
  python scripts/07_leakage_checks.py [--raw-dir data/raw/live] [--min-minutes 30]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from analysis.experiments import _set_mix  # noqa: E402
from analysis.metrics import attach_markouts, parent_ledger  # noqa: E402
from data.loader import align_depths, build_market_events, load_jsonl  # noqa: E402
from execution.backtester import Backtester, generate_parent_schedule  # noqa: E402
from execution.strategies import STRATEGIES  # noqa: E402
from features.features import FEATURE_COLS, build_features  # noqa: E402
from model.predictor import MidPredictor  # noqa: E402

H = config.PRIMARY_HORIZON
LATENCIES = (0, 100)
RNG = np.random.default_rng(config.RANDOM_SEED)


def _sign_acc(pred: np.ndarray, y: np.ndarray) -> float:
    m = (y != 0) & (pred != 0) & np.isfinite(y)
    return float(np.mean(np.sign(pred[m]) == np.sign(y[m]))) if m.any() else np.nan


def _corr(pred: np.ndarray, y: np.ndarray) -> float:
    m = np.isfinite(y)
    return float(np.corrcoef(pred[m], y[m])[0, 1]) if np.std(pred[m]) > 0 else np.nan


def model_checks(store, predictor: MidPredictor) -> list[dict]:
    df = store.df
    X = df[FEATURE_COLS].to_numpy(dtype=float)
    y = df[f"y{H}"].to_numpy()
    didx = store.depth_idx
    fit = predictor.label_rows(H, 0, predictor.split)
    test = predictor.label_rows(H, predictor.split, predictor.n)
    pos = {r: k for k, r in enumerate(didx)}
    rows = []

    def run(name, Xf, yfit):
        sc = StandardScaler().fit(Xf[fit])
        m = Ridge(alpha=1.0).fit(sc.transform(Xf[fit]), yfit)
        p = m.predict(sc.transform(Xf[test]))
        rows.append({"check": name, "sign_accuracy": _sign_acc(p, y[test]),
                     "move_corr": _corr(p, y[test])})

    run("baseline", X, y[fit])
    for k in (1, 2, 5):
        Xl = np.full_like(X, np.nan)
        for r in np.concatenate([fit, test]):
            j = pos[r] - k
            Xl[r] = X[didx[j]] if j >= 0 else X[didx[0]]
        run(f"features lagged {k} update(s)", Xl, y[fit])
    run("shuffled training labels", X, RNG.permutation(y[fit]))
    return rows


def _advantage(events, predictor, store, schedule, latency) -> dict:
    out = {}
    for name in ("market_take", "adaptive_signal"):
        bt = Backtester(events, predictor, STRATEGIES[name](), latency)
        bt.set_schedule(schedule)
        bt.run()
        attach_markouts(bt.fills, store)
        out[name] = parent_ledger(bt.parents, bt.fills, store)
    m = out["adaptive_signal"].merge(out["market_take"][["parent_id", "is_bps"]],
                                     on="parent_id", suffixes=("", "_take"))
    return (m.is_bps_take - m.is_bps).dropna()


def strategy_checks(events, store, predictor, schedule) -> list[dict]:
    rows = []
    original = {h: a.copy() for h, a in predictor._e_move.items()}
    didx = store.depth_idx
    prev_depth = np.searchsorted(didx, np.arange(predictor.n), side="left") - 1
    test_lo = predictor.split

    variants = {
        "normal": lambda h, a: a,
        "delayed one update": lambda h, a: a[didx[np.clip(prev_depth, 0, None)]],
        "placebo (time-shuffled forecast)": lambda h, a: np.concatenate(
            [a[:test_lo], RNG.permutation(a[test_lo:])]),
    }
    for vname, fn in variants.items():
        for h in predictor._e_move:
            predictor._e_move[h] = fn(h, original[h])
        for L in LATENCIES:
            d = _advantage(events, predictor, store, schedule, L)
            rows.append({"check": vname, "latency_ms": L, "advantage": d})
        predictor._e_move = {h: a.copy() for h, a in original.items()}

    _set_mix(predictor, 1.0)
    for L in LATENCIES:
        d = _advantage(events, predictor, store, schedule, L)
        rows.append({"check": "no signal", "latency_ms": L, "advantage": d})
    _set_mix(predictor, 0.0)
    return rows


def _t(x: pd.Series) -> float:
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 1 else np.nan


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "live"))
    ap.add_argument("--min-minutes", type=float, default=30.0)
    args = ap.parse_args()

    model_rows, strat_rows = [], []
    for f in sorted(Path(args.raw_dir).glob("*.jsonl")):
        snapshot, depths, trades = load_jsonl(str(f))
        depths, problems = align_depths(snapshot, depths)
        if problems or not depths:
            print(f"skip {f.name}: {problems[:1]}")
            continue
        minutes = (depths[-1].ts - depths[0].ts) / 60_000
        if minutes < args.min_minutes:
            print(f"skip {f.name}: {minutes:.1f} min")
            continue
        print(f"=== {f.name} ({minutes:.1f} min)")
        events = build_market_events(depths, trades)
        store = build_features(snapshot=snapshot, depths=depths, trades=trades)
        predictor = MidPredictor(store)
        schedule = generate_parent_schedule(
            config.N_PARENT_ORDERS, len(events), predictor.split,
            config.PARENT_HORIZON_EVENTS, config.RANDOM_SEED)
        for r in model_checks(store, predictor):
            model_rows.append({"segment": f.stem, **r})
        for r in strategy_checks(events, store, predictor, schedule):
            strat_rows.append({"segment": f.stem, **r})

    mdf = pd.DataFrame(model_rows)
    model_summary = (mdf.groupby("check", sort=False)[["sign_accuracy", "move_corr"]]
                     .mean().reset_index())
    pooled = []
    for (check, L), g in pd.DataFrame(strat_rows).groupby(["check", "latency_ms"],
                                                          sort=False):
        d = pd.concat(list(g.advantage), ignore_index=True)
        pooled.append({"check": check, "latency_ms": L, "n_parents": len(d),
                       "is_advantage_vs_take_bps": d.mean(),
                       "t_stat": _t(d),
                       "segments_positive": int(sum(a.mean() > 0
                                                    for a in g.advantage)),
                       "n_segments": len(g)})
    sdf = pd.DataFrame(pooled)

    out = config.RESULTS_DIR / "live"
    out.mkdir(parents=True, exist_ok=True)
    mdf.to_csv(out / "leakage_model_by_segment.csv", index=False)
    model_summary.to_csv(out / "leakage_model.csv", index=False)
    sdf.to_csv(out / "leakage_strategy.csv", index=False)

    pd.set_option("display.width", 200)
    print(f"\n=== Model checks (h = {H} updates, mean over segments) ===")
    print(model_summary.to_string(index=False, float_format="%.3f"))
    print("\n=== Strategy checks (adaptive vs take, pooled over parents) ===")
    print(sdf.to_string(index=False, float_format="%.4f"))


if __name__ == "__main__":
    main()
