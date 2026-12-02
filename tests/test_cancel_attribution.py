"""Bounding cancel attributions for the queue model."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.types import Side  # noqa: E402
from execution.cancel_attribution import AttributedQueueSimulator  # noqa: E402
from execution.queue_model import QueueSimulator, RestingOrder  # noqa: E402


def _order(oid, qty=1.0):
    return RestingOrder(order_id=oid, parent_id=0, side=Side.BUY, price=100.0,
                        qty=qty, remaining=qty, submit_ts=0, submit_seq=0)


def _queue_with_market_behind(qs):
    """4 ahead of us, then us, then 4 more behind (market total 8)."""
    o = _order(1)
    qs.join(o, market_qty=4.0)
    qs.on_level(Side.BUY, 100.0, aggregate_qty=8.0)
    return o


@pytest.mark.parametrize("mode,ahead", [("ahead", 0.0), ("pro_rata", 2.0), ("behind", 4.0)])
def test_cancel_of_four_lands_where_the_mode_says(mode, ahead):
    qs = AttributedQueueSimulator(mode)
    o = _queue_with_market_behind(qs)
    qs.on_level(Side.BUY, 100.0, aggregate_qty=4.0)
    assert qs.qty_ahead(o) == pytest.approx(ahead)


def test_pessimistic_still_moves_up_once_nothing_is_behind():
    qs = AttributedQueueSimulator("behind")
    o = _queue_with_market_behind(qs)
    qs.on_level(Side.BUY, 100.0, aggregate_qty=2.0)     # cancel 6: 4 behind, then 2 ahead
    assert qs.qty_ahead(o) == pytest.approx(2.0)


def test_pro_rata_mode_matches_the_original_model():
    a, b = QueueSimulator(), AttributedQueueSimulator("pro_rata")
    oa, ob = _queue_with_market_behind(a), _queue_with_market_behind(b)
    for agg in (6.0, 7.0, 3.0):
        a.on_level(Side.BUY, 100.0, agg)
        b.on_level(Side.BUY, 100.0, agg)
    assert a.qty_ahead(oa) == pytest.approx(b.qty_ahead(ob))


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        AttributedQueueSimulator("sideways")
