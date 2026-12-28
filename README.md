# LOB Execution Lab — Limit vs Take, Latency & Adverse Selection

[![tests](https://github.com/emt-Q/lob-execution-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/emt-Q/lob-execution-lab/actions/workflows/tests.yml)

## At a glance

**Question.** When you have to buy or sell a fixed amount within a short
deadline, can a short-horizon order-flow forecast make the trade cheaper
than sending market orders right away, and does posting limit orders help?

**Answer, from pre-registered tests on live Binance L2 data** (plan, code
hashes and pass rules committed before the data existed; each test run once):

| shortfall saved vs. market orders | BTCUSDT, 5 h holdout | ETHUSDT, 4 h second symbol |
|---|---|---|
| adaptive strategy, 0 ms latency | **+0.16 bps** (t = 11.2) | **+0.39 bps** (t = 5.9) |
| adaptive strategy, 100 ms latency | **+0.09 bps** (t = 4.2) | **+0.22 bps** (t = 3.5) |
| part due to the forecast, 0 ms | +0.08 bps (t = 7.4) | +0.22 bps (t = 5.3) |

A pre-registered **one-week test** (8–14 Dec 2026, ~141 hours and ~30,000
parents per symbol) then passed 5 of its 6 tests: adaptive beat market
orders on both symbols at 0 and 100 ms (BTC +0.19 / +0.15 bps, ETH +0.45 /
+0.29 bps, all t ≥ 5). The BTCUSDT forecast test failed (t = 1.7); four
parents hit by a simulator artifact decide that result
([details](#one-week-test-814-dec-2026-pre-registered)).

**These numbers are too high.** The simulator filled a resting order only on
trades at exactly its price and missed the fills that come when the market
moves through it. With those added (post hoc,
[details](#the-missing-passive-fills-post-hoc)):

| bps saved, as tested → with the added fills | BTC, 5 h | ETH, 4 h | BTC, week | ETH, week |
|---|---|---|---|---|
| adaptive strategy, 0 ms | +0.16 → **+0.11** | +0.39 → **+0.17** | +0.19 → **+0.15** | +0.45 → **+0.29** |
| adaptive strategy, 100 ms | +0.09 → **+0.01** (t = 0.8) | +0.22 → **+0.07** (t = 1.4) | +0.15 → **+0.04** | +0.29 → **+0.11** |
| part due to the forecast, 0 ms | +0.08 → +0.02 to +0.04 | +0.22 → −0.02 to +0.04 | +0.06 → 0.00 to +0.03 | +0.22 → +0.02 to +0.08 |

So the strategy still beats market orders at 0 ms, but by less than first
reported. At 100 ms little is left, and the forecast's own part is small at
0 ms and negative at 100 ms. One known bias in the strategy's favour is still
in these numbers
([what we take stays in the book](#still-wrong-what-we-take-stays-in-the-book)).

* The edge comes from **timing market orders**, not from resting orders. With
  the added fills 10 to 23% of the quantity fills passively, and that makes
  the strategy worse, because resting orders fill mostly when the price is
  moving against them.
* It fades with latency, mostly because the forecast (about half a second
  ahead) goes stale (this plot is without the added fills):

![shortfall saved vs latency](docs/latency_decay.png)

**Limits, stated up front.** With the added fills the saving at 0 ms is about
$0.3 (BTC) and $0.5 (ETH) on a ~$28,000–30,000 parent order, far below the
10 bps taker fee, so this is research on execution cost, not a profitable
strategy. Most of the data is one week in December 2026 on one venue. The
simulator works from 100 ms L2 snapshots, not order-level data. Results that
came out weaker or wrong are reported in place: the table above, a peak in the
latency curve that turned out to be a simulator artifact, and the BTCUSDT
forecast test that failed in the one-week test.

## What it does

An execution backtest built for Binance public L2 data
(`BTCUSDT`, `ETHUSDT`). The project reconstructs a tick-by-tick limit order book,
simulates **FIFO queue positions with partial fills, cancellations, latency
and quote replacement**, predicts short-horizon mid-price moves from
order-flow signals, and compares four execution strategies across a latency
ladder.

> **Data:** live Binance L2 data: `BTCUSDT`, 2.4 hours used for development
> (3 sessions, 30 Nov 2026) and 5 more hours held out for a pre-registered
> test (1 Dec 2026); `ETHUSDT`, 4 hours for a pre-registered second-symbol
> test (3 Dec 2026); plus a deterministic synthetic stream
> (`data/synthetic.py`) in the same schema that the pipeline is checked on.

> The point of this project is **not** a high Sharpe ratio. It is to answer:
>
> 1. **Under what conditions is posting a limit order better than taking?**
> 2. **How much signal strength is required to offset queueing and
>    latency?**
> 3. **Why does an order-flow signal that looks like alpha die once fill
>    selectivity (the winner's curse) is accounted for?**

## Headline results

**Pre-registered holdout.** Parameters, source-file hashes and pass rules were
frozen and pushed before 5 hours of new BTCUSDT data were looked at. On that
data the adaptive strategy (which mostly times its market orders with a
short-horizon order-flow forecast) beat immediate market orders on
implementation shortfall by **0.16 bps at 0 ms (t = 11.2)** and **0.09 bps at
100 ms (t = 4.2)**, over ~1,000 paired parent orders, positive in all 5
hourly segments. All three pre-registered tests passed (details below).

**Second symbol.** The same frozen test, planned and committed before any
ETHUSDT data was recorded, passed on 4 hours of ETHUSDT: **0.39 bps at 0 ms
(t = 5.9)** and **0.22 bps at 100 ms (t = 3.5)**, ~800 paired parent orders,
positive in all 4 segments. So the edge is not specific to BTCUSDT.

**Correction.** Both tests ran on a simulator that misses some passive fills.
With them added, 0.11 bps (t = 9.1) and 0.17 bps (t = 3.3) are left at 0 ms.
At 100 ms, 0.01 bps (t = 0.8) and 0.07 bps (t = 1.4) are left, which these
segments cannot tell from zero
([details](#the-missing-passive-fills-post-hoc)). Everything else in this
README is from the original simulator unless it says otherwise.

On the 2.4 hours used for development the same gaps were 0.23 bps (t = 5.5)
and 0.15 bps (t = 3.9), so the holdout edge is about a third smaller. Leakage checks (lagged features, shuffled
labels, a stale signal, a time-shuffled placebo) all behave the way a real
signal should.

Joining the best bid/ask is **worse than taking** at every latency
(−0.13 to −0.18 bps): resting orders mostly fill when the forecast is against
them.

**Scale check:** all of this is a fraction of a basis point next to the
10 bps Binance VIP-0 fee, so every strategy nets about **−10 bps** vs arrival.
The findings are about relative execution quality, not a profitable strategy.

## Pre-registered holdout test

The dev results above were not a clean out-of-sample test: the adaptive
thresholds were re-expressed in forecast standard deviations after seeing the
dev data. So before the next recording was downloaded,
[`holdout/PLAN.md`](holdout/PLAN.md) and `holdout/plan.json` fixed the
parameters, the sha256 of the 12 source files the backtest uses, which data
counts as holdout (segments starting after 2026-12-01 00:08 UTC, at least
30 minutes, no sequence gaps) and the pass rule (mean > 0 and t >= 2).
`scripts/08_holdout_test.py` refuses to run if anything differs.

It was run once on the GitHub Actions recording of 1 Dec 2026 (6 hourly
segments; the last, 29 minutes long, falls under the 30-minute rule):

| test | latency | gap (bps) | t | segments > 0 | dev result |
|---|---|---|---|---|---|
| H1 adaptive beats market orders | 0 ms | +0.159 | 11.2 | 5 / 5 | +0.23, t = 5.5 |
| H2 adaptive beats market orders | 100 ms | +0.090 | 4.2 | 5 / 5 | +0.15, t = 3.9 |
| H3 forecast adds value (vs. no forecast) | 0 ms | +0.082 | 7.4 | | +0.15, t = 5.5 |

Treating each hourly segment as one observation instead of each parent gives
t = 13.4 at 0 ms (segment means 0.12 to 0.19 bps) and t = 6.0 at 100 ms.
Neighbouring parents see the same market moves, so the per-parent t-stats
could overstate things; a circular block bootstrap within each segment
(`scripts/09_block_bootstrap.py`, blocks of 1 to 25 parents) leaves them
where they were: t = 11.3 to 11.9 at 0 ms (95% interval 0.13 to 0.19 bps)
and 4.1 to 5.0 at 100 ms. Lag-1 autocorrelation of the adaptive-vs-take gaps is under 0.05.
The same check on the dev data gives t = 5.2 to 5.5 at 0 ms. Tables are in
`results/holdout/bootstrap.csv` and `results/live/bootstrap.csv`.

In dollars (`scripts/10_fees_and_dollars.py`): a parent order is 0.5 BTC,
about $30,000, so the holdout gap is $0.48 per parent at 0 ms and $0.27 at
100 ms, or $0.95 and $0.54 per BTC. Both strategies pay the taker fee on what
they take, and the adaptive strategy fills only about 2% of its quantity
passively, so with equal maker and taker fees the gap does not change with
the fee level; a maker fee below the taker fee widens it slightly (0.16 to
0.37 bps at 0 ms if makers pay nothing and takers pay 10 bps). In absolute
terms the adaptive strategy still pays 0.05 bps against the arrival mid
before fees on the holdout data (it earned 0.09 bps on the dev data), so
there is no fee level at which it makes money on its own. Tables are in
`results/holdout/fees_and_dollars*.csv` and `results/live/fees_and_dollars*.csv`.

The queue model can't see who cancels, so it spreads cancels pro-rata over
the queue. `scripts/11_cancel_bounds.py` reruns the holdout with the two
extremes: every cancel in front of us (most passive fills) and every cancel
behind us (fewest). The adaptive strategy's maker share moves from 0.9% to
2.9% at 0 ms, but the gap over market orders barely moves: 0.163 bps
(t = 11.4) with cancels behind, 0.158 bps (t = 11.2) with cancels ahead, and
0.159 bps with pro-rata, positive in 5/5 segments each time. At 100 ms it is
0.083 to 0.100 bps (t = 4.0 to 4.5). More passive fills slightly lower the
gap, which fits the edge coming from when the strategy takes, not from
resting orders getting filled. The forecast's own contribution stays at
0.08 to 0.09 bps (t > 7) at 0 ms. Table: `results/holdout/cancel_bounds.csv`.
Both extremes still fill us only on trades at our own price, so they do not
cover [the missing passive fills](#the-missing-passive-fills-post-hoc), which
matter much more.
Per-parent numbers are in `results/holdout/`. The frozen code is commit
`e95864f`; later changes to those files mean the script has to be run from
that commit to reproduce this.

## Second symbol: ETHUSDT

Every result above is on BTCUSDT. [`holdout/ETH_PLAN.md`](holdout/ETH_PLAN.md)
was committed on 3 Dec 2026 before any ETHUSDT data was recorded. It reruns
the same three tests with the same frozen code (`scripts/12_second_symbol.py`
runs the holdout plan check first) and changes only the order sizes, to
18 ETH parents and 3.6 ETH children, so each parent is about the same dollar
size as 0.5 BTC. ETHUSDT has the same one-cent tick, but a tick is about
0.63 bps of its price against about 0.02 bps for BTCUSDT.

One workflow run recorded six hourly segments. By the pre-registered rules
the first was dropped because it started before the 06:30 UTC cutoff, and the
last because it was 29.1 minutes long (minimum 30), leaving 4 hours
(07:13 to 11:13 UTC). The script was run once.

| test | latency | parents | mean (bps) | t-stat | segments positive | BTCUSDT holdout |
|---|---|---|---|---|---|---|
| E1 adaptive beats market orders | 0 ms | 798 | **+0.39** | **5.9** | 4/4 | +0.16, t = 11.2 |
| E2 adaptive beats market orders | 100 ms | 799 | **+0.22** | **3.5** | 4/4 | +0.09, t = 4.2 |
| E3 the forecast adds value | 0 ms | 798 | **+0.22** | **5.3** | 4/4 | +0.08, t = 7.4 |

All three passed. The gap in bps is larger than on BTCUSDT, which fits the
wider relative spread: on ETHUSDT a badly timed market order gives up more of
the price. The t-stats are lower because there are fewer parents and the
per-parent outcomes are noisier. This is one morning of data, so it shows the
edge carries to a second symbol, not that it holds in every regime.
Per-parent numbers are in `results/eth/`.

The holdout's three follow-up checks, rerun on the same four segments with
the ETH order sizes (`scripts/13_eth_robustness.py`):

* **Dependence.** A block bootstrap (blocks of 1 to 25 parents) gives
  t = 5.7 to 6.4 at 0 ms (95% interval about 0.25 to 0.52 bps) and 3.5 to
  4.0 at 100 ms. With each segment as one observation, t = 6.4 and 3.2.
  Lag-1 autocorrelation of the gaps is under 0.04.
* **Dollars and fees.** A parent is about $27,900, so the gap is $1.08 per
  parent at 0 ms and $0.61 at 100 ms. The adaptive strategy fills only 1 to
  1.5% passively, so with equal maker and taker fees the gap does not change.
  Before fees it still pays 0.13 bps against the arrival mid, so as on
  BTCUSDT there is no absolute profit.
* **Cancel rule.** Putting every cancel ahead of or behind our order moves
  the maker share between 0.5% and 1.7% and the gap by under 0.01 bps.

One result is weaker than on BTCUSDT and was not part of the pre-registered
tests: at 100 ms the forecast's own contribution (no forecast vs. adaptive)
is +0.02 bps, t = 0.5, against +0.06 bps, t = 3.1 on BTCUSDT. At 100 ms the
gap over market orders on ETHUSDT therefore comes mostly from the strategy's
rules rather than from the forecast. Tables: `results/eth/bootstrap.csv`,
`results/eth/fees_and_dollars*.csv`, `results/eth/cancel_bounds.csv`.

## One-week test, 8–14 Dec 2026 (pre-registered)

[`holdout/MULTIDAY_PLAN.md`](holdout/MULTIDAY_PLAN.md) fixed the data window,
the tests and a per-day check before any of this data was recorded; its
dated amendments (schedule moved, then replaced by a self-starting relay,
and an overlap rule) were all made before any of it was downloaded.
GitHub's scheduler started the first run 10 hours late, so 8 Dec has one
5.5-hour window; from 9 Dec 06:53 UTC to 14 Dec 23:58 UTC the relay
recorded both symbols without a break. `scripts/16_multiday_test.py` was run
once on all of it: **150 hourly segments per symbol, about 141 hours each,
~30,000 paired parent orders**. Three short segments from 8 Dec fell under
the 30-minute rule; no segments overlapped.

| test | BTCUSDT | ETHUSDT |
|---|---|---|
| M1 adaptive beats market orders, 0 ms | +0.19 bps, t = 5.5, 146/150 segments > 0 ✓ | +0.45 bps, t = 62.0, 150/150 ✓ |
| M2 adaptive beats market orders, 100 ms | +0.15 bps, t = 29.7, 148/150 ✓ | +0.29 bps, t = 33.0, 149/150 ✓ |
| M3 the forecast adds value, 0 ms | +0.06 bps, t = 1.7, 144/150 **✗ failed** | +0.22 bps, t = 38.2, 150/150 ✓ |

**Five of the six tests passed; BTCUSDT M3 failed.** The five that passed
also clear the Bonferroni level for six tests (t ≥ 2.64). The per-day check
passed for both: M1 was positive on 6 of 7 days for BTCUSDT and 7 of 7 for
ETHUSDT. On ETHUSDT the gap is about the same as in the 4-hour test
(+0.45 vs. +0.39 bps at 0 ms); on BTCUSDT the 100 ms gap is larger than in
the holdout (+0.15 vs. +0.09 bps).

### Why BTCUSDT M3 failed (post hoc, not part of the test)

The BTCUSDT result looks odd: M1 is positive in 146 of 150 segments but its
t-stat is only 5.5, against 29.7 at 100 ms, and 12 Dec is the one day with a
negative M1. A handful of parents explain it. In one (12 Dec, segment
08:40, parent 147) the adaptive strategy's shortfall is exactly 1000 bps
while market orders cost 0.001 bps. Tracing it: right after a depth update,
188 sell prints totalling 12.5 BTC arrived within 41 ms. The simulator keeps
only the best 50 price levels on each side, on BTCUSDT usually less than $10,
and forgets whatever lies behind them until it next changes. The burst traded
through all of them, so the only simulated bid left was a stray 0.001 BTC
order 10% below the mid. The recorded stream still had about 2,400 bids at
that moment, with 42 BTC within 10 bps of the mid. The parent's deadline is
counted in events, so it passed inside the burst, and its final market order
sold into that stray bid.

`scripts/17_multiday_outliers.py` shows how much a few such parents matter.
Leaving out parents whose shortfall in any strategy exceeds a cut-off:

| cut-off | BTC parents left out (0 ms) | BTC M1 | BTC M3 | ETH M3 |
|---|---|---|---|---|
| none (the test) | 0 of 29,879 | +0.19, t = 5.5 | +0.06, t = 1.7 | +0.22, t = 38.2 |
| 100 bps | 4 | +0.22, t = 43.6 | +0.09, t = 20.7 | +0.22, t = 38.2 |
| 50 bps | 8 | +0.23, t = 54.1 | +0.10, t = 28.3 | +0.22, t = 38.2 |
| 20 bps | 11 | +0.23, t = 55.3 | +0.10, t = 29.3 | +0.22, t = 38.2 |

Four parents out of nearly 30,000 decide whether BTCUSDT M3 passes. That is
an explanation, not a rescue: the pre-registered result stays a failure, and
any cleaned-up version needs a simulator fix (next section) and a new
pre-registered test. Some other artifacts hit all three strategies
equally (for example a BTCUSDT parent at 1220 bps in all three) and cancel
in the paired gaps. Tables: `results/multiday/result.csv`, `by_day.csv`,
`by_window.csv`, `outlier_sensitivity.csv`, `outliers_over_100bps.csv`.

### The same week with the whole book (post hoc)

`execution/backtester_v2.py` is the same engine on a book that starts from
the recorded snapshot and never drops a level (`core/full_book.py`). It is a
separate file because the original one is hashed by the pre-registered tests.
`scripts/18_multiday_full_book.py` reruns the week with only the engine
swapped:

| | BTCUSDT, 50 levels (the test) | BTCUSDT, all levels | ETHUSDT, 50 levels (the test) | ETHUSDT, all levels |
|---|---|---|---|---|
| M1 | +0.19, t = 5.5 | +0.22, t = 54.1 | +0.45, t = 62.0 | +0.44, t = 69.2 |
| M2 | +0.15, t = 29.7 | +0.15, t = 29.9 | +0.29, t = 33.0 | +0.28, t = 38.6 |
| M3 | +0.06, t = 1.7 | +0.10, t = 29.9 | +0.22, t = 38.2 | +0.22, t = 37.9 |
| largest shortfall at 0 ms | 1220 bps | 18 bps | 1000 bps | 47 bps |
| parents some strategy never filled, 0 ms | 121 | 0 | 52 | 0 |

The 12 Dec parent now costs 2.7 bps instead of 1000. On BTCUSDT at 0 ms that
and a few parents like it make the difference; the other rows hardly move.
This is not a second test. The week had been looked at before the fix was
written, and the pre-registered BTCUSDT M3 stays a failure.

### The missing passive fills (post hoc)

In both engines a resting order fills only when a trade prints at exactly its
price. In a real market it also fills when a trade goes through its price or
the opposite quote reaches it, which is mostly when the price is moving
against it. The adaptive strategy rests an order when the forecast is in its
favour, so leaving those fills out flatters it.

`execution/passive_fills.py` adds them at our limit price, for no more than
the quantity that traded or was shown. One case is a judgement call: the
opposite quote stops at exactly our price. "Touched" counts that as a fill,
"passed" waits until the quote is beyond our price.
`scripts/19_passive_fills.py` puts the segments of all three tests through
both, on the whole book (bps, t in brackets; where one number is given the two
versions agree to within 0.004 bps):

| | BTC, 5 h holdout | ETH, 4 h | BTC, week | ETH, week |
|---|---|---|---|---|
| **adaptive vs. market orders, 0 ms** | | | | |
| as tested | +0.16 (11.2) | +0.39 (5.9) | +0.19 (5.5) | +0.45 (62.0) |
| with the added fills | +0.11 (9.1) | +0.17 (3.3) | +0.15 (43.6) | +0.29 (61.7) |
| **adaptive vs. market orders, 100 ms** | | | | |
| as tested | +0.09 (4.2) | +0.22 (3.5) | +0.15 (29.7) | +0.29 (33.0) |
| with the added fills | +0.01 (0.8) | +0.07 (1.4) | +0.04 (11.7) | +0.11 (23.0) |
| **value of the forecast, 0 ms** | | | | |
| as tested | +0.08 (7.4) | +0.22 (5.3) | +0.06 (1.7) | +0.22 (38.2) |
| passed | +0.04 (4.0) | +0.04 (1.3) | +0.03 (9.5) | +0.08 (20.0) |
| touched | +0.02 (2.7) | −0.02 (−0.6) | −0.00 (−0.1) | +0.02 (4.8) |
| **value of the forecast, 100 ms** (never a test) | | | | |
| as tested | +0.06 (3.1) | +0.02 (0.5) | +0.08 (18.4) | +0.13 (18.0) |
| passed | −0.00 (−0.3) | −0.06 (−1.7) | −0.02 (−5.0) | −0.02 (−5.4) |
| touched | −0.01 (−0.8) | −0.08 (−2.2) | −0.03 (−8.3) | −0.05 (−11.7) |

* At 0 ms the adaptive strategy still beats market orders on all four data
  sets, with 45 to 70% of the gap the whole-book engine gave.
* At 100 ms the two short tests cannot tell the gap from zero. The week still
  can, at 30 to 40% of its earlier size.
* The forecast is worth little. At 0 ms its value depends on the judgement
  call, and at 100 ms it is negative on both symbols: resting an order because
  of a forecast that is already stale is worse than having no forecast.

With these fills the second tests (100 ms) on the BTCUSDT holdout and on
ETHUSDT would not have passed, nor would the ETHUSDT forecast test. The
pre-registered results stay on record as they were run, but the numbers to
quote are the ones with the added fills. This is not a new test: all of the
data had been looked at before. Table: `results/passive_fills/result.csv`.

### Still wrong: what we take stays in the book

The recorded book does not know about our orders. A parent worked in small
pieces can take the same quote again at every update, while one market order
for the whole parent has to walk up the book. That flatters the adaptive
strategy too, in every engine here. A first check on one BTCUSDT and one
ETHUSDT segment puts it at roughly 0.02 to 0.03 bps and 0.04 to 0.10 bps,
depending on how fast quotes are assumed to refill. At 100 ms that is more
than half of what was left on those segments. That is the next change.

## How fast the edge decays with latency

The pre-registered tests only looked at 0 and 100 ms.
`scripts/14_latency_decay.py` reruns the holdout procedure at 0, 10, 25, 50,
100, 250 and 500 ms on the same BTCUSDT holdout and ETHUSDT test segments.
None of the extra latencies were pre-registered, so this describes the curve
rather than testing it. At 0 and 100 ms it reproduces the numbers above. It
uses the original engine, so
[the missing passive fills](#the-missing-passive-fills-post-hoc) are missing
here as well and the levels are too high.

![shortfall saved vs latency](docs/latency_decay.png)

| latency | BTCUSDT adaptive vs take | BTCUSDT forecast value | ETHUSDT adaptive vs take | ETHUSDT forecast value |
|---|---|---|---|---|
| 0 ms | +0.16 (t = 11.2) | +0.08 (7.4) | +0.39 (5.9) | +0.22 (5.3) |
| 10 ms | +0.15 (4.8) | +0.08 (2.6) | +0.41 (5.8) | +0.25 (5.5) |
| 25 ms | +0.22 (10.8) | +0.14 (8.2) | +0.42 (5.6) | +0.27 (5.7) |
| 50 ms | +0.13 (6.4) | +0.10 (5.1) | +0.23 (3.3) | +0.11 (2.3) |
| 100 ms | +0.09 (4.2) | +0.06 (3.1) | +0.22 (3.5) | +0.02 (0.5) |
| 250 ms | +0.06 (3.1) | +0.04 (2.1) | +0.18 (2.7) | +0.05 (1.3) |
| 500 ms | +0.06 (3.2) | +0.05 (2.7) | +0.17 (2.9) | +0.05 (1.4) |

(bps, per-parent t-stat in brackets.)

* Up to 25 ms the gap does not shrink. Both symbols are highest at 25 ms
  rather than at 0 ms, and part of that is a simulator artifact (next
  section), so read the curve below 50 ms as "no measurable decay", not as
  a gain from latency.
* Between 25 and 100 ms the gap roughly halves on both symbols. Most of the
  drop is the forecast losing value: the forecast looks 5 book updates ahead
  (about half a second on the 100 ms depth stream), so a 100 ms delay uses
  up a large part of it.
* At 250 to 500 ms the gap over market orders is still positive
  (t ≈ 3) on both symbols, while the forecast's own value is small and, on
  ETHUSDT, not significant. What is left at high latency comes mostly from
  the strategy's rules, not from the forecast.

Table: `results/latency/latency_decay.csv`.

### Why the gap peaks at 25 ms: a simulator artifact

Strategies decide only on depth updates, which arrive about every 100 ms.
Between two updates the simulated book changes only through trade prints,
which can remove liquidity but never add it. An order sent at a depth update
that arrives 2L later, with 2L under ~100 ms, therefore meets a book that is
never thicker and often thinner than the real one. The market-order baseline
sends the whole parent at once and walks the most levels, so it is hit
hardest. `scripts/15_latency_bump.py` splits the gap into its sides:

| | BTCUSDT 0 → 25 ms | ETHUSDT 0 → 25 ms |
|---|---|---|
| market-order shortfall | +0.030 bps | +0.030 bps |
| market-order parents whose shortfall changed at all | 13% | 21% |
| ...of those, share that got worse | 98% | 94% |
| adaptive shortfall | −0.033 bps | −0.004 bps |
| change in the gap | +0.064 bps | +0.032 bps |

A delayed market order whose cost changes almost always gets worse, which is
what a book that only loses liquidity between snapshots would do. On ETHUSDT
this accounts for nearly all of the bump; on BTCUSDT for about half. The
other half, the adaptive strategy getting cheaper at 25 ms on BTCUSDT, comes
from a minority of parents improving a lot while slightly more than half get
a little worse, and this check does not explain it.

Once 2L reaches the update interval (L ≥ 50 ms) the order lands after the
next depth update and the artifact stops. From there the market-order
baseline is cheaper than at 0 ms (0.12 vs 0.21 bps on BTCUSDT at 100 ms),
possibly because liquidity refills after the moments parents start in; I
have not tested that. Either way it does not inflate the pre-registered
results: at 0 ms orders meet the freshly updated book, and at 100 ms the
baseline is cheaper, not dearer, than at 0 ms. Modelling sub-100 ms latency
properly would need a faster depth stream or order-level data. Tables:
`results/latency/bump_decomposition.csv`, per-parent data
`results/latency/per_parent.csv`.

## Quick start

```bash
pip install -r requirements.txt

# full pipeline on deterministic synthetic data (~few minutes):
python run_all.py

# ...or record live Binance L2 data first (30 min), then run on it:
python data/binance_client.py --minutes 30          # writes data/raw/live/<segment>.jsonl
python run_all.py --raw data/raw/live/<segment>.jsonl
python scripts/06_live_study.py                      # every segment, pooled
python scripts/08_holdout_test.py --raw-dir data/raw/holdout   # frozen holdout test
python scripts/09_block_bootstrap.py --per-parent results/holdout/per_parent.csv
python scripts/10_fees_and_dollars.py --raw-dir data/raw/holdout --min-minutes 30
python scripts/11_cancel_bounds.py --raw-dir data/raw/holdout --out results/holdout/cancel_bounds.csv
python scripts/12_second_symbol.py --raw-dir data/raw/eth          # pre-registered ETHUSDT rerun
python scripts/13_eth_robustness.py --raw-dir data/raw/eth         # bootstrap, fees, cancel bounds on ETH
python scripts/14_latency_decay.py --btc-dir data/raw/holdout --eth-dir data/raw/eth  # edge vs latency
python scripts/15_latency_bump.py --per-parent results/latency/per_parent.csv     # the 25 ms artifact
python scripts/16_multiday_test.py --raw-dir data/raw/multiday     # pre-registered one-week test
python scripts/17_multiday_outliers.py                               # post-hoc outlier check
python scripts/18_multiday_full_book.py --raw-dir data/raw/multiday  # the same week with the whole book
python scripts/19_passive_fills.py --raw-dir data/raw --jobs 6      # all three tests with the missing passive fills

# tests
python -m pytest tests/ -q
```

No API key is needed: depth snapshots, diff depth and trades are all public.
If `api.binance.com` geo-blocks you (HTTP 451, e.g. US IPs), the default
endpoint is Binance's public data mirror `data-api.binance.vision` /
`data-stream.binance.vision`, which serves identical data. Override with
`--endpoint {vision,binance.us,binance.com}`.

## What is built

| Requirement | Where |
|---|---|
| Reconstruct tick-by-tick book from Binance public L2 | `core/orderbook.py`, `data/binance_client.py` |
| FIFO queue position, partial fills, cancel, latency, quote replacement | `execution/queue_model.py`, `execution/backtester.py` |
| OFI, queue imbalance, microprice, trade sign, short-run volatility | `features/features.py` |
| Predict 1/5/20-tick mid-price movement | `model/predictor.py` |
| Four execution strategies | `execution/strategies.py` |
| Latency ladder 0/10/50/100 ms | `analysis/experiments.py` |
| Fill prob, time-to-fill, 1/5/20 markout, implementation shortfall, adverse selection, inventory, net PnL after fees, latency sensitivity | `analysis/metrics.py`, `results/summary.csv` |

## Methodology

### 1. Data and book reconstruction

We record three public streams for `BTCUSDT`:

* REST depth snapshot (`/api/v3/depth?limit=1000`) with `lastUpdateId`;
* diff depth stream (`@depth@100ms`): each event carries `U` (first update
  id), `u` (final update id) and changed price levels — a level with qty 0 is
  deleted, otherwise the aggregate qty is replaced;
* trade stream (`@trade`): price, qty and `m` (buyer-is-maker), which gives
  the aggressor sign.

Local reconstruction follows Binance's standard recipe: buffer diffs, fetch
the snapshot, discard diffs with `u <= lastUpdateId`, verify the first diff
satisfies `U <= lastUpdateId+1 <= u`, then enforce `U == previous_u + 1`
forever after (any gap is recorded by `BookReconstructor.gaps`). This yields
an exchange-time ground-truth book.

An offline, deterministic **synthetic LOB generator** (`data/synthetic.py`)
emits the exact same event schema. It is built on three latent variables: a
**fair price** driven by the permanent impact of signed trades plus regime
drift; a persistent **aggressor-pressure** process (AR(1) with sign-flipping
shocks) that makes buy/sell market orders cluster; and a **quoted mid** that
tracks fair with a lag (partial adjustment). The recorded book is always a
valid tight grid around the quoted mid; trades remove top-of-book size,
limit adds/cancels perturb quantities, and only levels leaving the grid are
cancelled. The lag between fair and quotes is what generates both the
short-horizon predictability and the adverse selection of resting orders.
It makes the entire pipeline reproducible without network access; all
results below are produced on it, and live data is a drop-in replacement.

### 2. FIFO queue model

A price level is an ordered list of **blocks** —
`[market qty][our order][market qty]...` — which is exactly price-time
priority:

* **queue position**: aggregate volume ahead of each of our orders;
* **partial fills**: an aggressive trade shrinks blocks front-to-back, so our
  order fills only after every block ahead of it is consumed;
* **cancellations**: aggregate depth decreases not explained by trade prints
  are cancellations; they are attributed **pro-rata across market blocks** —
  the unbiased queue-model assumption (we cannot observe who cancelled;
  "all cancels ahead" is optimistic, "all behind" is pessimistic; both
  extremes are in `execution/cancel_attribution.py` and the holdout result
  holds under each; orders the market trades or quotes through are a separate
  matter, see `execution/passive_fills.py`);
* **late joins**: aggregate qty increases append at the back (FIFO), so they
  never improve our position;
* **quote replacement**: cancelling and re-posting at a new price appends a
  fresh block — queue priority is forfeited.

### 3. Latency semantics

With one-way latency `L` (symmetric for market data and orders):

```
exchange:  event occurs at T
trader:    sees it at T + L          (market-data latency)
           decides on book containing only events with time <= T
order:     reaches exchange at T + 2L (order latency)
fills:     occur at exchange time
```

Decisions therefore use information delayed by `L`, and the order's queue
position is fixed from the book at its *arrival* time. The engine is a single
exchange-time event loop with due order operations interleaved with market
events; market orders and marketable limits sweep the book at arrival (not at
decision) time.

### 4. Signals and prediction

Per market event we compute:

* **queue imbalance** `QI = (Qb - Qa)/(Qb + Qa)` at top of book;
* **microprice** `(Pb·Qa + Pa·Qb)/(Qb + Qa)`, used as its deviation from
  mid in ticks;
* **order-flow imbalance (OFI)**, Cont–Kukanov–Stoikov (2013), window sum
  normalized by mean top-of-book depth;
* **trade sign flow** — aggressor-signed traded volume (and count) over a
  window;
* **short-run realized volatility** of mid returns, in tick units;
* spread in ticks.

Labels are the signed future mid move at horizons **h = 1, 5, 20 depth
updates** (continuous, in ticks) and a direction class (down / flat / up, with
a small deadband). Horizons count book updates, not raw events: on Binance the
diff-depth stream comes every 100 ms while trades are real time, so between
two depth updates the recorded book is stale. Counting in raw events let trade
flow "predict" the book catching up (about 90% directional accuracy, which is
leakage, not alpha). Model fitting, strategy decisions and markouts all run on
depth updates, and trades printed in between consume the stale liquidity they
hit, so a taker cannot fill against quotes that already traded. Validation is a **single chronological out-of-sample split**:
models are fit once on the first half of events, and every reported metric and
every backtest decision uses only the second half (no refitting, no
shuffling). Per horizon we fit a multinomial logistic regression for
direction (reported as a diagnostic) plus a ridge regression for the expected
signed move `E[Δmid]`, which is the forecast the adaptive strategy acts on.
No future information crosses a decision point.

### 5. Strategies

1. **market_take** — cross immediately; taker fee; no queue risk, full spread
   paid.
2. **join_best** — post at best bid/ask; maintain price priority (replace if
   the best on our side moves through us); market-take the residual on child
   timeout or parent deadline.
3. **improve_one_tick** — post one tick better. When the spread is one tick
   the order is marketable and degrades to taking; when the spread is wider it
   becomes the new best with **zero volume ahead**, jumping the queue as a
   maker.
4. **adaptive_signal** — combines the predicted move with an inventory
   schedule. The forecast is measured in standard deviations of the
   training-half forecast, so the thresholds mean the same thing on the
   synthetic book (one sd is about one tick) and on BTCUSDT (one sd is 70–90
   one-cent ticks): strong adverse predicted move or being behind schedule
   ⇒ take; mild signal ⇒ improve; favorable signal ⇒ join; resting quotes are
   pulled if the signal turns against them.

Parent orders (0.5 BTC, 200-event deadline, 0.1 BTC children) are started at
paired random times in the test half and run for every strategy × latency,
buy and sell sides alternating. Execution quantities are clamped at exchange
arrival so decision races can never overfill a parent.

### 6. Metrics

* **fill probability** — fraction of resting children that (partially) filled;
* **time-to-fill** — decision to first maker fill;
* **1/5/20-tick markouts** — signed mid move after a fill (positive =
  favorable); **adverse selection = −markout**;
* **implementation shortfall** — signed fill VWAP vs the parent's arrival
  mid, in bps;
* **inventory** — mean/max deviation from the parent's schedule;
* **net PnL after fees** — −(implementation shortfall + maker/taker fees), in
  bps of arrival notional and in USD per parent;
* **paired advantage vs taking** — per-parent shortfall of `market_take` minus
  the strategy's, averaged over the shared schedule, with its t-statistic;
* **latency sensitivity** — every metric on the 0/10/50/100 ms ladder.

## Development results (live BTCUSDT, 2.4 hours)

`python scripts/06_live_study.py` then `python scripts/07_leakage_checks.py`
on the three recorded sessions (41, 60 and 40 minutes; 84.6k depth updates,
282k trades; mid went from 58.9k to 59.5k). Each session's models are fit on
its first half and every backtest runs on its second half; results are pooled
over parents. Output is in `results/live/`, figures in `reports/figures/live/`.
On BTCUSDT one tick is $0.01, so markouts in ticks are large numbers;
IS in bps is the comparable unit.

### Shortfall advantage over market orders

Paired per parent, bps (t-stat), and how many of the 3 sessions were positive:

| strategy | 0 ms | 10 ms | 50 ms | 100 ms |
|---|---|---|---|---|
| join_best | −0.13 (−1.8), 0/3 | −0.13 (−1.6), 0/3 | −0.09 (−1.1), 1/3 | −0.18 (−2.2), 0/3 |
| improve_one_tick | +0.09 (2.6), 3/3 | +0.10 (3.7), 3/3 | +0.04 (1.5), 1/3 | −0.03 (−1.0), 1/3 |
| adaptive_signal | **+0.23 (5.5), 3/3** | **+0.24 (6.0), 3/3** | **+0.23 (5.6), 3/3** | **+0.15 (3.9), 3/3** |

Net PnL after fees is −9.86 to −10.33 bps for every strategy and latency.

### Signal strength

IS of the adaptive strategy (bps, lower is better) as the forecast is scaled
down. It improves monotonically with signal strength at every latency:

| signal strength | 0 ms | 10 ms | 50 ms | 100 ms |
|---|---|---|---|---|
| 1.00 (full model) | −0.085 | −0.042 | −0.141 | −0.081 |
| 0.65 | −0.060 | −0.021 | −0.097 | −0.064 |
| 0.35 | −0.030 | +0.003 | −0.064 | −0.013 |
| 0.00 (no signal) | +0.063 | +0.103 | +0.024 | +0.058 |
| *market_take* | *+0.145* | *+0.201* | *+0.087* | *+0.074* |

The forecast itself (h = 5 updates, test halves) gets the sign of non-flat
moves right 83% of the time with a 0.26 correlation to the realized move.

### Leakage checks

| check | result |
|---|---|
| features lagged 1 / 2 / 5 updates | sign accuracy 0.83 → 0.80 → 0.77 → 0.71 (smooth decay, no cliff) |
| shuffled training labels | 0.52 (chance) |
| forecast delayed one update | +0.20 bps at 0 ms (t = 4.8), keeps 87% of the edge |
| time-shuffled placebo forecast | +0.08 bps (t = 2.0), same as no signal (+0.08, t = 2.7) |

A leak through the book clock would show up as a cliff at lag 1 and a stale
forecast losing everything; neither happens. The placebo keeps the forecast's
size and distribution but not its timing, and it drops to the no-signal level.

### Fill selection on live data

Unlike the synthetic book, live fills of the adaptive strategy are not flat in
signal strength: fills in the weakest forecast quintile (220 of 449) lose about
470 ticks over 5 updates, while fills in the strongest quintile (97) gain about
330. Fills still pile up where the forecast is against the order, which is why
naive joining loses, but the forecast is good enough to make the favorable
fills pay (`results/live/alpha_decay_pooled.csv`).

## Synthetic results

The same pipeline on the deterministic synthetic stream (`SYNTH_SEED=7`, 90k
events), written by `python run_all.py` into `results/*.csv`. Every
strategy × latency run uses the same 200-parent schedule, so comparisons are
paired. Markouts are side-adjusted (positive = favorable) and in ticks;
implementation shortfall (IS) is fill VWAP vs the parent's arrival mid. Fees
are Binance VIP-0 (maker = taker = 10 bps). The synthetic book has a known
lag between fair value and quotes, so it is useful for checking mechanics,
not for sizing an edge.

### Zero-latency scoreboard

| strategy | resting fill prob | median TTF (ms) | mk1 | mk5 | mk20 | IS (bps) | IS adv. vs take (t) | net PnL after fees (bps) |
|---|---|---|---|---|---|---|---|---|
| market_take      | — | — | −0.72 | −0.89 | −1.76 | +0.001 | — | −10.001 |
| join_best        | 0.045 | 603 | −0.45 | −0.85 | −1.74 | −0.003 | +0.003 (1.0) | −9.997 |
| improve_one_tick | 0.023 | 0   | −0.47 | −0.41 | +0.09 | −0.008 | +0.009 (6.9) | −9.992 |
| adaptive_signal  | 0.061 | 544 | −0.45 | −0.28 | **+0.24** | **−0.009** | **+0.010 (7.0)** | **−9.991** |

Out of sample the ridge forecast correlates 0.34 / 0.40 / 0.37 with realized
moves at h = 1/5/20 and gets the sign of non-flat moves right 72% / 67% / 64%
of the time.

### Q1. When is posting better than taking?

* **Join best** beats taking at the 1-update horizon (mk1 −0.45 vs −0.72) but
  its IS advantage is not significant (t = 1.0). It does best when queue
  imbalance is high on our side (+0.012 bps in the top QI third vs −0.004 bps
  in the bottom third; ~67 parents per bucket, so read these as directional).
* The **adaptive** strategy's advantage grows with realized volatility
  (+0.002 bps in low RV vs +0.018 bps in high RV): the forecast is worth more
  when prices move, because it decides when not to post.
* **Improve-one-tick** only posts as a maker when the spread is at least 2
  ticks; otherwise the order is marketable and degrades to taking.

### Q2. How much signal offsets queueing and latency?

The sweep scales the forecast by signal strength `s = 1 − signal_mix`
(s = 0 switches it off). IS in bps, negative = better than arrival:

| signal strength | 0 ms | 10 ms | 50 ms | 100 ms |
|---|---|---|---|---|
| 1.00 (full model) | −0.0089 | −0.0077 | −0.0052 | −0.0019 |
| 0.80 | −0.0101 | −0.0088 | −0.0053 | −0.0025 |
| 0.65 | −0.0109 | −0.0091 | −0.0053 | −0.0021 |
| 0.50 | −0.0111 | −0.0094 | −0.0052 | −0.0014 |
| 0.35 | −0.0107 | −0.0089 | −0.0039 | −0.0008 |
| 0.20 | −0.0090 | −0.0072 | −0.0037 | +0.0001 |
| 0.00 (no signal) | −0.0079 | −0.0064 | −0.0026 | +0.0010 |
| *market_take* | *+0.0007* | *+0.0007* | *+0.0007* | *+0.0004* |

At 0–10 ms the posting logic alone beats taking and the signal adds a little.
At 100 ms the no-signal version is worse than taking and you need at least
about a third of the forecast to beat it; at full strength the 100 ms
advantage is +0.002 bps (t = 2.6). Latency and signal are substitutes.

### Q3. Why does apparent alpha die after fill selectivity?

`results/alpha_decay.csv`, expected favorable 5-update edge in ticks:

| signal bucket | edge if traded at mid | fill-conditioned edge | # fills |
|---|---|---|---|
| Q1 weak/against | 0.15 | 0.00 | 85 |
| Q2 | 0.43 | 0.39 | 23 |
| Q3 | 0.72 | 0.76 | 25 |
| Q4 | 1.06 | 0.43 | 23 |
| Q5 strong favor | **1.54** | **0.67** | 23 |

At the mid the edge rises cleanly to 1.5 ticks. A resting order does not get
that: almost half the fills land in the weak/against bucket, and in the
strong buckets, where price runs away from the quote, the filled orders keep
less than half of the edge. "The signal predicts the mid" and "the signal
predicts the mid given that my resting order filled" are different
statements.

### Latency sensitivity (20-update markout)

| strategy | 0 ms | 10 ms | 50 ms | 100 ms |
|---|---|---|---|---|
| market_take | −1.76 | −1.73 | −1.98 | −1.97 |
| join_best | −1.74 | −1.68 | −2.47 | **−4.17** |
| improve_one_tick | +0.09 | −0.15 | −0.74 | −2.42 |
| adaptive_signal | +0.24 | +0.03 | −0.38 | −1.16 |

Taker costs barely move with latency; passive costs degrade because a slow
maker sits at a stale price and gets picked off before it can re-quote.

## Repository layout

```
config.py                 instrument, fees, endpoints, horizons, backtest cfg
data/binance_client.py    live snapshot + WS recorder (public data)
data/synthetic.py         deterministic LOB event generator, same schema
data/loader.py            JSONL -> typed, time-ordered events
core/orderbook.py         L2 book + Binance reconstruction validator
core/full_book.py         L2 book that keeps every level
features/features.py      OFI, QI, microprice, trade flow, vol, labels
model/predictor.py        logistic + ridge models, chronological split
execution/queue_model.py  FIFO blocks, partial fills, pro-rata cancels
execution/strategies.py   the four strategies
execution/backtester.py   event-driven engine with latency semantics (frozen)
execution/backtester_v2.py  the same engine with the snapshot and every level
execution/passive_fills.py  backtester_v2 plus fills when the market moves through us
analysis/metrics.py       markouts, shortfall, adverse selection, PnL
analysis/experiments.py   sweeps, condition/alpha analyses, figures
scripts/                  numbered one-step pipeline scripts
scripts/06_live_study.py  run the study on every recorded segment and pool it
scripts/07_leakage_checks.py  lag / shuffle / delay / placebo checks
scripts/08_holdout_test.py    pre-registered holdout test (frozen by holdout/)
scripts/12_second_symbol.py   the same test on ETHUSDT (holdout/ETH_PLAN.md)
scripts/13_eth_robustness.py  steps 9 to 11 on the ETHUSDT test segments
scripts/14_latency_decay.py   edge vs latency (0 to 500 ms) on both test sets
scripts/15_latency_bump.py    why the gap peaks at 25 ms (simulator artifact)
scripts/16_multiday_test.py   pre-registered one-week test (holdout/MULTIDAY_PLAN.md)
scripts/17_multiday_outliers.py  post-hoc: the parents behind the one failed test
scripts/18_multiday_full_book.py  post-hoc: the same week with the whole book
scripts/19_passive_fills.py   post-hoc: all three tests with the missing passive fills
results/                  metrics CSVs + per-fill/per-parent ledgers
results/live/             pooled live-data results and leakage checks
reports/figures/          six diagnostic figures (live/ for the pooled run)
tests/                    unit + integration tests
```

## Assumptions and caveats

* **Frozen-book backtest**: our orders do not alter the recorded market;
  queue inference uses aggregate levels plus the stated pro-rata cancellation
  rule. A production matcher needs order-level (L3) data.
* Latency is modeled as a fixed symmetric one-way delay; real latency is
  jittery and venue/co-location dependent. With a 100 ms depth stream the
  book between updates can only lose liquidity, so round trips under
  ~100 ms make market orders look slightly too expensive (see "Why the gap
  peaks at 25 ms").
* Except in "The missing passive fills", resting orders fill only on trades at
  exactly their own price, which flatters the adaptive strategy. What our own
  orders take is never removed from the recorded book, which flatters it too.
* Fees use Binance spot VIP-0 rates (maker = taker = 10 bps); override with
  the `MAKER_FEE_BPS` / `TAKER_FEE_BPS` environment variables. Slippage from
  walking multiple levels is modeled from the reconstructed depth.
* The live results cover about 7.5 hours of BTCUSDT from one evening and
  night (2.4 h dev, 5 h holdout) and 4 hours of ETHUSDT from one morning.
  That is enough for the paired t-stats to mean something, but it is two
  short windows. The one-week test adds about 141 hours per symbol
  (8 to 14 Dec 2026), still one venue and one month.
  The synthetic results come from one seed and one 200-parent schedule.
* Each session's model is fit on its first half and backtested on its second
  half, so there is no refitting and no data shared across the split. The
  threshold units were changed after seeing the dev data, which is why the
  holdout test exists.
* Signals are deliberately simple linear models; the goal is execution
  mechanics and their interaction with selectivity, not alpha maximization.
