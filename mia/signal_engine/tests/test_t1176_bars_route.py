"""T-1176: GET /bars/{token} serves the engine's CLOSED 1m bars in the exact contract of orchestrator/bar_source.py.

The Orchestrator's one intraday bar path reads these bars before asking insight_data; anything partial, gapped or stale
must be visible in ``covers_from`` / ``complete_through`` so bar_source falls through. No Kite, no network."""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytest.importorskip("fastapi")

from orchestrator import bar_source
from signal_engine import bars, bars_read, config as C, service
from signal_engine.collector import GapEvent
from signal_engine.types import Bar, Tick

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
CAL = {"year": 2026, "sources": ["x"], "holidays": ["2026-10-02"], "special_sessions_pending_times": []}


def at(h, m, s=0, day=6):
    return datetime(2026, 10, day, h, m, s, tzinfo=IST)


def minutes(day, start, count):
    out = []
    for i in range(count):
        ts = start + timedelta(minutes=i)
        px = 100 + (i % 10) * 0.1
        out.append(Bar("AAA", "1m", ts, px, px + 0.2, px - 0.2, px, 1000 + i, "HIST"))
    return out


class Collector:
    def __init__(self, connected=True, age=0.5):
        self.gap_open_symbols = set()
        self.connected, self.age = connected, age

    def watch_state(self):
        return {"connected": self.connected, "last_tick_age_s": self.age}

    own_live = True

    def symbol_live(self, symbol):
        return self.own_live

    def clear_gap(self, symbols):
        self.gap_open_symbols -= set(symbols)


def make(tmp_path, now, prior_day=5, today_count=75):
    """Engine with one warm STOCK runtime (token 11): 300 minutes of one prior session plus today's 09:15 + today_count
    (375 rows: under BARS_READ_MAX)."""
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    clock = [now]
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL, auto_backfill=False)
    eng._mods = {"bars": bars}
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    history = minutes(prior_day, at(9, 15, day=prior_day), 300) if prior_day else []
    today = minutes(6, at(9, 15), today_count)
    rt.stack = bars.TimeframeStack("AAA")
    rt.stack.seed([*history, *today])
    rt.builder = bars.BarBuilder("AAA", eng.cfg.sessions.close_grace_seconds)
    rt.today, rt.warm = today, True
    eng.runtimes["AAA"] = rt
    eng.warmup["state"] = "done"
    eng.collector = Collector()
    return eng, rt, clock


def tick(rt, ts, ltp=101.0):
    t = ts.astimezone(UTC)
    rt.builder.on_tick(Tick(token=11, symbol="AAA", ts_exchange=t, ts_recv=t, ltp=ltp, volume_cum=None, ltq=None,
                            prev_close=None))


async def get(eng, path, **params):
    app = service.create_app(eng)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(path, params=params)


def body(eng, token=11, **params):
    reply = asyncio.run(get(eng, f"/bars/{token}", **params))
    return reply.status_code, reply.json()


