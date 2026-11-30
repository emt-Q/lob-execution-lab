"""Tests for live-data handling: sequence alignment, prints, book clock."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.types import DepthEvent, Trade  # noqa: E402
from data.loader import align_depths, build_market_events  # noqa: E402
from execution.backtester import Backtester  # noqa: E402
from execution.strategies import STRATEGIES  # noqa: E402
from features.features import build_features  # noqa: E402


def _d(U, u, ts=0, bids=(), asks=()):
    return DepthEvent(ts=ts, first_update_id=U, final_update_id=u,
                      bids=[list(b) for b in bids], asks=[list(a) for a in asks])


def test_align_drops_stale_and_accepts_straddling_first_diff():
    snap = {"lastUpdateId": 100, "bids": [], "asks": []}
    depths = [_d(90, 95), _d(96, 100), _d(99, 103), _d(104, 110)]
    kept, problems = align_depths(snap, depths)
    assert [d.first_update_id for d in kept] == [99, 104]
    assert problems == []


def test_align_reports_misaligned_start_and_gaps():
    snap = {"lastUpdateId": 100, "bids": [], "asks": []}
    kept, problems = align_depths(snap, [_d(105, 110), _d(111, 115),
                                         _d(120, 125)])
    assert len(kept) == 3
    assert any("misaligned" in p for p in problems)
    assert any("sequence gap" in p for p in problems)


def test_print_consumes_stale_book_liquidity():
    depth = _d(1, 1, ts=1, bids=[(99.0, 1.0), (98.0, 1.0)],
               asks=[(101.0, 1.0), (102.0, 2.0)])
    # buyer-initiated print at 102 sweeps 101 entirely and 0.5 at 102
    tr = Trade(ts=2, trade_id=1, price=102.0, qty=0.5, is_buyer_maker=False)
    events = build_market_events([depth], [tr])
    bt = Backtester(events, predictor=None,
                    strategy=STRATEGIES["market_take"](), latency_ms=0)
    for ev in events:
        if ev.depth is not None:
            bt.book.apply_levels(ev.depth.bids, ev.depth.asks)
        else:
            bt._consume_print(ev.trade)
    assert 101.0 not in bt.book.asks
    assert abs(bt.book.asks[102.0] - 1.5) < 1e-12
    assert bt.book.bids == {99.0: 1.0, 98.0: 1.0}


def test_labels_count_book_updates_not_trades():
    # depth, trade, trade, depth: the h=1 label of the first depth row is the
    # mid change to the *next depth update*, skipping the two trades
    d1 = _d(1, 1, ts=1, bids=[(99.0, 1.0)], asks=[(101.0, 1.0)])
    d2 = _d(2, 2, ts=4, bids=[(99.0, 0.0), (100.0, 1.0)],
            asks=[(101.0, 0.0), (102.0, 1.0)])
    trades = [Trade(ts=2, trade_id=1, price=101.0, qty=0.1,
                    is_buyer_maker=False),
              Trade(ts=3, trade_id=2, price=101.0, qty=0.1,
                    is_buyer_maker=False)]
    snap = {"lastUpdateId": 0, "bids": [], "asks": []}
    store = build_features(snapshot=snap, depths=[d1, d2], trades=trades,
                           tick=1.0)
    df = store.df
    assert list(df.is_depth) == [True, False, False, True]
    assert df.loc[0, "y1"] == 1.0          # mid 100 -> 101 at next update
    assert np.isnan(df.loc[3, "y1"])        # no later update
    assert store.mid_after_updates(0, 1) == 101.0
