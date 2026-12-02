"""Alternative cancel attributions for the queue model, used to bound it.

The depth feed only shows the total size at a price. When it drops by more
than the traded volume, somebody cancelled, but we can't see where in the
queue they were. `PriceQueue.reconcile` spreads that cancel pro-rata across
all market blocks. The two extremes are:

  ahead   cancels come out of the front of the queue first, so our orders
          move up as fast as possible (optimistic for fills);
  behind  cancels come out of the back first, so our position only improves
          once everything behind us is gone (pessimistic for fills).

The real answer is somewhere between, so running the backtest under both
gives an upper and lower bound on how much the results lean on pro-rata.
This lives outside queue_model.py on purpose: that file is hashed by the
pre-registered holdout test and must not change.
"""
from __future__ import annotations

from execution.queue_model import Block, PriceQueue, QueueSimulator, RestingOrder

MODES = ("pro_rata", "ahead", "behind")


class AttributedPriceQueue(PriceQueue):
    def __init__(self, side, price, market_qty, mode: str = "pro_rata"):
        if mode not in MODES:
            raise ValueError(f"unknown cancel mode {mode!r}")
        super().__init__(side, price, market_qty)
        self.mode = mode

    def reconcile(self, aggregate_qty: float) -> None:
        if self.mode == "pro_rata":
            return super().reconcile(aggregate_qty)
        self.trade_volume_since_reconcile = 0.0
        market_blocks = [b for b in self.blocks if b.alive and b.order_id is None]
        cancel = sum(b.qty for b in market_blocks) - aggregate_qty
        if cancel > 1e-10:
            order = market_blocks if self.mode == "ahead" else market_blocks[::-1]
            for b in order:
                take = min(b.qty, cancel)
                b.qty -= take
                cancel -= take
                if cancel <= 1e-12:
                    break
        elif cancel < -1e-10:
            self.blocks.append(Block(-cancel))
        self.blocks = [b for b in self.blocks if b.alive and b.qty > 1e-12]


class AttributedQueueSimulator(QueueSimulator):
    """Drop-in for QueueSimulator; set `bt.queues = AttributedQueueSimulator(mode)`."""

    def __init__(self, mode: str = "pro_rata"):
        if mode not in MODES:
            raise ValueError(f"unknown cancel mode {mode!r}")
        super().__init__()
        self.mode = mode

    def join(self, order: RestingOrder, market_qty: float) -> None:
        key = self._key(order.side, order.price)
        if key not in self.queues:
            self.queues[key] = AttributedPriceQueue(order.side, order.price,
                                                    market_qty, self.mode)
        self.queues[key].append_ours(order.remaining, order.order_id)
