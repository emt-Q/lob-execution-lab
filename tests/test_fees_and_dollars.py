"""Dollar conversion and fee arithmetic for the shortfall gap."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "fees", ROOT / "scripts" / "10_fees_and_dollars.py")
fees = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fees)


def _ledger(maker_share=0.2):
    n = 10
    rows = []
    for L in (0, 100):
        rows.append(pd.DataFrame({"segment": "s", "parent_id": np.arange(n), "latency_ms": L,
                                  "strategy": "market_take", "qty": 0.5, "arrival_mid": 60000.0,
                                  "is_bps": 0.5, "maker_qty": 0.0, "taker_qty": 0.5}))
        rows.append(pd.DataFrame({"segment": "s", "parent_id": np.arange(n), "latency_ms": L,
                                  "strategy": "adaptive_signal", "qty": 0.5, "arrival_mid": 60000.0,
                                  "is_bps": -0.5, "maker_qty": 0.5 * maker_share,
                                  "taker_qty": 0.5 * (1 - maker_share)}))
    return pd.concat(rows, ignore_index=True)


def test_dollar_gap_matches_bps_times_notional():
    dollars, _ = fees.summarise(_ledger())
    row = dollars.query("latency_ms == 0").iloc[0]
    assert np.isclose(row.gap_bps, 1.0)
    assert np.isclose(row.gap_usd_per_parent, 1.0 / 1e4 * 0.5 * 60000)   # $3
    assert np.isclose(row.gap_usd_per_btc, 6.0)
    assert np.isclose(row.breakeven_all_in_fee_bps, 0.5)


def test_equal_fees_leave_gap_unchanged_and_cheaper_maker_widens_it():
    _, grid = fees.summarise(_ledger(maker_share=0.2))
    g = grid.query("latency_ms == 0")
    same = g[g.taker_fee_bps == g.maker_fee_bps]
    assert np.allclose(same.gap_after_fees_bps, 1.0)
    r = g.query("taker_fee_bps == 10 and maker_fee_bps == 0").iloc[0]
    assert np.isclose(r.gap_after_fees_bps, 1.0 + 10 * 0.2)
