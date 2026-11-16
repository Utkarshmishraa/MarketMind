"""T-2892 (live 16 Nov 2026): a leased option contract's back-fill and series survive a reader that renews on its own
5-minute cadence, and a failed back-fill is retried (bounded) without touching tick capture.

Live 10:00-11:20 IST: 94 of 117 bar leases ended EXPIRED and were re-leased 0.1-3 s later at :00/:05 (lease_read renews
with ttl 300 s once per 5-minute pass), so every re-lease began a new series with no bars: that read went to Kite history
and the lease cost one more back-fill call. Fixed clock, fake history fetch: no Kite, no network, no order API."""
import asyncio
from datetime import timedelta

from collector import leases, warmup
from collector.types import Tick

try:
    from .test_t1552_contract_bars import CE, SYM, UTC, at, bars_body, feed, hist_fetch, history_1m, make, ticks_for
except ImportError:                                                     # pragma: no cover
    from test_t1552_contract_bars import CE, SYM, UTC, at, bars_body, feed, hist_fetch, history_1m, make, ticks_for


def tick(ts, px=100.0, vol=50_000):
    return Tick(CE, SYM, ts.astimezone(UTC), ts.astimezone(UTC), px, vol, 1, 99.0)


def test_a_new_lease_back_fills_once_and_the_bars_land_where_readers_read(tmp_path):
    rows = history_1m(75)
    fetch = hist_fetch(rows)
    eng, clock = make(tmp_path, at(9, 20, 30), fetch=fetch)
    assert eng.lease_contracts({CE: SYM}, ttl_s=300, tier="P")["started"] == [CE]
    feed(eng, [tick(at(9, 20, 31))])
    clock[0] = at(9, 21, 8)
    assert asyncio.run(eng.backfill_contracts()) == 1
    assert fetch.calls == [(CE, at(9, 15), at(9, 20))]
    status, body = bars_body(eng, leased="true")                       # what ideas/bar_source reads
    assert status == 200 and body["covers_from"] == at(9, 15).astimezone(UTC).isoformat()
    assert [b["ts_open"] for b in body["bars"]][:2] == [at(9, 15).astimezone(UTC).isoformat(),
                                                         at(9, 16).astimezone(UTC).isoformat()]


def test_a_renewal_on_its_5_minute_cadence_keeps_the_series_and_costs_one_back_fill_an_hour(tmp_path):
    """The budget: one contract read every 5 minutes for an hour is ONE back-fill call (the old code: one per pass)."""
    rows = history_1m(75)                                               # 09:15 .. 10:29
    fetch = hist_fetch(rows)
    eng, clock = make(tmp_path, at(9, 20, 30), fetch=fetch)
    ended = []
    end_hook = eng.collector.on_bar_lease_end
    eng.collector.on_bar_lease_end = lambda t, s, r: (ended.append(r), end_hook(t, s, r))
    eng.lease_contracts({CE: SYM}, ttl_s=300, tier="P")
    feed(eng, [tick(at(9, 20, 31))])
    clock[0] = at(9, 21, 8)
    asyncio.run(eng.backfill_contracts())
    rt = eng.contracts[CE]
    passes = [at(9, 20, 30) + timedelta(minutes=5 * k, seconds=1) for k in range(1, 13)]   # each pass a second late
    for when in passes:
        clock[0] = when
        eng.collector._apply_watch()                                    # the collector's own expiry check
        assert asyncio.run(eng.backfill_contracts()) == 0
        assert eng.lease_contracts({CE: SYM}, ttl_s=300, tier="P")["renewed"] == [CE]
    assert ended == [] and eng.contracts[CE] is rt                      # one series all hour
    assert len(fetch.calls) == 1 and eng.lease_summary()["backfills"] == 1
    feed(eng, ticks_for(rows[6:]))
    clock[0] = at(10, 30, 20)
    feed(eng, [tick(at(10, 30, 5), 101.0, 10**7)])
    status, body = bars_body(eng, leased="true")
    assert status == 200 and body["covers_from"] == at(9, 15).astimezone(UTC).isoformat()
    assert len(body["bars"]) == 75                                      # the whole morning from the stream


