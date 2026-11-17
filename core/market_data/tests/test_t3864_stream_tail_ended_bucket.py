"""T-3864 review (17 Nov 2026): the stream tail never returns a bucket that has ended but that the stream has not closed.
At 10:05:01 a stock whose 10:04 minute is still open at the collector (its first 10:05 tick not processed yet) reports
complete_through 10:04; within ENGINE_MAX_LAG that counted as proven and the 10:00 five-minute bar came back built from
10:00-10:03 only, as if closed. Kite answers instead. SIMULATED collector, fixed clock, no network."""
import asyncio

from market_data.tests.test_t2273_history_stream_tail import DAY, MINUTES, TOKEN, Collector, _tail, ist


def _read(through):
    now = ist(DAY, 10, 5, 1)
    tail = _tail(Collector(through=through))
    return asyncio.run(tail.bars(TOKEN, "5minute", ist(DAY, 10, 0).replace(tzinfo=None),
                                 now.replace(tzinfo=None), now)), tail


def test_an_ended_bucket_missing_its_last_minute_goes_to_kite():
    bars, tail = _read(ist(DAY, 10, 4))
    assert bars is None and tail.counters["not_proven"] == 1             # old code: [10:00 bar of 4 minutes]


def test_a_bucket_the_stream_has_closed_is_served_whole():
    bars, _tail_ = _read(ist(DAY, 10, 5))
    (bar,) = bars
    assert bar[0].startswith(f"{DAY.isoformat()}T10:00:00")
    assert bar[4] == MINUTES[ist(DAY, 10, 4)][3]                          # its close is the 10:04 minute's
