"""T-3867 (live 17 Nov 2026, the 11:03, 11:45 and 12:35 in-session deploys): a restarted ideas service started its loops
before market data answered it (ConnectTimeout for 6-19 s although market data was up), so about 15 warnings followed
and the 12:35 option-lane close failed and was never judged ("Insight catalogue network failure (ConnectTimeout)").

Now (1) the loops that read another service start only once ideas' start dependencies answer, bounded, with one waiting
line and one ready line, and the health check says "starting" meanwhile; (2) a lane close whose source could not be
reached is run again inside its own minute instead of being dropped; past that minute it is said once. Fixed clocks,
fakes, no network; SIMULATED. Fails on the code before T-3867 (no startup_sources; a failed close was dropped at once)."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from ideas import startup_sources
from ideas.api import create_app
from ideas.clock import IST
from ideas.ideas.option_lane import fire, live, runner, watch
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings

CLOSE = datetime(2026, 11, 6, 12, 35, tzinfo=IST)


class Clock:
    """A fake clock: monotonic seconds and the wall time move only when the fake sleep is awaited."""

    def __init__(self, wall: datetime) -> None:
        self.t, self.wall0 = 0.0, wall
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def wall(self) -> datetime:
        return self.wall0 + timedelta(seconds=self.t)

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


def _lines(caplog, level) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == level]


# ---------------------------------------------------------------- (1) the start waits for its sources
def test_the_passes_start_only_once_a_source_that_answers_after_5_s_answers_with_one_waiting_line(caplog):
    clock = Clock(CLOSE)
    asked: list[tuple[str, float]] = []

    async def probe(url: str) -> bool:
        asked.append((url, clock.t))
        if "8004" in url and clock.t < 5.0:
            raise httpx.ConnectTimeout("not yet")
        return True

    gate = startup_sources.SourcesGate((("market data", "http://md:8004/health"), ("the broker", "http://b:8000/health/live")),
                                       20.0, probe, monotonic=clock.monotonic, sleep=clock.sleep)
    passes: list[float] = []

    async def start() -> None:
        await gate.wait()
        passes.append(clock.t)   # the first pass (lane close, Desk pass, quote batch) runs here

    with caplog.at_level(logging.INFO, logger="ideas.startup_sources"):
        asyncio.run(start())
    assert passes == [5.0]                                    # no pass before market data answered
    assert gate.answered["market data"] == 5.0 and set(gate.answered) == {"market data", "the broker"}
    assert gate.settled() and not gate.waiting()
    assert min(t for url, t in asked if "8004" in url and t >= 5.0) == 5.0   # asked until it answered, then no more
    infos = _lines(caplog, logging.INFO)
    assert [m for m in infos if m.startswith("Waiting for")] == [
        "Waiting for market data and the broker to answer before the first passes (at most 20 s)"]
    assert infos[-1] == "Market data and the broker answer after 5 s: the passes start"
    assert _lines(caplog, logging.WARNING) == []
    assert gate.snapshot()["state"] == "ready"


def test_a_source_that_never_answers_holds_the_start_only_for_the_bound_and_is_one_warning(caplog):
    clock = Clock(CLOSE)

    async def probe(url: str) -> bool:
        if "8000" in url:
            raise httpx.ConnectError("refused")
        return True

    gate = startup_sources.SourcesGate((("market data", "http://md:8004/health"), ("the broker", "http://b:8000/health/live")),
                                       20.0, probe, monotonic=clock.monotonic, sleep=clock.sleep)
    with caplog.at_level(logging.INFO, logger="ideas.startup_sources"):
        asyncio.run(gate.wait())
    assert 20.0 <= clock.t <= 20.0 + startup_sources.EVERY_S
    assert _lines(caplog, logging.WARNING) == [
        "Starting the passes without the broker: no answer within 20 s; their reads fail and are tried again as usual"]
    assert gate.snapshot() == {"state": "started_without", "bound_s": 20.0, "answered_after_s": {"market data": 0.0},
                               "waiting_for": ["the broker"]}


def test_every_source_answering_at_once_says_no_waiting_line(caplog):
    async def probe(url: str) -> bool:
        return True
    gate = startup_sources.SourcesGate((("market data", "u1"),), 20.0, probe)
    with caplog.at_level(logging.INFO, logger="ideas.startup_sources"):
        asyncio.run(gate.wait())
    assert [m for m in _lines(caplog, logging.INFO) if m.startswith("Waiting")] == []


def test_the_sources_are_ideas_own_start_dependencies_never_trades(tmp_path):
    names = [name for name, _ in startup_sources.sources_of(make_settings(tmp_path / "o.sqlite3"))]
    assert names == ["market data", "the broker"]   # trades starts after ideas (compose depends_on): never waited for


def test_the_service_spawns_its_reading_loops_only_after_the_sources_answer_and_says_starting_meanwhile(tmp_path,
                                                                                                     monkeypatch):
    held: dict = {}

    class HeldGate(startup_sources.SourcesGate):
        def __init__(self, sources, bound_s, probe, **_kw):
            super().__init__(sources, bound_s, probe, on=True)

        async def wait(self) -> None:
            self.started_at = 0.0
            held["release"] = asyncio.Event()
            await held["release"].wait()
            self.finished_at = 1.0
    monkeypatch.setattr(startup_sources, "SourcesGate", HeldGate)
    db = tmp_path / "orchestrator.sqlite3"
    IdeaStore(db, "LIVE").initialize()
    app = create_app(replace(make_settings(db, insight=False), trade_tracker_url=None))
    with TestClient(app) as c:
        workers = c.app.state.supervisor.workers
        live_body = c.get("/health/live")
        assert live_body.status_code == 503 and live_body.json()["status"] == "starting"
        assert live_body.json()["waiting_for"] == ["market data", "the broker"]
        ready = c.get("/health/ready").json()
        assert ready["checks"]["sources"] is False and ready["startup_sources"]["state"] == "waiting"
        assert "nifty_context" not in workers and "lapse_sweeper" in workers   # the reading loops wait; local ones run

        async def release() -> None:
            held["release"].set()
            for _ in range(50):
                if "nifty_context" in workers:
                    return
                await asyncio.sleep(0)
        c.portal.call(release)
        assert "nifty_context" in workers
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").json()["checks"]["sources"] is True


# ---------------------------------------------------------------- (2) a lane close is retried inside its minute
class FakeService:
    def __init__(self, store, clock: Clock) -> None:
        self.store, self.state, self.clock, self.sessions = store, {}, clock.wall, None


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _network_failure() -> ValueError:
    """What the catalogue raises when market data cannot be reached (watch_market._instruments)."""
    try:
        try:
            raise httpx.ConnectTimeout("timed out")
        except httpx.HTTPError as exc:
            raise ValueError("Insight catalogue network failure (ConnectTimeout)") from exc
    except ValueError as err:
        return err


def _lane(store, clock: Clock, monkeypatch, fail_first: int | None, error=None) -> tuple[live.LiveLane, list]:
    lane = live.LiveLane(FakeService(store, clock))
    lane.strategy_ideas.start = lambda at, deps: None
    calls = {"deps": 0}

    async def deps():
        calls["deps"] += 1
        if fail_first is None or calls["deps"] <= fail_first:
            raise error or _network_failure()
        return SimpleNamespace(clock=clock.wall, params={})
    lane.deps = deps
    judged: list = []
    trigger = fire.Trigger("t1", "NIFTY", "CE", "STAGED_BREAKOUT", watch.INDEX, 25000.0, CLOSE, 25010.0, 25000.0, "")

    async def run_bar_close(at, deps_):
        now = deps_.clock()
        judged.append((at, now, runner._closes_old(trigger, now)))
        return []

    async def refresh(*_a, **_k):
        return None
    monkeypatch.setattr(runner, "run_bar_close", run_bar_close)
    monkeypatch.setattr(live.signal_hold, "refresh", refresh)
    monkeypatch.setattr(live.clk, "sleep", clock.sleep)
    return lane, judged


def test_a_close_whose_source_fails_with_a_network_error_is_judged_later_inside_its_minute(store, monkeypatch, caplog):
    """A restart at 12:35:40: market data answers only on the third try (12:35:46). Old code: the close failed at once
    and was never judged (closes in a row 1)."""
    clock = Clock(CLOSE + timedelta(seconds=40))
    lane, judged = _lane(store, clock, monkeypatch, fail_first=2)
    at = clock.wall()
    with caplog.at_level(logging.INFO, logger="ideas.ideas.option_lane.live"):
        asyncio.run(_run(lane, at))
    assert judged == [(at, CLOSE + timedelta(seconds=46), 0)]   # its own close, 46 s after the candle: not missed
    assert int(getattr(store, "option_lane_failed_closes", 0) or 0) == 0
    assert _lines(caplog, logging.WARNING) == []
    infos = _lines(caplog, logging.INFO)
    assert infos == ["Option lane 12:35 close: a source did not answer (ConnectTimeout); trying again every 3 s until 12:36",
                     "Option lane 12:35 close judged after 3 tries: its source answers again"]


def test_a_close_whose_source_never_answers_inside_its_minute_is_said_once_and_never_runs_past_it(store, monkeypatch,
                                                                                                   caplog):
    clock = Clock(CLOSE + timedelta(seconds=40))
    lane, judged = _lane(store, clock, monkeypatch, fail_first=None)
    with caplog.at_level(logging.INFO, logger="ideas.ideas.option_lane.live"):
        asyncio.run(_run(lane, clock.wall()))
    assert judged == [] and clock.wall() < CLOSE + timedelta(minutes=1)   # the 12:36 close's own run carries on
    assert store.option_lane_failed_closes == 1
    warns = _lines(caplog, logging.WARNING)
    assert len(warns) == 1 and warns[0].startswith(
        "Option lane 12:35 close not judged: a source did not answer by 12:36 (ConnectTimeout, 7 tries); 0 setups "
        "waiting on a price read")
    assert "shown as missed, never alerted late" in warns[0]


def test_a_source_that_answered_with_a_refusal_is_not_retried(store, monkeypatch, caplog):
    clock = Clock(CLOSE + timedelta(seconds=40))
    lane, judged = _lane(store, clock, monkeypatch, fail_first=None,
                         error=ValueError("Insight instrument catalogue unavailable (503)"))
    with caplog.at_level(logging.INFO, logger="ideas.ideas.option_lane.live"):
        asyncio.run(_run(lane, clock.wall()))
    assert judged == [] and clock.sleeps == [] and store.option_lane_failed_closes == 1
    assert [m for m in _lines(caplog, logging.WARNING) if m.startswith("option_lane_close_failed")]


def test_only_a_network_failure_counts_as_unreachable():
    assert isinstance(live.source_unreachable(_network_failure()), httpx.ConnectTimeout)
    assert live.source_unreachable(ValueError("Kite returned no supported instruments")) is None
    status = httpx.HTTPStatusError("503", request=httpx.Request("GET", "http://x"), response=httpx.Response(503))
    assert live.source_unreachable(status) is None


async def _run(lane: live.LiveLane, at: datetime) -> None:
    await lane.start(at)
