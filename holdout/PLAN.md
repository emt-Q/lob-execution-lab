# Holdout test plan

Written and committed on 30 Nov 2026, before any of the holdout data was
downloaded or looked at. The commit time of this file is the proof of that.

## Why

The live results in the README use 3 segments recorded 30 Nov 2026,
21:44–00:07 UTC. After seeing that data I changed the adaptive strategy's
thresholds from ticks to forecast standard deviations. The change was for a
units reason (a BTCUSDT tick is one cent, so raw forecasts were 70–90 ticks),
but it still means those numbers are not a clean out-of-sample result.

## Data

Holdout = every recorded BTCUSDT segment whose first depth update is after
**2026-12-01 00:08 UTC**, at least 30 minutes long and with no sequence gaps.
The first batch is the GitHub Actions recording started 2026-12-01 00:08 UTC
(330 minutes, hourly segments). Segments are not picked by hand: the script
uses every one that meets these rules.

## What is frozen

`holdout/plan.json` stores all parameters (fees, horizons, parent order size
and deadline, the adaptive thresholds, the random seed, latencies) and the
sha256 of every source file the backtest goes through.
`scripts/08_holdout_test.py` refuses to run if any of them differ. Same
procedure as the dev study: each segment's model is fit on its first half and
the 200 parent orders run on its second half.

## Tests

Differences are per parent order, paired on the same schedule, pooled over
all holdout segments. A test passes if the mean is above zero and the t-stat
is at least 2.0.

| test | latency | quantity | dev result |
|---|---|---|---|
| H1 adaptive beats market orders | 0 ms | IS(take) − IS(adaptive) | +0.23 bps, t = 5.5 |
| H2 adaptive beats market orders | 100 ms | IS(take) − IS(adaptive) | +0.15 bps, t = 3.9 |
| H3 the forecast adds value | 0 ms | IS(no forecast) − IS(adaptive) | +0.15 bps, t = 5.5 |

H1 is the main test. H3 checks that the gain comes from the forecast and not
just from the posting logic.

## Rules for reporting

* Run once on all holdout segments and put the result in the README whether
  it passes or not.
* No parameter or code changes before that run. If a bug turns up first, the
  fix and a re-freeze go in their own commit and the README says so.
* The t-stats treat parents as independent, same as the dev numbers, so the
  two are comparable. A block bootstrap that allows for overlapping parents
  will be reported next to them later, but it does not change the pass rule.