def test_a_lease_nobody_renews_still_ends(tmp_path):
    eng, clock = make(tmp_path, at(10, 0, 0), backfill=False)
    eng.lease_contracts({CE: SYM}, ttl_s=300, tier="P")
    clock[0] = at(10, 0, 0) + timedelta(seconds=300 + 61)
    eng.collector._apply_watch()
    assert CE not in eng.contracts and not eng.collector.bar_leased(CE)


def test_a_failed_back_fill_is_retried_later_and_capture_goes_on(tmp_path):
    rows = history_1m(75)
    good = hist_fetch(rows)
    state = {"down": True, "calls": 0}

    async def flaky(token, symbol, start, end):
        state["calls"] += 1
        if state["down"]:
            raise warmup.HistoricalFetchError("down", 503)
        return await good(token, symbol, start, end)

    eng, clock = make(tmp_path, at(10, 0, 30), fetch=flaky)
    eng.lease_contracts({CE: SYM})
    feed(eng, [tick(at(10, 0, 31))])
    clock[0] = at(10, 1, 10)
    assert asyncio.run(eng.backfill_contracts()) == 1 and eng.contracts[CE].backfill == "failed"
    feed(eng, ticks_for(rows[46:49]))                                   # 10:01-10:03 ticks keep building bars
    assert [b.ts_open for b in eng.contracts[CE].stack.series("1m")] == [at(10, 1), at(10, 2)]
    clock[0] = at(10, 1, 40)
    assert asyncio.run(eng.backfill_contracts()) == 0                   # not before the retry time
    state["down"] = False
    clock[0] = at(10, 1, 10) + timedelta(seconds=leases.BACKFILL_RETRY_S)
    assert asyncio.run(eng.backfill_contracts()) == 1
    rt = eng.contracts[CE]
    assert rt.backfill == "done" and rt.bar_holes == [] and state["calls"] == 2
    status, body = bars_body(eng, leased="true")
    assert status == 200 and body["covers_from"] == at(9, 15).astimezone(UTC).isoformat()


def test_a_broken_source_costs_at_most_the_attempt_budget_per_lease(tmp_path):
    calls = []

    async def broken(token, symbol, start, end):
        calls.append(start)
        raise warmup.HistoricalFetchError("down", 503)

    eng, clock = make(tmp_path, at(10, 0, 30), fetch=broken)
    eng.lease_contracts({CE: SYM}, ttl_s=900)
    feed(eng, [tick(at(10, 0, 31))])
    for k in range(20):
        clock[0] = at(10, 1, 10) + timedelta(seconds=30 * k)
        asyncio.run(eng.backfill_contracts())
    assert len(calls) == leases.BACKFILL_ATTEMPTS
    assert eng.contracts[CE].backfill == "failed" and eng.contracts[CE].bar_holes   # fail closed: the hole stays


def test_an_invalid_kite_session_uses_no_attempt_and_waits_for_the_retry_time(tmp_path):
    calls = []

    async def invalid(token, symbol, start, end):
        calls.append(start)
        exc = warmup.HistoricalFetchError("session", 403)
        exc.session_invalid = True
        raise exc

    eng, clock = make(tmp_path, at(10, 0, 30), fetch=invalid)
    eng.lease_contracts({CE: SYM})
    feed(eng, [tick(at(10, 0, 31))])
    clock[0] = at(10, 1, 10)
    asyncio.run(eng.backfill_contracts())
    clock[0] = at(10, 1, 11)
    assert asyncio.run(eng.backfill_contracts()) == 0                   # no call every second while the login is gone
    rt = eng.contracts[CE]
    assert len(calls) == 1 and rt.backfill_attempts == 0 and rt.backfill == "failed"
