"""Step 10: what the shortfall gap is worth in dollars, and what fees it survives.

The README reports the adaptive strategy's edge over market orders in basis
points. This puts it in dollars per parent order (0.5 BTC) and asks two
questions a trader would ask:

  1. Relative: does the edge over market orders survive any fee schedule?
     Both strategies pay the same taker fee on taken quantity, so the gap
     after fees is  IS gap + (taker - maker) * maker share of the adaptive
     strategy. With equal maker and taker fees, fees don't change the gap.
  2. Absolute: at what all-in fee does the adaptive strategy stop losing
     money against the arrival mid? That is just minus its shortfall.

Per-parent data comes from rerunning market_take and adaptive_signal on each
segment with the frozen settings (it reads the same code, changes nothing).

Usage:
  python scripts/10_fees_and_dollars.py --raw-dir data/raw/live --out results/live/fees_and_dollars.csv
  python scripts/10_fees_and_dollars.py --raw-dir data/raw/holdout --min-minutes 30 --out results/holdout/fees_and_dollars.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from analysis.metrics import attach_markouts, parent_ledger  # noqa: E402
from data.loader import align_depths, build_market_events, load_jsonl  # noqa: E402
from execution.backtester import Backtester, generate_parent_schedule  # noqa: E402
from execution.strategies import STRATEGIES  # noqa: E402
from features.features import build_features  # noqa: E402
from model.predictor import MidPredictor  # noqa: E402

LATENCIES = (0, 100)
FEE_GRID = (0.0, 1.0, 2.0, 5.0, 7.5, 10.0)      # bps, taker; maker shown at same level and at 0


def ledgers_for_segment(path: Path, min_minutes: float = 0.0) -> pd.DataFrame | str:
    snapshot, depths, trades = load_jsonl(str(path))
    depths, problems = align_depths(snapshot, depths)
    if problems or not depths:
        return f"sequence problems: {problems[:1]}"
    minutes = (depths[-1].ts - depths[0].ts) / 60_000
    if minutes < min_minutes:
        return f"too short ({minutes:.1f} min)"
    events = build_market_events(depths, trades)
    store = build_features(snapshot=snapshot, depths=depths, trades=trades)
    predictor = MidPredictor(store)
    schedule = generate_parent_schedule(
        config.N_PARENT_ORDERS, len(events), predictor.split,
        config.PARENT_HORIZON_EVENTS, config.RANDOM_SEED)
    out = []
    for L in LATENCIES:
        for name in ("market_take", "adaptive_signal"):
            bt = Backtester(events, predictor, STRATEGIES[name](), L)
            bt.set_schedule(schedule)
            bt.run()
            attach_markouts(bt.fills, store)
            pl = parent_ledger(bt.parents, bt.fills, store)
            out.append(pl[["parent_id", "qty", "arrival_mid", "is_bps", "maker_qty", "taker_qty"]]
                       .assign(strategy=name, latency_ms=L))
    return pd.concat(out, ignore_index=True)


def summarise(led: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Dollar view and fee table from per-parent ledgers of both strategies."""
    dollars, fees = [], []
    for L, g in led.groupby("latency_ms"):
        take = g[g.strategy == "market_take"].set_index(["segment", "parent_id"])
        adap = g[g.strategy == "adaptive_signal"].set_index(["segment", "parent_id"])
        j = take.join(adap, lsuffix="_take", rsuffix="_adap", how="inner").dropna(
            subset=["is_bps_take", "is_bps_adap"])
        gap_bps = j.is_bps_take - j.is_bps_adap
        notional = j.qty_take * j.arrival_mid_take
        gap_usd = gap_bps / 1e4 * notional
        filled = (j.maker_qty_adap + j.taker_qty_adap).replace(0, np.nan)
        maker_share = float((j.maker_qty_adap / filled).mean())
        is_adap = float(j.is_bps_adap.mean())
        dollars.append({
            "latency_ms": int(L), "n_parents": len(j),
            "gap_bps": float(gap_bps.mean()),
            "gap_usd_per_parent": float(gap_usd.mean()),
            "gap_usd_per_btc": float((gap_bps / 1e4 * j.arrival_mid_take).mean()),
            "parent_notional_usd": float(notional.mean()),
            "adaptive_maker_share": maker_share,
            "adaptive_is_bps": is_adap,
            "breakeven_all_in_fee_bps": max(0.0, -is_adap),
        })
        for t in FEE_GRID:
            for m in sorted({t, 0.0}):
                net_take = float(j.is_bps_take.mean()) + t
                net_adap = is_adap + m * maker_share + t * (1 - maker_share)
                fees.append({"latency_ms": int(L), "taker_fee_bps": t, "maker_fee_bps": m,
                             "net_cost_take_bps": net_take, "net_cost_adaptive_bps": net_adap,
                             "gap_after_fees_bps": net_take - net_adap})
    return pd.DataFrame(dollars), pd.DataFrame(fees)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=str(config.RAW_DIR / "live"))
    ap.add_argument("--out", help="write the dollar table here; the fee table goes next to it")
    ap.add_argument("--min-minutes", type=float, default=0.0,
                    help="skip shorter segments (the holdout test uses 30)")
    args = ap.parse_args()
    parts = []
    for f in sorted(Path(args.raw_dir).glob("*.jsonl")):
        r = ledgers_for_segment(f, args.min_minutes)
        if isinstance(r, str):
            print(f"skip {f.name}: {r}")
            continue
        parts.append(r.assign(segment=f.stem))
    dollars, fees = summarise(pd.concat(parts, ignore_index=True))
    if args.out:
        out = Path(args.out)
        dollars.to_csv(out, index=False)
        fees.to_csv(out.with_name(out.stem + "_fee_grid.csv"), index=False)
    pd.set_option("display.width", 200)
    print(dollars.to_string(index=False, float_format="%.4f"))
    print()
    print(fees.to_string(index=False, float_format="%.3f"))


if __name__ == "__main__":
    main()
