"""T-3475 (owner 13 Nov 2026): after the watchdog's rest cycle stopped the collector for the night (rest-collector,
~17:30 IST), the ideas readers of the collector (engine bars with their 5/20/80/300 s back-off, the plan's scanner, the
stream leases, the one-minute liveness probe) kept calling it all night and logged ConnectTimeout lines. Now one
read-only helper, shared.collector_state (shared.session's quiet spell + the rest cycle's record in the watchdog
state), says the collector rests: no request, no failure line, one 'collector_resting' line; requests resume at the
morning start or the pre-open. A missing record keeps today's behaviour (fail toward trying, said as ``missing``).
Fixed clocks (Fri 30 Oct 2026 18:00 IST, Mon 2 Nov 2026), a temporary watchdog folder, mocked transports (no live
service). Fails on the old code: there was no shared.collector_state and no reader checked the rest."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

import shared.session
from ideas import bar_source, clock as clk
from ideas.ideas.stream_leases import StreamLeases
from shared import collector_state

IST = shared.session.IST
FRI_EVENING = datetime(2026, 10, 30, 18, 0, tzinfo=IST)      # after the close and the collector's rest
MON_BEFORE_START = datetime(2026, 11, 2, 7, 30, tzinfo=IST)   # before the morning start (08:00) of Mon 2 Nov
MON_AFTER_START = datetime(2026, 11, 2, 8, 30, tzinfo=IST)    # after it, before the 09:00 pre-open
MON_PRE_OPEN = datetime(2026, 11, 2, 9, 5, tzinfo=IST)


def watchdog(tmp_path, rest=None, start=None, awake=None):
    body = {"containers": {}, **({"rest": rest} if rest is not None else {}), **({"start": start} if start else {})}
    (tmp_path / "state.json").write_text(json.dumps(body), encoding="utf-8")
    if awake is not None:
        (tmp_path / "awake").write_text(json.dumps(awake), encoding="utf-8")
    return tmp_path


RESTED = {"collector_rested_session": "2026-10-30", "collector_rest_confirmed": "2026-10-30", "collector_launched_at": "2026-10-30T12:00:00+00:00"}


@pytest.fixture
def rested(tmp_path, monkeypatch):
    d = watchdog(tmp_path, RESTED)
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(d))
    return d


class Transport(httpx.AsyncBaseTransport):
    """Counts requests; answers like a collector that is down (ConnectTimeout) or up (an empty body)."""

    def __init__(self, up: bool = False) -> None:
        self.up, self.urls = up, []

    async def handle_async_request(self, request):
        self.urls.append(str(request.url))
        if not self.up:
            raise httpx.ConnectTimeout("timed out", request=request)
        return httpx.Response(200, json={"bars": [], "covers_from": None, "complete_through": None}, request=request)


def test_the_calendar_days_used_here_are_what_the_tests_assume():
    sched = shared.session.load()
    assert sched.day_state(FRI_EVENING.date()) == shared.session.OPEN
    assert sched.day_state(MON_PRE_OPEN.date()) == shared.session.OPEN


def test_the_rest_holds_off_market_and_ends_at_the_morning_start_or_the_pre_open(tmp_path):
    d = watchdog(tmp_path, RESTED)
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=d) is True
    assert collector_state.resting(MON_BEFORE_START, reader="t", state_dir=d) is True
    assert collector_state.resting(MON_PRE_OPEN, reader="t", state_dir=d) is False
    started = watchdog(tmp_path, RESTED, start={"day": "2026-11-02", "attempts": [1.0]})
    assert collector_state.resting(MON_AFTER_START, reader="t", state_dir=started) is False
    # the record of Friday's start (before the rest) does not end Friday's rest
    same_day = watchdog(tmp_path, RESTED, start={"day": "2026-10-30", "attempts": [1.0]})
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=same_day) is True


def test_a_rest_requested_but_not_confirmed_is_not_resting(tmp_path):
    """T-3538 (review 14 Nov 2026): the watchdog writes collector_rested_session before it launches the stop; only the
    confirmed stop (collector_rest_confirmed, from the stop's own exit-0 row) makes the readers skip the collector."""
    asked = {"collector_rested_session": "2026-10-30", "collector_launched_at": "2026-10-30T12:00:00+00:00"}
    d = watchdog(tmp_path, asked)
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=d) is False      # old code: True
    record = collector_state.rest_record(FRI_EVENING, state_dir=d)
    assert record["collector"] is False and record["collector_requested"] is True
    assert collector_state.night_rest(FRI_EVENING, state_dir=d)["collector"] is False   # a failed stop stays act now
    confirmed = watchdog(tmp_path, {**asked, "collector_rest_confirmed": "2026-10-30"})
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=confirmed) is True


