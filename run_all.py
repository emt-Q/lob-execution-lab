"""End-to-end pipeline on one L2 session (synthetic by default).

Steps: load + validate the diff stream -> build features -> fit models
(chronological split) -> strategy x latency sweep -> signal-strength /
condition / alpha experiments -> metrics CSVs + figures.

  python run_all.py                                  # deterministic synthetic
  python run_all.py --raw data/raw/live/<file>.jsonl # one recorded segment

For several recorded Binance segments use `scripts/06_live_study.py`, which
runs this pipeline per segment and pools the results.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import config
from analysis.experiments import (make_figures, run_accuracy_sweep,
                                  run_alpha_decay, run_condition_analysis,
                                  run_main_sweep)
from analysis.metrics import fill_ledger, parent_ledger
from data.loader import align_depths, build_market_events, load_jsonl
from data.synthetic import generate
from execution.backtester import generate_parent_schedule
from features.features import build_features
from model.predictor import MidPredictor


def run_session(raw: str, results_dir: Path, fig_dir: Path | None = None,
                allow_gaps: bool = False, verbose: bool = True) -> dict:
    """Run every experiment on one recorded (or synthetic) session.

    Writes CSVs to `results_dir` and figures to `fig_dir` (skipped if None).
    Returns the in-memory tables plus per-parent ledgers for pooling.
    """
    results_dir.mkdir(parents=True, exist_ok=True)
    snapshot, depths, trades = load_jsonl(raw)
    depths, problems = align_depths(snapshot, depths)
    if problems:
        msg = f"{raw}: {len(problems)} book-sequence problem(s), e.g. {problems[0]}"
        if not allow_gaps:
            raise ValueError(msg + " (pass --allow-gaps to run anyway)")
        print("WARNING:", msg)
    events = build_market_events(depths, trades)
    if verbose:
        print(f"Loaded {len(events)} market events ({len(depths)} depth, "
              f"{len(trades)} trades) from {raw}")

    store = build_features(snapshot=snapshot, depths=depths, trades=trades)
    predictor = MidPredictor(store)
    evaluation = predictor.evaluation()
    if verbose:
        print("\nModel evaluation (test half):")
        print(evaluation.to_string(index=False, float_format="%.3f"))

    schedule = generate_parent_schedule(
        config.N_PARENT_ORDERS, len(events), predictor.split,
        config.PARENT_HORIZON_EVENTS, config.RANDOM_SEED)

    if verbose:
        print("\nRunning strategy x latency sweep ...")
    summary, ledgers = run_main_sweep(events, store, schedule, predictor)
    if verbose:
        print("Running signal-strength sweep ...")
    acc_sweep = run_accuracy_sweep(events, store, schedule, predictor)
    if verbose:
        print("Running condition + alpha-decay analyses ...")
    cond, cond_buckets = run_condition_analysis(ledgers, store)
    alpha = run_alpha_decay(ledgers, store, predictor)

    summary.to_csv(results_dir / "summary.csv", index=False)
    acc_sweep.to_csv(results_dir / "accuracy_sweep.csv", index=False)
    cond.to_csv(results_dir / "condition_analysis.csv", index=False)
    cond_buckets.to_csv(results_dir / "condition_buckets.csv", index=False)
    alpha.to_csv(results_dir / "alpha_decay.csv", index=False)
    evaluation.to_csv(results_dir / "model_evaluation.csv", index=False)

    parent_ledgers = {key: parent_ledger(bt.parents, bt.fills, store)
                      for key, bt in ledgers.items()}
    for (name, L), bt in ledgers.items():
        if L == 0:
            fill_ledger(bt.fills).to_csv(
                results_dir / f"fill_ledger_{name}.csv", index=False)
            parent_ledgers[(name, L)].to_csv(
                results_dir / f"parent_ledger_{name}.csv", index=False)

    if fig_dir is not None:
        fig_dir.mkdir(parents=True, exist_ok=True)
        make_figures(summary, acc_sweep, cond_buckets, alpha, fig_dir)

    mids = store.df["mid"]
    return {"summary": summary, "accuracy_sweep": acc_sweep,
            "condition_analysis": cond, "alpha_decay": alpha,
            "evaluation": evaluation, "parent_ledgers": parent_ledgers,
            "n_events": len(events), "n_depth": len(depths),
            "n_trades": len(trades),
            "start_ts": events[0].ts, "end_ts": events[-1].ts,
            "mid_first": float(mids.dropna().iloc[0]),
            "mid_last": float(mids.dropna().iloc[-1]),
            "spread_ticks_mean": float(store.df["spread_ticks"].mean())}


def main(raw_path: str | None = None, allow_gaps: bool = False) -> None:
    raw = raw_path or str(config.RAW_DIR / "btcusdt_synth.jsonl")
    if raw_path is None and not Path(raw).exists():
        generate(raw)
    out = run_session(raw, config.RESULTS_DIR, config.FIGURES_DIR, allow_gaps)

    print("\n=== Strategy x latency summary ===")
    cols = ["strategy", "latency_ms", "fill_probability", "ttf_ms_median",
            "markout1_ticks", "markout5_ticks", "markout20_ticks",
            "implementation_shortfall_bps", "net_pnl_bps",
            "inventory_dev"]
    print(out["summary"][cols].to_string(index=False, float_format="%.3f"))
    print("\nArtifacts written to results/ and reports/figures/.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=None, help="path to recorded JSONL")
    ap.add_argument("--allow-gaps", action="store_true",
                    help="run even if the diff stream has sequence gaps")
    args = ap.parse_args()
    main(args.raw, args.allow_gaps)
