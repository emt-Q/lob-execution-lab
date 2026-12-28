"""The execution backtester with the whole recorded book behind it.

`execution/backtester.py` is hashed by the pre-registered tests
(holdout/plan.json) and has to stay as it is for them to be rerun. It has two
faults in how it keeps the exchange's book:

  * it starts from an empty book and only sees the diffs, so an order that was
    resting before the recording and never changed is missing;
  * it keeps the best 50 levels and forgets the rest for good. When a burst of
    trades eats through those 50, the levels behind them are gone too, and a
    market order can fill against whatever stray quote is left (on 12 Dec 2026
    that was 10% away from the market, see the README).

This version loads the snapshot and keeps every level. Everything else, the
latency timeline, the queues, the deadline and what a trade print does to the
book between depth updates, is inherited unchanged.
"""
from __future__ import annotations

import config
from core.full_book import FullBook
from execution.backtester import Backtester


class BacktesterV2(Backtester):
    def __init__(self, events, predictor, strategy, latency_ms: int,
                 snapshot: dict, tick: float = config.TICK_SIZE):
        super().__init__(events, predictor, strategy, latency_ms, tick)
        self.book = FullBook()
        self.book.apply_snapshot(snapshot["lastUpdateId"],
                                 snapshot["bids"], snapshot["asks"])

    def _consume_print(self, tr) -> None:
        self.book.consume("bid" if tr.is_buyer_maker else "ask",
                          tr.price, tr.qty)
