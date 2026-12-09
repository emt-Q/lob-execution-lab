# Multi-day test plan (BTCUSDT and ETHUSDT)

Written and committed on 7 Dec 2026, before any of this data was recorded.
The commit time of this file is the proof of that.

## Why

Every live result so far comes from two short windows: about 7.5 hours of
BTCUSDT on one evening and night (30 Nov to 1 Dec) and 4 hours of ETHUSDT on
one morning (3 Dec). The t-stats are large, but that is still one or two
market regimes. This test asks whether the edge holds across a week, on
weekdays and a weekend, in the Asian session and around the US equity open.

## Data

The `record-live-data` workflow records both symbols twice a day on a
schedule: starting about 01:00 UTC (Asian session) and about 13:00 UTC
(covering the 14:30 UTC US equity open), 330 minutes each, in hourly
segments.

The test uses every segment that

* starts (the UTC time in its file name) on or after **2026-12-08 00:00 UTC**
  and before **2026-12-15 00:00 UTC**,
* has its first depth update after 2026-12-08 00:00 UTC, is at least
  30 minutes long and has no sequence gaps (the holdout script's own rules).

No segment is picked by hand. If a scheduled run fails or GitHub skips it,
the test runs on what was recorded and the README says which runs are
missing. Runs started by hand in the same week count only if the README
lists them; none are planned.

## What stays fixed

`scripts/16_multiday_test.py` first runs the holdout plan check
(`holdout/plan.json`: every parameter and the sha256 of every source file),
then reuses the holdout script's per-segment procedure and tests. Order
sizes are the ones already used: 0.5 / 0.1 BTC and 18 / 3.6 ETH (parent /
child). They are not adjusted to the week's prices.

## Tests

The same three tests as `holdout/PLAN.md`, run separately for each symbol,
per parent order, paired on the same schedule and pooled over all
qualifying segments. A test passes if the mean is above zero and the t-stat
is at least 2.0.

| test | latency | quantity | BTCUSDT holdout | ETHUSDT test |
|---|---|---|---|---|
| M1 adaptive beats market orders | 0 ms | IS(take) − IS(adaptive) | +0.16, t = 11.2 | +0.39, t = 5.9 |
| M2 adaptive beats market orders | 100 ms | IS(take) − IS(adaptive) | +0.09, t = 4.2 | +0.22, t = 3.5 |
| M3 the forecast adds value | 0 ms | IS(no forecast) − IS(adaptive) | +0.08, t = 7.4 | +0.22, t = 5.3 |

M1 is the main test for each symbol. With six tests, the README will also
say which of them clear t = 2.64 (a 5% Bonferroni level, one-sided).

Secondary check, also fixed now: for each symbol, the M1 gap averaged per
UTC day is above zero on at least 5 of the 7 days.

Reported but not tested: the M1 to M3 gaps for the Asian and the US-open
windows separately, and per day.

## Rules for reporting

* Run once on all qualifying segments after 2026-12-15 00:00 UTC and put the
  result in the README whether it passes or not.
* No parameter or code changes before that run. If a bug turns up first, the
  fix and a re-freeze go in their own commit and the README says so.
* A failure is a finding: it would mean the edge depends on the regime of
  the first recordings.

## Amendment, 8 Dec 2026 07:10 UTC (before any data for this test was recorded)

GitHub did not start the first scheduled run (01:00 UTC on 8 Dec): there is
no run of any kind for it. GitHub warns that scheduled runs at the top of the
hour can be delayed or dropped under load, so both schedules move to 17
minutes past the hour (about 01:17 and 13:17 UTC). Nothing else changes. The
missed Asian window is not replaced by a hand-started run, so 8 Dec has at
most one window; the per-day check still counts 8 Dec as a day if any of its
segments qualify.

## Correction, 8 Dec 2026 16:15 UTC (no data for this test downloaded or looked at)

The amendment above was wrong about one thing: the 01:00 UTC run was not
dropped but delayed. GitHub started it at 11:23 UTC on 8 Dec (run
48049358167, both symbols), and it records until about 16:54 UTC, so it
covers the US equity open. It was started by the schedule, so it counts
under the data rules above like any other scheduled run. The fix moving the
schedule to :17 was merged at 16:09 UTC, after 13:17, so there is no second
run on 8 Dec.

The window label in `scripts/16_multiday_test.py` goes by each segment's
start hour (before 12:00 UTC is "asia", otherwise "us_open"), so this run's
first hourly segment is labelled "asia" although it is the European morning.
The window table is descriptive only and is not used by any test.

## Amendment, 9 Dec 2026 07:15 UTC (no data for this test downloaded or looked at)

GitHub's scheduler is not reliable enough for this test. The 8 Dec 01:00
run started 10 hours late, and the 9 Dec 01:17 run had not started six hours
after its time. From now on the recording is continuous instead of two
windows a day:

* The `record-live-data` workflow runs in relay mode for each symbol: when a
  run ends (after about 340 minutes, so each run's last hourly segment is
  about 40 minutes and passes the 30-minute rule) it starts the next run
  itself. The schedule is removed. The relay stops at 2026-12-15 00:00 UTC.
* Data rule, unchanged in substance: every segment that starts in the week
  and meets the holdout rules counts, whichever run (scheduled, relay, or
  the relay's first run per symbol, started by hand once to begin the chain)
  recorded it. No other hand-started runs are planned; any would be listed
  in the README.
* New overlap rule in `scripts/16_multiday_test.py`: if two recordings cover
  the same time (for example a delayed scheduled run firing on top of the
  relay), a segment that starts before the previous kept segment ends is
  dropped, so no market time is counted twice.
* The tests, the pass rule and the per-day check do not change. The window
  table stays descriptive, now with each day split at 12:00 UTC ("asia"
  before, "us_open" after).
