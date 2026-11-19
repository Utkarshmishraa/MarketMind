"""T-4232 (live 19 Nov 2026: the BANKEX 1-minute series was read as stopped at 11:14, the Data collection card said
"ticks recorded for 3 sessions, newest Thu 19 Nov", and nothing raised an alert): every recorded index spot is judged in its
own continuous session. An index with no tick for the silence limit, or whose 1-minute series trails its ticks, is one
incident (a WARN line, an "index_feed" verdict in /health, an alert), and its minutes are refilled from Kite's candles.
Fixed clock, simulated ticks and candles; no Kite, no network, no sleep."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

from collector import bars, config as C, index_feed, service, warmup
from collector.collector import Collector, Universe
from collector.spool import SpoolWriter
from collector.types import Bar
import shared.session

try:
    from .test_collector import drain_now
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_collector import drain_now
    from test_watch_ticks import WatchTicker

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 17)
CAL = {"year": 2026, "sources": ["x"], "holidays": [], "special_sessions_pending_times": []}
BANKEX = 274441


def at(h, m, s=0):
    return datetime(2026, 11, 17, h, m, s, tzinfo=IST)


# -- the verdict (pure) ---------------------------------------------------------------------------------------------
def test_an_index_with_no_tick_for_the_limit_in_its_session_is_silent_since_its_last_tick():
    row = index_feed.judge("BANKEX", at(11, 14, 3), at(11, 13), at(11, 17, 30))
    assert row["state"] == "silent" and row["since"] == "11:14"
    assert row["text"] == "BANKEX has had no ticks since 11:14."          # old: no verdict at all, the day-level card said fine
    assert row["last_tick"] == "11:14:03" and row["silent_s"] == 207.0


def test_a_short_pause_is_not_an_incident_and_the_limit_is_the_session_owners():
    reconnect = index_feed.judge("BANKEX", at(11, 14, 3), at(11, 13), at(11, 14, 24))   # the 20.6 s of 19 Nov's reconnect
    assert reconnect["state"] == "ok" and shared.session.INDEX_SILENT_AFTER_S == 120.0
    assert index_feed.judge("BANKEX", at(11, 14, 3), at(11, 13), at(11, 16, 3))["state"] == "silent"   # exactly the limit


def test_no_tick_at_all_today_is_silent_since_the_index_open():
    row = index_feed.judge("SNSX50", None, None, at(9, 20))
    assert row["state"] == "silent" and row["since"] == "09:15" and row["text"] == "SENSEX 50 has had no ticks since 09:15."


def test_an_index_is_never_judged_outside_its_continuous_session():
    after = index_feed.judge("BANKEX", at(15, 14, 59), at(15, 14), at(15, 30))            # frozen 15:15-15:35 (CAS era)
    assert after["state"] == "not_judged" and "last tick 15:14:59" in after["text"]
    assert index_feed.judge("BANKEX", None, None, at(9, 5))["state"] == "not_judged"      # before the open
    saturday = datetime(2026, 11, 21, 11, 0, tzinfo=IST)
    assert index_feed.judge("BANKEX", None, None, saturday)["state"] == "not_judged"      # no session


def test_ticks_arriving_while_the_series_stands_still_is_a_series_behind_its_ticks():
    row = index_feed.judge("BANKEX", at(11, 30, 1), at(11, 14), at(11, 30, 5))
    assert row["state"] == "series_behind" and row["since"] == "11:15"
    assert row["text"] == "BANKEX: ticks arrive but its 1-minute series ends at 11:15."
    assert index_feed.judge("BANKEX", at(11, 30, 1), at(11, 28), at(11, 30, 5))["state"] == "ok"   # a forming minute


# -- the engine: continuity, the incident and the refill ----------------------------------------------------------------
def _engine(tmp_path, clock):
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL, auto_backfill=True)
    eng._mods = {"bars": bars, "warmup": warmup}
    eng.warmup["state"] = "done"
    eng.universe = Universe({"AAA": 11}, {}, {"AAA": "STOCK"}, {}, stream_indices={"BANKEX": BANKEX})
    eng.collector = Collector(eng.cfg, WatchTicker(), SpoolWriter(tmp_path / "spool", fsync_every_s=0), eng.universe,
                              clock=lambda: clock[0].timestamp(), in_session=lambda e: True)
    eng.collector._state = "connected"
    eng._new_stream_stocks()
    return eng


def _tick(eng, clock, when, price):
    clock[0] = when
    eng.collector._on_tick([{"instrument_token": BANKEX, "last_price": price, "exchange_timestamp": when,
                             "ohlc": {"close": 70000.0}}])
    drain_now(eng.collector, eng.on_tick)


def _kite(rows):
    async def fetch(token, symbol, start, end):
        assert token == BANKEX and symbol == "BANKEX"
        return [Bar(symbol, "1m", m, p, p + 1, p - 1, p + 0.5, 0, "HIST", 0) for m, p in rows if start <= m <= end]
    return fetch


def test_a_stream_index_that_falls_silent_is_one_incident_and_is_refilled_when_it_ticks_again(tmp_path, caplog):
    clock = [at(9, 15, 1)]
    eng = _engine(tmp_path, clock)
    rt = eng.stream_stocks[BANKEX]
    minute = at(9, 15)
    while minute <= at(11, 14):                                       # a tick every minute until 11:14: bars to 11:13
        _tick(eng, clock, minute + timedelta(seconds=5), 70000.0 + (minute.hour - 9) * 60 + minute.minute)
        minute += timedelta(minutes=1)
    assert rt.stack.series("1m")[-1].ts_open == at(11, 13)
    # 11:14:05 was the last tick. Two and a half minutes later the index is silent: ONE incident, said in plain words
    clock[0] = at(11, 17, 0)
    eng._watch_index_feed(clock[0])
    eng._watch_index_feed(at(11, 17, 10))                             # the next pass: still the same incident
    import json
    json.dumps(eng.index_feed_view(clock[0]))                          # /health carries it: plain JSON
    row = eng.index_feed_view(clock[0])["indices"][0]
    assert row["symbol"] == "BANKEX" and row["state"] == "silent" and row["text"] == "BANKEX has had no ticks since 11:14."
    warned = [r for r in caplog.records if getattr(r, "log_event", None) == "index_feed_incident"]
    assert len(warned) == 1 and eng.index_feed_counts["incidents"] == 1
    assert eng.index_feed_view(clock[0])["open"]["BANKEX"]["state"] == "silent"
    # it ticks again at 11:20: the minutes 11:15-11:19 are Kite's, read through market-data and put into the series
    eng.fetch = _kite([(at(11, 15) + timedelta(minutes=i), 71000.0 + i) for i in range(5)])
    _tick(eng, clock, at(11, 20, 5), 70100.0)
    _tick(eng, clock, at(11, 21, 5), 70110.0)
    clock[0] = at(11, 22, 30)
    _tick(eng, clock, at(11, 22, 20), 70120.0)

    async def go():
        eng._watch_index_feed(clock[0])
        await asyncio.gather(*eng.refill_tasks)
    asyncio.run(go())
    series = {b.ts_open: b for b in rt.stack.series("1m")}
    for i in range(5):                                                # old code: no refill, the series jumped 11:14 -> 11:20
        assert series[at(11, 15) + timedelta(minutes=i)].source == "HIST_BACKFILL"
    assert eng.index_feed_counts["refilled"] == 1 and eng.index_feed_counts["failed"] == 0
    assert eng.index_feed_view(clock[0])["open"] == {} and eng.index_feed_view(clock[0])["incidents"] == 0
    # readers may trust the stream for those minutes again: only the hole before the stream began (09:16) is left
    assert [h for h in rt.bar_holes if h[1] > at(9, 16)] == []


def test_a_series_that_stands_still_while_ticks_arrive_is_refilled_without_waiting(tmp_path):
    clock = [at(9, 15, 1)]
    eng = _engine(tmp_path, clock)
    rt = eng.stream_stocks[BANKEX]
    minute = at(9, 15)
    while minute <= at(11, 14):
        _tick(eng, clock, minute + timedelta(seconds=5), 70000.0)
        minute += timedelta(minutes=1)
    _tick(eng, clock, at(11, 15, 18), 70005.0)
    rt.stack._bars = {k: v for k, v in rt.stack._bars.items() if k <= at(11, 8)}   # the series lost 11:09-11:14 (any cause)
    eng.fetch = _kite([(at(11, 9) + timedelta(minutes=i), 71000.0 + i) for i in range(6)])

    async def go():
        eng._watch_index_feed(clock[0])
        await asyncio.gather(*eng.refill_tasks)
    asyncio.run(go())
    assert eng.index_feed_view(clock[0])["indices"][0]["state"] in ("ok", "series_behind")
    assert eng.index_feed_counts["incidents"] == 1 and eng.index_feed_counts["refilled"] == 1
    assert {b.ts_open for b in rt.stack.series("1m") if b.source == "HIST_BACKFILL"} >= {at(11, 9) + timedelta(minutes=i) for i in range(5)}


def test_a_refill_that_fails_keeps_the_minutes_marked_missing_and_says_so(tmp_path, caplog):
    clock = [at(9, 15, 1)]
    eng = _engine(tmp_path, clock)
    rt = eng.stream_stocks[BANKEX]
    for i in range(10):
        _tick(eng, clock, at(9, 15) + timedelta(minutes=i, seconds=5), 70000.0)

    async def broken(*_a):
        raise TimeoutError("market-data did not answer")
    eng.fetch = broken
    _tick(eng, clock, at(9, 40, 5), 70010.0)
    clock[0] = at(9, 42, 0)

    async def go():
        eng._spawn_index_refill("BANKEX", at(9, 25), at(9, 38))
        await asyncio.gather(*eng.refill_tasks)
    asyncio.run(go())
    assert eng.index_feed_counts["failed"] == 1 and rt.bar_holes
    assert any(getattr(r, "log_event", None) == "index_feed_refill_failed" for r in caplog.records)