def test_only_completed_bars_and_bar_source_parses_the_body(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    tick(rt, at(10, 30, 10))                                # the 10:30 minute is forming
    status, payload = body(eng)
    assert status == 200 and payload["tf"] == "1m" and payload["token"] == 11
    assert payload["complete_through"] == at(10, 30).astimezone(UTC).isoformat()
    candles, covers, through = bar_source.parse_engine_bars(payload)
    assert len(candles) == len(payload["bars"]) == 300 + 75   # nothing dropped by bar_source's own watermark
    assert payload["truncated"] is False
    assert candles[-1].open_time == at(10, 29).astimezone(UTC) and all(c.close_time <= through for c in candles)
    assert covers == at(9, 15, day=5).astimezone(UTC)
    assert all(b["ts_open"] != at(10, 30).astimezone(UTC).isoformat() for b in payload["bars"])


def test_since_filter(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    tick(rt, at(10, 30, 10))
    status, payload = body(eng, since=at(10, 0).astimezone(UTC).isoformat())
    assert status == 200 and len(payload["bars"]) == 30
    assert payload["bars"][0]["ts_open"] == at(10, 0).astimezone(UTC).isoformat()
    assert body(eng, since="2026-10-06T10:00:00")[0] == 422     # naive: ambiguous, refused
    assert body(eng, since="yesterday")[0] == 422


def test_unknown_token_is_404_and_bar_source_backs_off_that_token_only(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    status, payload = body(eng, token=999)
    assert status == 404 and payload["error"] == "UNKNOWN_TOKEN"

    async def run():
        app = service.create_app(eng)
        reader = bar_source.EngineBars(base="http://t", clock=lambda: 0.0)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            unknown = await reader.minute_bars(c, 999, at(10, 0))
            known = await reader.minute_bars(c, 11, at(10, 0))
        return reader, unknown, known

    reader, unknown, known = asyncio.run(run())
    assert unknown is None and 999 in reader._unknown and reader.counters["engine_unavailable"] == 0
    assert known is not None and len(known[0]) == 30


def test_open_gap_reports_no_coverage(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    eng.collector.gap_open_symbols = {"AAA"}
    _, payload = body(eng)
    assert payload["covers_from"] is None and payload["gap_open"] is True
    eng.collector.gap_open_symbols = set()
    rt.gap_pending = True                                   # a REST refill is still running for it
    assert body(eng)[1]["covers_from"] is None


def test_unrefilled_single_minute_gap_moves_coverage_past_it_until_healed(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    eng.collector.gap_open_symbols = {"AAA"}
    event = GapEvent(at(10, 10, 5).astimezone(UTC), at(10, 10, 40).astimezone(UTC), 35.0, (at(10, 10),), ("AAA",))
    eng._on_gap(event)                                      # one-minute outage: no REST refill, gap cleared at once
    rt.gap_pending = False                                  # its 5m close has passed (_finish_single_bar_gap)
    _, payload = body(eng)
    assert payload["covers_from"] == at(10, 11).astimezone(UTC).isoformat()
    bars_read.heal_holes(rt, at(10, 10), at(10, 11))        # what a successful, agreeing refill does
    assert body(eng)[1]["covers_from"] == at(9, 15, day=5).astimezone(UTC).isoformat()


def test_socket_outage_marks_symbols_that_had_not_ticked_and_overflow_only_its_own(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    other = service.SymbolRuntime("BBB", 12, "STOCK", False)
    eng.runtimes["BBB"] = other
    eng._on_gap(GapEvent(at(10, 2).astimezone(UTC), at(10, 5).astimezone(UTC), 180.0,
                         (at(10, 2), at(10, 3), at(10, 4), at(10, 5)), ("AAA",)))
    assert rt.bar_holes == other.bar_holes == [(at(10, 2), at(10, 6))]
    eng._on_gap(GapEvent(at(10, 20).astimezone(UTC), at(10, 21).astimezone(UTC), 60.0, (at(10, 20),), ("AAA",),
                         cause="queue_overflow"))
    assert rt.bar_holes[-1] == (at(10, 20), at(10, 21)) and len(other.bar_holes) == 1


def test_missing_prior_session_moves_coverage_to_today(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20), prior_day=1)   # 2 Oct holiday, 3-4 weekend, 5 Oct missing
    _, payload = body(eng)
    assert payload["covers_from"] == at(9, 15).astimezone(UTC).isoformat()


def test_idle_minutes_are_final_only_while_the_socket_ticks(tmp_path):
    eng, rt, clock = make(tmp_path, at(10, 35, 30))         # last bar 10:29, no forming minute (an illiquid stock)
    grace = eng.cfg.sessions.close_grace_seconds
    expected = bars.minute_floor(at(10, 35, 30) - timedelta(seconds=grace + bars_read.IDLE_FINAL_MARGIN_S))
    assert body(eng)[1]["complete_through"] == expected.astimezone(UTC).isoformat()
    eng.collector.connected = False
    assert body(eng)[1]["complete_through"] == at(10, 30).astimezone(UTC).isoformat()
    eng.collector.connected, eng.collector.age = True, 60.0  # connected but silent: not proof of no trades
    assert body(eng)[1]["complete_through"] == at(10, 30).astimezone(UTC).isoformat()
    eng.collector.age, eng.warmup["state"] = 0.5, "backfilling today"
    assert body(eng)[1]["complete_through"] == at(10, 30).astimezone(UTC).isoformat()
    eng.warmup["state"] = "done"
    clock[0] = at(16, 0)                                    # after the close: final through the session end only
    window = bars.session_window(at(16, 0).date())
    close = at(window[1].hour, window[1].minute)
    assert body(eng)[1]["complete_through"] == close.astimezone(UTC).isoformat()


def test_t1317_symbol_that_stopped_ticking_is_not_final_while_the_socket_ticks(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 35, 30))
    eng.collector.own_live = False                          # socket fine for others, this symbol evicted / silent
    assert body(eng)[1]["complete_through"] == at(10, 30).astimezone(UTC).isoformat()


def test_index_minute_waiting_for_its_future_volume_is_not_final(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    rt.pending_idx = {at(10, 29): (None, 0.0)}
    _, payload = body(eng)
    assert payload["complete_through"] == at(10, 29).astimezone(UTC).isoformat()
    assert payload["bars"][-1]["ts_open"] == at(10, 28).astimezone(UTC).isoformat()


def test_rows_are_capped_and_coverage_follows_the_first_row(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    tick(rt, at(10, 30, 10))
    rt.stack = bars.TimeframeStack("AAA", {"1m": 1000})
    rt.stack.seed([*minutes(1, at(9, 15, day=1), 360), *minutes(5, at(9, 15, day=5), 360), *minutes(6, at(9, 15), 75)])
    _, payload = body(eng)
    assert payload["truncated"] is True and len(payload["bars"]) == bars_read.BARS_READ_MAX
    assert payload["covers_from"] == payload["bars"][0]["ts_open"]


def test_bar_source_serves_a_5m_window_from_the_engine_without_history(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    tick(rt, at(10, 30, 10))

    async def history(*_args):
        raise AssertionError("the engine covers this window; insight_data must not be asked")

    async def run():
        app = service.create_app(eng)
        reader = bar_source.EngineBars(base="http://t")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await bar_source.read_candles(11, "5m", at(10, 0).astimezone(UTC), at(10, 30, 20).astimezone(UTC),
                                                 history=history, engine=reader, client=c, mode=bar_source.ENGINE)

    candles = asyncio.run(run())
    assert [c.open_time for c in candles] == [at(10, m).astimezone(UTC) for m in range(0, 30, 5)]


def test_t1299_tick_path_does_not_parse_a_time_string_per_tick(tmp_path, monkeypatch):
    """Profile of a replayed Oct-22 hour (1.3 M ticks): strptime('09:15') per tick was 12.4 s of 36.8 s in on_tick."""
    import _strptime
    eng, rt, clock = make(tmp_path, at(10, 35, 30))
    calls = []
    real = _strptime._strptime_datetime
    monkeypatch.setattr(_strptime, "_strptime_datetime", lambda *a, **k: calls.append(1) or real(*a, **k))
    for i in range(3):
        t = at(10, 35, 31 + i).astimezone(UTC)
        eng.on_tick(Tick(token=11, symbol="AAA", ts_exchange=t, ts_recv=t, ltp=101.0, volume_cum=None, ltq=None,
                         prev_close=100.0))
    assert calls == []


def test_t492_the_pre_open_cut_is_the_schedule_open_not_a_literal(tmp_path):
    """Review 23 Oct: T-1299 added a second 09:15 literal to service.py (T-492 ratchet). The tick path now asks the
    schedule (bars.session_window, cached per day): a SIMULATED era opening 09:20 makes a 09:17 tick pre-open, so its
    possibly stale snapshot close is not latched; the first tick at or after the schedule open latches it."""
    from datetime import time as dtime

    class Era:
        def window(self, day, segment):
            return dtime(9, 20), dtime(15, 30)

    eng, rt, clock = make(tmp_path, at(9, 17))
    bars.use_schedule(Era())
    try:
        t = at(9, 17).astimezone(UTC)
        eng.on_tick(Tick(token=11, symbol="AAA", ts_exchange=t, ts_recv=t, ltp=101.0, volume_cum=None, ltq=None,
                         prev_close=100.0))
        assert rt.pdc_from_tick is False                                 # old: 09:17 >= literal 09:15, latched
        t = at(9, 20).astimezone(UTC)
        eng.on_tick(Tick(token=11, symbol="AAA", ts_exchange=t, ts_recv=t, ltp=101.0, volume_cum=None, ltq=None,
                         prev_close=100.0))
        assert rt.pdc_from_tick is True
    finally:
        bars.use_schedule(None)
