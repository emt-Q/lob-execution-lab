# Second-symbol test plan (ETHUSDT)

Written and committed on 3 Dec 2026, before any ETHUSDT data was recorded.
The commit time of this file is the proof of that.

## Why

Every result so far, the holdout included, is on BTCUSDT. A real edge in
timing market orders should not depend on one symbol. ETHUSDT has the same
one-cent tick, but at about $1,580 a tick is about 0.63 bps of price against
about 0.02 bps for BTCUSDT, so the spread is much wider in relative terms.
That makes it a harder test, not a copy of the first one.

## What stays fixed

Nothing in the backtest changes. `scripts/12_second_symbol.py` first runs the
holdout script's own plan check (`holdout/plan.json`: every parameter and the
sha256 of every source file), so it refuses to run if any of that code has
changed. It then reuses the holdout script's per-segment procedure and tests
unchanged.

The only values that change are the order sizes, so that each parent order
has about the same dollar size as on BTCUSDT (0.5 BTC ≈ $28,200 at
$56,400; BTC/ETH ≈ 35.7 on 3 Dec 2026):

| | BTCUSDT | ETHUSDT |
|---|---|---|
| parent order | 0.5 BTC | 18 ETH |
| child order | 0.1 BTC | 3.6 ETH |

These were set from the two spot prices on 3 Dec 2026 and will not be changed
after the data comes in.

## Data

Every ETHUSDT segment recorded by the `record-live-data` workflow whose first
depth update is after **2026-12-03 06:30 UTC**, at least 30 minutes long and
with no sequence gaps. The first batch is one workflow run of 330 minutes in
hourly segments. No segment is picked by hand.

## Tests

The same three tests as `holdout/PLAN.md`, per parent order, paired on the
same schedule and pooled over all segments. A test passes if the mean is
above zero and the t-stat is at least 2.0.

| test | latency | quantity | BTCUSDT holdout |
|---|---|---|---|
| E1 adaptive beats market orders | 0 ms | IS(take) − IS(adaptive) | +0.16 bps, t = 11.2 |
| E2 adaptive beats market orders | 100 ms | IS(take) − IS(adaptive) | +0.09 bps, t = 4.2 |
| E3 the forecast adds value | 0 ms | IS(no forecast) − IS(adaptive) | +0.08 bps, t = 7.4 |

## Rules for reporting

* Run once on all qualifying segments and put the result in the README
  whether it passes or not.
* A failure is a finding: it would mean the edge is specific to BTCUSDT or to
  a one-tick spread that is tiny relative to price.
