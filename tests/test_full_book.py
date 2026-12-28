"""The full-depth book and the backtester that uses it."""
import random
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.full_book import FullBook  # noqa: E402
from core.orderbook import OrderBook  # noqa: E402
from core.types import DepthEvent, Side, Trade  # noqa: E402
from data.loader import build_market_events  # noqa: E402
from execution.backtester import Backtester  # noqa: E402
from execution.backtester_v2 import BacktesterV2  # noqa: E402
from execution.strategies import Strategy  # noqa: E402

EMPTY = {"lastUpdateId": 0, "bids": [], "asks": []}


def _depth(ts, u, bids=(), asks=()):
    return DepthEvent(ts=ts, first_update_id=u, final_update_id=u,
                      bids=[list(b) for b in bids], asks=[list(a) for a in asks])


def _random_levels(rng, lo, hi, n):
    return [[round(rng.uniform(lo, hi), 1), rng.choice([0.0, 0.5, 1.0, 2.5])]
            for _ in range(n)]


def _same(full: FullBook, plain: OrderBook):
    assert full.bids == plain.bids and full.asks == plain.asks
    assert full.best_bid == plain.best_bid and full.best_ask == plain.best_ask
    assert full.mid == plain.mid
    for side in ("bid", "ask"):
        assert full.levels(side, 7) == plain.levels(side, 7)
    for side in ("buy", "sell"):
        for qty in (0.1, 3.0, 1e6):
            assert full.walk(side, qty) == plain.walk(side, qty)


def test_same_answers_as_an_unlimited_orderbook():
    rng = random.Random(1)
    full, plain = FullBook(), OrderBook(max_levels=None)
    snap = [[p, q] for p, q in _random_levels(rng, 90, 99.9, 80)], \
           [[p, q] for p, q in _random_levels(rng, 100, 110, 80)]
    full.apply_snapshot(1, *snap)
    plain.apply_snapshot(1, *snap)
    _same(full, plain)
    for _ in range(300):
        diff = (_random_levels(rng, 90, 99.9, 4), _random_levels(rng, 100, 110, 4))
        full.apply_levels(*diff)
        plain.apply_levels(*diff)
        _same(full, plain)


def test_a_print_does_to_the_book_what_it_did_before():
    """`consume` is the frozen engine's print rule, only faster."""
    rng = random.Random(2)
    old = Backtester([], None, Strategy(), 0, n_book_levels=None)
    new = BacktesterV2([], None, Strategy(), 0, EMPTY)
    for k in range(400):
        diff = (_random_levels(rng, 90, 99.9, 6), _random_levels(rng, 100, 110, 6))
        tr = Trade(ts=k, trade_id=k, price=round(rng.uniform(95, 105), 1),
                   qty=rng.choice([0.2, 0.5, 4.0]), is_buyer_maker=rng.random() < 0.5)
        for bt in (old, new):
            bt.book.apply_levels(*diff)
            bt._consume_print(tr)
        _same(new.book, old.book)


def test_float_dust_does_not_keep_a_traded_price_alive():
    # 0.5 minus five times 0.1 is 3e-17, not 0
    for bt in (Backtester([], None, Strategy(), 0, n_book_levels=None),
               BacktesterV2([], None, Strategy(), 0, EMPTY)):
        bt.book.apply_levels([[100.0, 0.5], [99.0, 1.0]], [])
        for k in range(5):
            bt._consume_print(Trade(ts=k, trade_id=k, price=100.0, qty=0.1,
                                    is_buyer_maker=True))
        assert bt.book.best_bid == 99.0
        # one lot (1e-5) left is a real order and has to stay
        bt._consume_print(Trade(ts=9, trade_id=9, price=99.0, qty=0.99999,
                                is_buyer_maker=True))
        assert bt.book.best_bid == 99.0


