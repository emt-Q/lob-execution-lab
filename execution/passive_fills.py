"""BacktesterV2 with passive fills the queue model leaves out.

`QueueSimulator` fills a resting order only when a trade prints at exactly its
price and the queue in front of it is used up. The recorded market does not
know our orders are there, so it can also go straight past them. This engine
adds two cases. For a resting buy (sells are the mirror image):

  * a sell prints below our price. That seller would have reached us first, so
    we get filled, for at most the quantity of the print;
  * a depth update shows asks at or below our price. Those sellers would have
    traded with us, for at most the quantity shown there. Orders of ours that
    rest at the same time share it, and what they took does not count again.

Either way we get our own limit price and pay the maker fee. As everywhere in
this backtest, nobody else reacts to our order.

An ask below our price is clear. An ask at exactly our price is not, and
`at_touch` switches that case on (default) or off. Mostly it is the rest of a
limit order that took everything at the ask on arrival and stayed there: with
`at_touch` it is filled as soon as the ask is refilled, without it only when
the price moves through it. Running both shows how much this one assumption
matters. The two are not error bars.

Limits are rounded to the tick here. The strategies send best + 0.01 as a
float, and 1569.12 + 0.01 is just below 1569.13, so the older engines neither
take the ask at 1569.13 nor fill on a print there.

Still missing: what we take stays in the recorded book. A parent worked in
small orders can take the same quote several times, a single market order can
not.
"""
from __future__ import annotations

import dataclasses
from itertools import takewhile

from core.types import Side
from execution.backtester_v2 import BacktesterV2
from execution.queue_model import QueueSimulator, RestingOrder


class TradeThroughQueues(QueueSimulator):
    """FIFO queues that also fill orders a print has traded through."""

    def __init__(self):
        super().__init__()
        self.resting: dict[int, RestingOrder] = {}

    def join(self, order, market_qty: float) -> None:
        super().join(order, market_qty)
        self.resting[order.order_id] = order

    def cancel(self, order) -> None:
        super().cancel(order)
        self.resting.pop(order.order_id, None)
        q = self.queues.get(self._key(order.side, order.price))
        if q is not None:       # a dead block would stop the next print there
            q.blocks = [b for b in q.blocks if b.alive]

    def take(self, order, qty: float) -> None:
        """Remove `qty` of our own order from its queue."""
        for b in self.queues[self._key(order.side, order.price)].blocks:
            if b.order_id == order.order_id:
                b.qty = max(0.0, b.qty - qty)

    def by_priority(self) -> list[RestingOrder]:
        """Our resting orders, best price first on each side, then oldest."""
        return sorted(self.resting.values(), key=lambda o: -o.price * o.side.sign)

    def on_trade(self, tr) -> list[tuple[int, float]]:
        side = tr.aggressor_side.opposite
        fills, left = [], tr.qty
        for o in self.by_priority():
            if o.side is side and (o.price - tr.price) * side.sign > 0:
                q = min(o.remaining, left)
                if q > 1e-12:
                    self.take(o, q)
                    fills.append((o.order_id, q))
                    left -= q
        if left <= 1e-12:
            return fills
        return fills + super().on_trade(dataclasses.replace(tr, qty=left))


class PassiveFillBacktester(BacktesterV2):
    def __init__(self, *args, at_touch: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.queues = TradeThroughQueues()
        self.at_touch = at_touch
        self._already: dict[int, float] = {}    # order_id -> shown qty that is used up
        # run() has no hook between a depth update and the decisions made on it
        apply_levels = self.book.apply_levels

        def apply_then_fill(bids, asks):
            apply_levels(bids, asks)
            self._fill_crossed()

        self.book.apply_levels = apply_then_fill

    def _reach(self, order) -> float:
        """The last price on the other side that counts as crossing `order`."""
        half_tick = self.tick / 2 if self.at_touch else -self.tick / 2
        return order.price + half_tick * order.side.sign

    def _execute_submit(self, op, a, parent) -> None:
        if a.limit_price is not None:
            ticks = round(a.limit_price / self.tick)
            a = dataclasses.replace(a, limit_price=round(ticks * self.tick, 8))
        super()._execute_submit(op, a, parent)
        order = self.queues.resting.get(op.order_id)
        if order is not None:                   # part of it may have swept on arrival
            reach, sign = self._reach(order), order.side.sign
            swept = takewhile(lambda f: f.order_id == order.order_id, reversed(self.fills))
            self._already[order.order_id] = sum(
                f.qty for f in swept if (reach - f.price) * sign >= 0)

    def _fill_crossed(self) -> None:
        orders = self.queues.by_priority()
        for o in orders:
            other = "ask" if o.side is Side.BUY else "bid"
            shown = self.book.qty_up_to(other, self._reach(o))
            already = self._already[o.order_id] = min(self._already[o.order_id], shown)
            parent = self.parents[o.parent_id]
            q = min(shown - already, o.remaining, parent.total - parent.filled)
            if q > 1e-9:
                self._emit_fill(o, parent, o.price, q,
                                self.events[self._cur_seq].ts, self._cur_seq, maker=True)
                self.queues.take(o, q)
                for x in orders:                # gone for our other orders as well
                    if x.side is o.side:
                        self._already[x.order_id] += q
                if o.remaining <= 1e-9 or parent.filled >= parent.total - 1e-9:
                    self.queues.cancel(o)