def test_the_owners_start_after_the_rest_ends_it_an_older_one_does_not(tmp_path):
    woke = watchdog(tmp_path, RESTED, awake={"session": "2026-10-30", "since": "2026-10-30T13:00:00+00:00"})
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=woke) is False
    before = watchdog(tmp_path, RESTED, awake={"session": "2026-10-30", "since": "2026-10-30T11:00:00+00:00"})
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=before) is True


def test_no_record_keeps_todays_behaviour_and_says_why(tmp_path):
    missing = tmp_path / "missing"
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=missing) is False
    assert collector_state.rest_record(FRI_EVENING, state_dir=missing)["record"] == "missing"
    (tmp_path / "state.json").write_text("not json", encoding="utf-8")
    assert collector_state.rest_record(FRI_EVENING, state_dir=tmp_path)["record"] == "unreadable"
    (tmp_path / "old").mkdir()
    old = watchdog(tmp_path / "old", {"collector_rested_session": "2026-10-29", "collector_rest_confirmed": "2026-10-29"})   # an older session's rest
    assert collector_state.resting(FRI_EVENING, reader="t", state_dir=old) is False


def test_one_resting_line_per_rest_and_one_when_it_ends(tmp_path, caplog):
    d = watchdog(tmp_path, RESTED)
    collector_state.resting(MON_PRE_OPEN, reader="t", state_dir=d)    # start from "not resting"
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="shared.collector_state"):
        for _ in range(5):
            collector_state.resting(FRI_EVENING, reader="t", state_dir=d)
        collector_state.resting(MON_PRE_OPEN, reader="t", state_dir=d)
    lines = [r.getMessage() for r in caplog.records]
    assert sum("collector_resting" in m for m in lines) == 1
    assert sum("collector_rest_over" in m for m in lines) == 1


def test_engine_bars_make_no_request_and_log_no_failure_while_the_collector_rests(rested, caplog):
    transport = Transport()
    engine = bar_source.EngineBars(base="http://collector:8005")

    async def read(at):
        with clk.use(clk.ManualClock(at)):
            async with httpx.AsyncClient(transport=transport) as client:
                return await engine.minute_bars(client, 256265, at)

    with caplog.at_level(logging.INFO, logger="ideas.bar_source"):
        for _ in range(4):
            assert asyncio.run(read(FRI_EVENING)) is None
    assert transport.urls == []
    assert engine.counters["engine_resting"] == 4 and engine.counters["engine_unavailable"] == 0
    assert not [r for r in caplog.records if "engine_bars_unavailable" in r.getMessage()]
    asyncio.run(read(MON_PRE_OPEN))                                    # the pre-open: asked again
    assert len(transport.urls) == 1


def test_engine_bars_without_a_record_still_ask(tmp_path, monkeypatch):
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(tmp_path / "missing"))
    transport = Transport()
    engine = bar_source.EngineBars(base="http://collector:8005")

    async def read():
        with clk.use(clk.ManualClock(FRI_EVENING)):
            async with httpx.AsyncClient(transport=transport) as client:
                return await engine.minute_bars(client, 256265, FRI_EVENING)

    asyncio.run(read())
    assert len(transport.urls) == 1 and engine.counters["engine_unavailable"] == 1


