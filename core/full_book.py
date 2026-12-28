"""L2 book that remembers every price level.

`OrderBook(max_levels=50)`, which the frozen tests use, throws away whatever
is not among the best 50 levels. A level that was dropped only comes back if
it happens to change again. On BTCUSDT 50 levels are about $6, so after a
fast move the simulated book can be nearly empty where the real one is not.

`FullBook` has the same interface but keeps everything, with the prices in
sorted lists so the best price and a sweep stay cheap with thousands of
levels.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right, insort

from core.orderbook import OrderBook


class FullBook(OrderBook):
    def __init__(self):
        super().__init__(max_levels=None)
        self._bid_px: list[float] = []      # ascending: best bid is last
        self._ask_px: list[float] = []      # ascending: best ask is first

    # -- mutation ----------------------------------------------------------
    def apply_snapshot(self, last_update_id: int, bids, asks) -> None:
        super().apply_snapshot(last_update_id, bids, asks)
        self._bid_px, self._ask_px = sorted(self.bids), sorted(self.asks)

    def apply_levels(self, bids, asks) -> None:
        for p, q in bids:
            self._set(self.bids, self._bid_px, float(p), float(q))
        for p, q in asks:
            self._set(self.asks, self._ask_px, float(p), float(q))

    @staticmethod
    def _set(book: dict, prices: list, p: float, q: float) -> None:
        if q == 0.0:
            if p in book:
                del book[p]
                del prices[bisect_left(prices, p)]
        else:
            if p not in book:
                insort(prices, p)
            book[p] = q

    def consume(self, side: str, price: float, qty: float) -> None:
        """A trade of `qty` printed at `price` against the resting `side`.

        Nothing better than `price` can still be resting, and `qty` is gone
        from the level itself.
        """
        if side == "bid":
            book, prices = self.bids, self._bid_px
            k = bisect_right(prices, price)
            gone, prices[k:] = prices[k:], []
        else:
            book, prices = self.asks, self._ask_px
            k = bisect_left(prices, price)
            gone, prices[:k] = prices[:k], []
        for p in gone:
            del book[p]
        if price in book:
            left = book[price] - qty
            self._set(book, prices, price, left if left > 1e-12 else 0.0)

    # -- views -------------------------------------------------------------
    @property
    def best_bid(self) -> float | None:
        return self._bid_px[-1] if self._bid_px else None

    @property
    def best_ask(self) -> float | None:
        return self._ask_px[0] if self._ask_px else None

    def levels(self, side: str, n: int) -> list[tuple[float, float]]:
        if side == "bid":
            return [(p, self.bids[p]) for p in self._bid_px[::-1][:n]]
        return [(p, self.asks[p]) for p in self._ask_px[:n]]

    def qty_up_to(self, side: str, price: float) -> float:
        """Quantity shown on `side` from its best price up to and including `price`."""
        total = 0.0
        if side == "bid":
            for p in reversed(self._bid_px):
                if p < price:
                    break
                total += self.bids[p]
        else:
            for p in self._ask_px:
                if p > price:
                    break
                total += self.asks[p]
        return total

    def walk(self, side: str, qty: float) -> tuple[float, list[tuple[float, float]], float]:
        """Same as `OrderBook.walk`, without sorting the whole book first."""
        book = self.asks if side == "buy" else self.bids
        prices = self._ask_px if side == "buy" else reversed(self._bid_px)
        fills, remaining, notional = [], qty, 0.0
        for p in prices:
            if remaining <= 0:
                break
            take = min(book[p], remaining)
            fills.append((p, take))
            notional += p * take
            remaining -= take
        vwap = notional / (qty - remaining) if qty - remaining > 0 else 0.0
        return vwap, fills, remaining