def test_levels_far_behind_the_best_are_not_forgotten():
    bids = [[1000 - i, 1.0] for i in range(900)]
    full, trimmed = FullBook(), OrderBook(max_levels=50)
    for book in (full, trimmed):
        book.apply_snapshot(1, bids, [[1001, 1.0]])
        for i in range(800):                    # the best 800 go, one at a time
            book.apply_levels([[1000 - i, 0.0]], [])
    assert trimmed.best_bid is None
    assert full.best_bid == 200 and len(full.bids) == 100


def test_resting_orders_from_the_snapshot_are_in_the_book():
    snap = {"lastUpdateId": 0, "bids": [["99.0", "2.0"]], "asks": [["101.0", "3.0"]]}
    # nothing in the stream ever touches these two levels
    events = build_market_events([_depth(1, 1, bids=[(98.0, 1.0)])], [])
    old, new = Backtester(events, None, Strategy(), 0), \
        BacktesterV2(events, None, Strategy(), 0, snap)
    old.run()
    new.run()
    assert old.book.best_bid == 98.0 and old.book.best_ask is None
    assert new.book.best_bid == 99.0 and new.book.best_ask == 101.0


class _NeverTrades(Strategy):
    """Leaves the whole parent to the market order at the deadline."""

    def on_decision(self, ctx):
        return []


def _burst():
    """What happened to a BTCUSDT sell parent on 12 Dec 2026, in small.

    The recorded book has 300 bids, 1 BTC every $0.25. Inside one 100 ms
    interval 60 sell prints of 1 BTC walk it down by $15, and the parent's
    deadline (counted in events) falls inside the burst. A tiny stray bid 10%
    below the market is the only bid the 50-level book has left by then.
    """
    top, stray = 47700.0, 42947.73
    bids = [(top - 0.25 * i, 1.0) for i in range(300)]
    depths = [_depth(100, 1, bids=bids, asks=[(top + 0.01, 5.0)]),
              # one bid is cancelled, which makes room for the stray quote
              _depth(200, 2, bids=[(top - 0.25 * 49, 0.0), (stray, 0.001)])]
    prices = [top - 0.25 * i for i in range(61) if i != 49]
    trades = [Trade(ts=230 + k // 10, trade_id=k, price=p, qty=1.0, is_buyer_maker=True)
              for k, p in enumerate(prices)]
    return build_market_events(depths, trades), top, stray, prices[-1]


def _sell_at_deadline(engine, events, arrival_mid, *args, latency=0, deadline=None, **kw):
    predictor = SimpleNamespace(store=SimpleNamespace(mid_at=lambda seq: arrival_mid))
    bt = engine(events, predictor, _NeverTrades(), latency, *args, **kw)
    bt.set_schedule([(Side.SELL, 0, deadline or len(events) - 1)])
    return bt.run()


def test_burst_through_fifty_levels_does_not_fill_at_a_stray_quote():
    events, top, stray, last_print = _burst()

    frozen = _sell_at_deadline(Backtester, events, top)
    assert [f.price for f in frozen] == [stray]             # the bug: 10% away
    unlimited = _sell_at_deadline(Backtester, events, top, n_book_levels=None)
    assert unlimited[0].price > last_print - 0.5            # the 50 levels are why

    def check(fills):
        assert sum(f.qty for f in fills) == pytest.approx(0.5)  # the whole parent
        assert all(last_print - 0.5 < f.price < last_print for f in fills)

    check(_sell_at_deadline(BacktesterV2, events, top, EMPTY))

    # same thing when the 300 bids were already there before the recording
    first = events[0].depth
    snap = {"lastUpdateId": 0, "bids": first.bids, "asks": first.asks}
    first.bids, first.asks = [], []
    check(_sell_at_deadline(BacktesterV2, events, top, snap))


def test_latency_still_reaches_the_engine():
    events, top, _, _ = _burst()

    def fills(*args, **kw):
        return [(f.ts, f.price, f.qty) for f in
                _sell_at_deadline(*args, deadline=20, **kw)]

    slow = fills(BacktesterV2, events, top, EMPTY, latency=1)
    assert slow == fills(Backtester, events, top, latency=1, n_book_levels=None)
    assert slow != fills(BacktesterV2, events, top, EMPTY, latency=0)