def test_t4074_a_collector_that_stays_down_without_a_rest_record_is_one_log_line_not_one_per_back_off(tmp_path, monkeypatch, caplog):
    """T-4074 (live 17 Nov 2026: 'Live bars from the collector not available' every 5 minutes all night when the rest record
    was missing): each back-off rung logged its line. One line per outage and reason; the engine answering ends the outage,
    so the next outage says itself again. Every back-off still counts."""
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(tmp_path / "missing"))
    class Answers(Transport):
        async def handle_async_request(self, request):
            return httpx.Response(200, json={"tf": "1m", "bars": [], "covers_from": None,
                                             "complete_through": "2026-10-30T18:00:00+05:30"}, request=request)

    down, up = Transport(), Answers()
    seconds = [0.0]
    engine = bar_source.EngineBars(base="http://collector:8005", clock=lambda: seconds[0])

    async def read(transport, minutes):
        seconds[0] = minutes * 60.0
        at = FRI_EVENING.replace(hour=18 + minutes // 60, minute=minutes % 60)
        with clk.use(clk.ManualClock(at)):
            async with httpx.AsyncClient(transport=transport) as client:
                return await engine.minute_bars(client, 256265, at)

    def said():
        return [r for r in caplog.records if "engine_bars_unavailable" in r.getMessage()]

    with caplog.at_level(logging.INFO, logger="ideas.bar_source"):
        for minutes in (0, 10, 20, 30, 40, 50):   # each past the longest back-off (300 s): six real failures
            assert asyncio.run(read(down, minutes)) is None
        assert engine.counters["engine_unavailable"] == 6 and len(said()) == 1   # old: six lines
        assert asyncio.run(read(up, 60)) is not None
        asyncio.run(read(down, 70))
        assert len(said()) == 2   # a new outage after the engine answered is said again


def test_stream_leases_post_nothing_and_log_nothing_while_the_collector_rests(rested, caplog):
    transport = Transport()
    leases = StreamLeases(base="http://collector:8005")

    async def run(at):
        with clk.use(clk.ManualClock(at)):
            async with httpx.AsyncClient(transport=transport) as client:
                await leases.renew(client, {"D": {1: "NIFTY26NOVFUT"}, "C": {2: "NIFTY26N0425000CE"}})
                await leases.lease_stocks(client, {3: "INFY"}, FRI_EVENING.date())
                await leases.lease_picks(client, {4: "NIFTY26N0425100CE"}, 5)
                return await leases.lease_read(client, 5, "NIFTY26N0425200CE", 5)

    with caplog.at_level(logging.WARNING, logger="ideas.ideas.stream_leases"):
        assert asyncio.run(run(FRI_EVENING)) is False
    assert transport.urls == [] and leases.counters["failed"] == 0 and leases.counters["renewals"] == 0
    assert leases.counters["resting_skipped"] == 4 and not caplog.records
    asyncio.run(run(MON_PRE_OPEN))
    assert transport.urls                                              # the pre-open: leased again


def test_the_plan_scanner_asks_nothing_while_the_collector_rests(rested, monkeypatch):
    from ideas import premarket_plan as pp, premarket_plan_router as prr
    import ideas.loopback_url as lu
    transport = Transport(up=True)
    sources: dict = {}
    monkeypatch.setattr(pp, "PremarketPlanService", lambda src, *a, **k: sources.update(src) or SimpleNamespace())
    monkeypatch.setattr(lu, "service_client", lambda timeout, **k: httpx.AsyncClient(transport=transport, timeout=timeout))
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    prr.build_router(SimpleNamespace(), SimpleNamespace(database_path="x", daily_bars_since=None), None, None,
                     SimpleNamespace(), SimpleNamespace(insight_data_url=""))

    async def scan(at):
        with clk.use(clk.ManualClock(at)):
            return await sources["scanner"]()

    assert asyncio.run(scan(FRI_EVENING)) is None and transport.urls == []
    asyncio.run(scan(MON_PRE_OPEN))
    assert transport.urls == ["http://127.0.0.1:8005/scanner"]


def test_the_liveness_probe_records_the_rest_without_asking(rested, tmp_path, monkeypatch):
    import ideas.operations as ops_mod
    from ideas.storage import Repository
    seen = []

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, timeout=None, headers=None):
            seen.append(url)
            raise httpx.ConnectTimeout("timed out")

    real = collector_state.resting
    at = {"now": FRI_EVENING}
    monkeypatch.setattr(collector_state, "resting", lambda now, **k: real(at["now"], **k))   # the fixed clock
    monkeypatch.setattr(ops_mod.httpx, "AsyncClient", FakeClient)
    ops = ops_mod.Operations(Repository(tmp_path / "ops.db"), {"SIGNAL_ENGINE": "http://collector:8005/health"})
    row = asyncio.run(ops.probe())["services"][0]
    assert seen == [] and row["status"] == "UNAVAILABLE" and row["resting"] is True
    at["now"] = MON_PRE_OPEN
    assert asyncio.run(ops.probe())["services"][0]["error_type"] == "ConnectTimeout" and seen
