"""Resting orders the market trades or quotes through."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from core.full_book import FullBook  # noqa: E402
from core.types import DepthEvent, Side, Trade  # noqa: E402
from data.loader import build_market_events  # noqa: E402
from execution.backtester_v2 import BacktesterV2  # noqa: E402
from execution.passive_fills import PassiveFillBacktester  # noqa: E402
from execution.strategies import Cancel, Strategy, Submit  # noqa: E402

BUY, SELL = Side.BUY, Side.SELL


class _Plan(Strategy):
    """Send a fixed list of orders: {ts: [(qty, limit) or "cancel", ...]} per parent."""

    def __init__(self, plans):
        self.plans, self.n_live = plans, {}

    def on_decision(self, ctx):
        self.n_live[ctx.ts] = len(ctx.live)
        out = []
        for step in self.plans[ctx.parent.parent_id].get(ctx.ts, []):
            if step == "cancel":
                out += [Cancel(o.order_id) for o in ctx.live]
            else:
                out.append(Submit(ctx.parent.side, step[0], limit_price=step[1]))
        return out


def _m(side, price):
    """Write every case for a buy; for a sell, mirror prices around 100."""
    return price if side is BUY else round(200 - price, 10)


def _depth(side, ts, own=(), other=()):
    """`own` is our side of the book, `other` the side we would trade with."""
    own = [[_m(side, p), q] for p, q in own]
    other = [[_m(side, p), q] for p, q in other]
    bids, asks = (own, other) if side is BUY else (other, own)
    return DepthEvent(ts=ts, first_update_id=ts, final_update_id=ts, bids=bids, asks=asks)


def _hit(side, ts, price, qty):
    """A trade against resting orders on our side."""
    return Trade(ts=ts, trade_id=ts, price=_m(side, price), qty=qty,
                 is_buyer_maker=side is BUY)


def _backtest(monkeypatch, side, plans, depths, trades=(), total=5.0,
              engine=PassiveFillBacktester, latency=0, start=None, **kw):
    """A plan that is just a price posts the whole parent there at once."""
    monkeypatch.setattr(config, "PARENT_QTY", total)
    start = start or _depth(side, 100, own=[(99.0, 4.0)], other=[(101.0, 2.0)])
    events = build_market_events([start, *depths], list(trades))
    predictor = SimpleNamespace(store=SimpleNamespace(mid_at=lambda seq: 100.0))
    plans = [p if isinstance(p, dict) else {100: [(total, p)]} for p in plans]
    strategy = _Plan([{ts: [s if s == "cancel" else (s[0], _m(side, s[1])) for s in steps]
                       for ts, steps in p.items()} for p in plans])
    bt = engine(events, predictor, strategy, latency,
                {"lastUpdateId": 0, "bids": [], "asks": []}, **kw)
    bt.set_schedule([(side, 0, 10_000)] * len(plans))
    bt.run()
    return bt


def _run(monkeypatch, side, *args, **kw):
    bt = _backtest(monkeypatch, side, *args, **kw)
    return [(f.parent_id, _m(side, f.price), round(f.qty, 9), f.maker) for f in bt.fills]


both_sides = pytest.mark.parametrize("side", [BUY, SELL])
both_rules = pytest.mark.parametrize("at_touch", [True, False])


@both_sides
@both_rules
def test_a_trade_through_our_price_fills_us_at_our_price(monkeypatch, side, at_touch):
    trades = [_hit(side, 110, 98.99, 1.5), _hit(side, 120, 98.0, 10.0)]
    # 4.0 is queued in front of us at 99 and no trade prints there
    assert _run(monkeypatch, side, [99.0], [], trades, at_touch=at_touch) == [
        (0, 99.0, 1.5, True), (0, 99.0, 3.5, True)]
    assert _run(monkeypatch, side, [99.0], [], trades, engine=BacktesterV2) == []


@both_sides
def test_trades_that_do_not_reach_us_do_nothing(monkeypatch, side):
    behind = _hit(side, 110, 98.01, 50.0)
    other_side = Trade(ts=120, trade_id=120, price=_m(side, 101.0), qty=50.0,
                       is_buyer_maker=side is SELL)
    assert _run(monkeypatch, side, [98.0], [], [behind, other_side]) == []


@both_sides
def test_at_our_price_the_queue_still_goes_first(monkeypatch, side):
    trades = [_hit(side, 110, 99.0, 4.0), _hit(side, 120, 99.0, 1.0)]
    for engine in (BacktesterV2, PassiveFillBacktester):
        assert _run(monkeypatch, side, [99.0], [], trades, engine=engine) == [
            (0, 99.0, 1.0, True)]


@both_sides
@both_rules
def test_a_quote_beyond_our_price_fills_what_it_shows(monkeypatch, side, at_touch):
    depths = [_depth(side, 200, own=[(99.0, 0.0)], other=[(98.99, 1.0), (98.0, 2.0)])]
    assert _run(monkeypatch, side, [99.0], depths, at_touch=at_touch) == [
        (0, 99.0, 3.0, True)]


@both_sides
def test_a_quote_at_exactly_our_price_depends_on_the_rule(monkeypatch, side):
    depths = [_depth(side, 200, own=[(99.0, 0.0)], other=[(99.0, 3.0)])]
    assert _run(monkeypatch, side, [99.0], depths) == [(0, 99.0, 3.0, True)]
    assert _run(monkeypatch, side, [99.0], depths, at_touch=False) == []


def test_one_tick_through_is_enough_at_any_price(monkeypatch):
    for c in range(9850, 9870):                     # in floats, not all exactly 0.01 apart
        limit, through = c / 100, (c - 1) / 100
        quote = [_depth(BUY, 200, own=[(99.0, 0.0)], other=[(through, 5.0)])]
        for depths, trades in [([], [_hit(BUY, 110, through, 5.0)]), (quote, [])]:
            assert _run(monkeypatch, BUY, [limit], depths, trades, at_touch=False) == [
                (0, limit, 5.0, True)]


@both_sides
def test_a_quote_one_tick_away_does_nothing(monkeypatch, side):
    depths = [_depth(side, 200, own=[(99.0, 0.0)], other=[(99.01, 3.0)])]
    assert _run(monkeypatch, side, [99.0], depths) == []


@both_sides
def test_the_same_shares_are_not_taken_twice(monkeypatch, side):
    depths = [
        _depth(side, 200, own=[(97.0, 1.0)]),      # nothing new on the other side
        _depth(side, 300, other=[(101.0, 2.6)]),   # 0.6 more
        _depth(side, 400, own=[(97.0, 2.0)]),      # still the same 2.6
        _depth(side, 500, other=[(101.0, 0.5)]),   # most of it gone
        _depth(side, 600, other=[(101.0, 1.5)]),   # 1.0 new
    ]
    # the limit is marketable: takes the 2.0 on arrival and rests the other 3.0
    assert _run(monkeypatch, side, [101.0], depths) == [
        (0, 101.0, 2.0, False), (0, 101.0, 0.6, True), (0, 101.0, 1.0, True)]
    assert _run(monkeypatch, side, [101.0], depths, at_touch=False) == [
        (0, 101.0, 2.0, False)]
    # shares at a better price are not the ones it took at 101
    better = [_depth(side, 200, other=[(100.5, 1.0)])]
    assert _run(monkeypatch, side, [101.0], better, at_touch=False) == [
        (0, 101.0, 2.0, False), (0, 101.0, 1.0, True)]


@both_sides
def test_only_its_own_sweep_counts_as_taken(monkeypatch, side):
    # child 1 is filled by the print; child 2 has taken nothing of the 1.0 shown
    plan = {100: [(2.0, 99.0)], 200: [(2.0, 99.0)]}
    depths = [_depth(side, 200, own=[(97.0, 1.0)]), _depth(side, 300, other=[(98.0, 1.0)])]
    assert _run(monkeypatch, side, [plan], depths, [_hit(side, 110, 98.0, 2.0)]) == [
        (0, 99.0, 2.0, True), (0, 99.0, 1.0, True)]


@both_sides
def test_our_orders_share_a_print_and_a_quote_best_price_first(monkeypatch, side):
    trades = [_hit(side, 110, 97.0, 3.0)]
    depths = [_depth(side, 200, other=[(97.0, 3.0)]), _depth(side, 300, other=[(97.0, 3.0)])]
    want = [(1, 98.5, 2.0, True), (0, 98.0, 1.0, True)]
    assert _run(monkeypatch, side, [98.0, 98.5], [], trades, total=2.0) == want
    assert _run(monkeypatch, side, [98.0, 98.5], depths, total=2.0) == want


@both_sides
def test_what_a_trade_through_leaves_goes_to_the_queue_at_its_price(monkeypatch, side):
    trades = [_hit(side, 110, 98.0, 3.0)]
    assert _run(monkeypatch, side, [98.0, 98.5], [], trades, total=2.0) == [
        (1, 98.5, 2.0, True), (0, 98.0, 1.0, True)]


@both_sides
def test_never_more_than_the_child_or_the_parent(monkeypatch, side):
    quote = [_depth(side, 200, own=[(99.0, 0.0)], other=[(98.0, 100.0)]),
             _depth(side, 300, other=[(97.0, 100.0)])]
    late = [_hit(side, 310, 90.0, 50.0)]
    child = {100: [(2.0, 99.0)]}
    bt = _backtest(monkeypatch, side, [child], quote, late)
    assert [f.qty for f in bt.fills] == [2.0]
    assert bt.strategy.n_live == {100: 0, 200: 0, 300: 0}      # and it is retired
    two = {100: [(4.0, 99.0), (4.0, 99.0)]}
    assert _run(monkeypatch, side, [two], quote, late) == [
        (0, 99.0, 4.0, True), (0, 99.0, 1.0, True)]


@both_sides
def test_an_added_fill_also_shrinks_our_block_in_the_queue(monkeypatch, side):
    child, last = {100: [(2.0, 99.0)]}, _hit(side, 210, 99.0, 9.0)
    want = [(0, 99.0, 1.5, True), (0, 99.0, 0.5, True)]
    cleared = [_depth(side, 200, own=[(99.0, 0.0)])]
    trades = [_hit(side, 110, 98.0, 1.5), last]
    assert _run(monkeypatch, side, [child], cleared, trades) == want
    crossed = [_depth(side, 200, own=[(99.0, 0.0)], other=[(98.0, 1.5)])]
    assert _run(monkeypatch, side, [child], crossed, [last]) == want


@both_sides
def test_a_cancelled_order_is_out(monkeypatch, side):
    depths = [_depth(side, 200, own=[(97.0, 1.0)]),
              _depth(side, 300, own=[(99.0, 0.0)], other=[(98.0, 9.0)])]
    trades = [_hit(side, 210, 98.0, 9.0)]
    plan = {100: [(5.0, 99.0)], 200: ["cancel"]}
    assert _run(monkeypatch, side, [plan], depths, trades) == []


@both_sides
def test_a_cancel_does_not_block_the_order_behind_it(monkeypatch, side):
    first, second = {100: [(1.0, 99.0)], 200: ["cancel"]}, {100: [(1.0, 99.0)]}
    depths = [_depth(side, 200, own=[(97.0, 1.0)])]
    trades = [_hit(side, 210, 99.0, 10.0)]
    assert _run(monkeypatch, side, [first, second], depths, trades) == [
        (1, 99.0, 1.0, True)]


@both_sides
def test_nothing_fills_before_the_order_arrives(monkeypatch, side):
    trades = [_hit(side, 110, 98.0, 1.0), _hit(side, 150, 98.0, 1.0)]
    # decided at 100, at the exchange at 140
    assert _run(monkeypatch, side, [99.0], [], trades, latency=20) == [
        (0, 99.0, 1.0, True)]


def test_limits_are_put_on_the_tick(monkeypatch):
    assert 1569.12 + 0.01 < 1569.13 and 156912 * 0.01 != 1569.12    # floats
    for bid, ask in [(1569.12, 1569.13), (1569.11, 1569.12)]:
        start = _depth(BUY, 100, own=[(bid, 4.0)], other=[(ask, 2.0)])
        fills = _run(monkeypatch, BUY, [bid + 0.01], [], [_hit(BUY, 110, ask, 9.0)],
                     start=start)
        assert fills == [(0, ask, 2.0, False), (0, ask, 3.0, True)]


def test_qty_up_to_includes_the_price_itself():
    book = FullBook()
    book.apply_snapshot(1, [["99", "1"], ["98", "2"], ["97", "4"]],
                        [["101", "1"], ["102", "2"], ["103", "4"]])
    assert [book.qty_up_to("bid", p) for p in (99.5, 99.0, 98.0, 0.0)] == [0, 1, 3, 7]
    assert [book.qty_up_to("ask", p) for p in (100.5, 101.0, 102.0, 999.0)] == [0, 1, 3, 7]
