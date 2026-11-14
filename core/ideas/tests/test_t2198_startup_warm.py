"""T-2198 (live 29 Oct 2026 09:50, after the 09:14 / 09:32 / 09:49 decisions restarts: Observed signals 1.5 s,
Premarket plan 1.6 s, Acks 1.2 s, Inbox 1.4 s, the Desk page 4.0 s, then decaying): the first page loads after a
restart built every Desk list cold on the request path. Now the service builds the Desk's reads once at start-up
(ideas/startup_warm.py), and /health/ready waits for that, bounded (Settings.startup_warm_seconds).

Every idea and row is SIMULATED; no Kite, no network, no orders. No sleeps: a held warm read waits on an Event, the
bound is checked on a fake clock, and the test waits for the warm pass itself (bounded)."""
from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ideas import startup_warm
from shared.startup_warm import StartupWarm   # T-3020: the one shared warm runner
from ideas.api import create_app
from ideas.ideas.router import shared as router_shared
from ideas.ideas.store import IdeaStore
from ideas.tests import test_t927_ideas_desk_list as t927
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t566_inbox_diet import seed

WEB = Path(__file__).resolve().parents[2] / "web"   # T-3266: the shared read table is hooks/query-core.ts DATASETS
IDEAS = dict(startup_warm.WARM_READS)["ideas"]


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ---------------------------------------------------------------- the warm pass
def test_t2198_ready_waits_for_every_warm_read_and_a_slow_one_never_past_the_bound():
    async def main():
        clock, release = FakeClock(), asyncio.Event()
        warm = StartupWarm(20.0, (("fast", "/a"), ("slow", "/b"), ("broken", "/c")), monotonic=clock)

        async def get(name, path):
            if name == "slow":
                await release.wait()
            if name == "broken":
                raise RuntimeError("SIMULATED source down")
            return 200
        assert warm.ready() is False                      # never ready before the warm started
        task = warm.start(get)
        for _ in range(5):
            await asyncio.sleep(0)                        # scheduling only: the fast and broken reads answer
        assert warm.results["fast"]["status"] == 200 and warm.results["broken"]["error"] == "RuntimeError"
        assert warm.ready() is False and warm.snapshot()["state"] == "warming"
        clock.t += 19.9
        assert warm.ready() is False
        clock.t += 0.1                                    # the bound: liveness no longer waits for the slow read
        assert warm.warming() is False and warm.settled() is True
        # T-3508: a required read FAILED, so the warm is not ready (old: ready, its exception counted as done)
        assert warm.ready() is False and warm.snapshot()["state"] == "failed"
        release.set()
        await task
        assert warm.done() and warm.snapshot()["state"] == "failed" and warm.results["slow"]["status"] == 200
        assert warm.snapshot()["reads"]["broken"]["outcome"] == "failed"
    asyncio.run(main())


def test_t3508_one_required_read_503_is_not_warm_complete():
    """Old code: done() counted any status, so a 503 from a required read left the service ready."""
    async def main():
        warm = StartupWarm(20.0, (("desk", "/a"), ("plan", "/b")))
        await warm.start(lambda name, path: _status(503 if name == "plan" else 200))
        assert warm.done() and warm.complete() is False and warm.ready() is False
        snap = warm.snapshot()
        assert snap["state"] == "failed" and snap["not_warmed"] == ["plan"] and snap["ready"] is False
        assert snap["reads"]["plan"] == {"status": 503, "seconds": snap["reads"]["plan"]["seconds"],
                                         "required": True, "outcome": "failed", "attempts": 1,
                                         "last_error": "HTTP 503", "gave_up": False, "retrying": True,
                                         "retry_mode": "backoff"}
        warm.stop()                                   # the retry of the failed required read (its own tests below)
    asyncio.run(main())


def test_t3508_an_optional_read_that_fails_is_degraded_and_never_holds_readiness():
    async def main():
        warm = StartupWarm(20.0, (("desk", "/a"), ("review", "/b")), optional={"review"})
        await warm.start(lambda name, path: _status(500 if name == "review" else 200))
        assert warm.ready() is True and warm.snapshot()["state"] == "degraded"
        assert warm.snapshot()["reads"]["review"]["required"] is False
    asyncio.run(main())


def test_t3508_an_optional_name_must_be_a_warm_read():
    with pytest.raises(ValueError):
        StartupWarm(20.0, (("desk", "/a"),), optional={"nope"})
    assert set(startup_warm.OPTIONAL_READS) < {n for n, _ in startup_warm.WARM_READS}
    assert not {n for n, _ in startup_warm.DESK_READS} & startup_warm.OPTIONAL_READS   # the Desk's reads are required


async def _status(code: int) -> int:
    return code


def test_t2198_switched_off_is_ready_at_once():
    warm = StartupWarm(20.0, startup_warm.WARM_READS, on=False)
    assert warm.ready() is True and warm.snapshot()["state"] == "off" and warm.start(None) is None


def test_t2198_the_warm_reads_are_the_desks_own_reads():
    """The warm asks for exactly what a Desk page load asks for (same query: same cache key)."""
    text = (WEB / "hooks" / "query-core.ts").read_text(encoding="utf-8")
    desk = {p.removeprefix("/api/ideas") for p in re.findall(r"path: '(/api/ideas/[^']+)'", text)}
    assert desk, "the DATASETS table was not found"
    # T-3266: the Desk's one read, named once in the Desk page's model
    view = (WEB / "components" / "desk" / "desk-view-model.js").read_text(encoding="utf-8")
    path = re.search(r"DESK_VIEW_PATH = '([^']+)'", view).group(1)
    assert startup_warm.DESK_READS[0] == ("desk_view", path)
    web = WEB
    # the page readers of the warmed reads the shared table does not hold: the Dashboard's plan, the shell's acks
    code = "\n".join((web / rel).read_text(encoding="utf-8") for rel in (
        "components/dashboard/useDashboardData.js", "components/alerts-global/model.js"))
    # T-3275: the exact path, query included (a warm of a view no page asks for builds an answer nobody reads; old code:
    # /monitor?view=desk, whose last reader went with the old Desk)
    for name, path in startup_warm.DESK_READS[1:]:   # each is still read by a page (the shared table or a page's own code)
        assert path.removeprefix("/api/ideas") in desk or path in code or path.removeprefix("/api/ideas") in code, \
            f"{name}: {path} is not a page read"


def test_t2361_the_backtesting_families_read_is_warmed_at_start_up_as_its_page_asks():
    """T-2361: the night rest stops the stack, so the first /backtesting read after every start built the families
    answer cold (3.5-8.3 s). The start-up warm asks for it, with the same path as the web client (same kept answer)."""
    client = (WEB / "lib" / "api-client.js").read_text(encoding="utf-8")
    assert ("backtest_families", "/api/ideas/backtest/view/families") in startup_warm.WARM_READS
    for name, path in startup_warm.PAGE_READS:
        assert f"${{base}}{path}`" in client, f"{name}: {path} is not the web client's read"


# ---------------------------------------------------------------- the service
@pytest.fixture
def warm_on(monkeypatch):
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "true")
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")


def _app(db: Path):
    # the market-data service is a closed local port (insight=False): every market read fails at once, no network
    return create_app(replace(make_settings(db, insight=False), trade_tracker_url=None))


def _wait_warm(c: TestClient) -> None:
    warm = c.app.state.startup_warm

    async def finished():
        await asyncio.wait_for(asyncio.shield(warm.task), 60)
    c.portal.call(finished)


@pytest.fixture
def no_day_review_fill(monkeypatch):
    """T-2891's off-market fill of earlier sessions runs on its own worker thread; it is no part of what the first reads build."""
    from ideas import day_review
    monkeypatch.setattr(day_review, "fill_kept", lambda *a, **k: None)


@pytest.mark.usefixtures("no_day_review_fill")
def test_t2198_after_the_start_up_warm_the_first_ideas_read_builds_nothing(warm_on, tmp_path, monkeypatch):
    """Old code: the first Ideas read after a start read the store and built the list on the request path."""
    db = tmp_path / "orchestrator.sqlite3"
    t927.seed(db)
    store = IdeaStore(db, "LIVE")
    store.initialize()
    seed(store, lapsed=4, pending=0, rejected=2)
    with TestClient(_app(db)) as c:
        _wait_warm(c)
        ready = c.get("/health/ready").json()
        assert ready["checks"]["warm"] is True and ready["startup_warm"]["state"] == "warm"
        assert ready["startup_warm"]["reads"]["ideas"]["status"] == 200
        assert "monitor" not in ready["startup_warm"]["reads"]
        calls = []
        real = IdeaStore.ideas
        monkeypatch.setattr(IdeaStore, "ideas", lambda self, *a, **k: (calls.append("ideas"), real(self, *a, **k))[1])
        ideas = c.get(IDEAS)
        assert ideas.status_code == 200 and ideas.json()["items"]
        assert calls == []                                # answered from the warm build
        # past the window the warm body is not used: the read builds as before
        monkeypatch.setattr(router_shared, "kept_clock", lambda: float("inf"))
        assert c.get(IDEAS).status_code == 200 and calls == ["ideas"]


def test_t2584_the_operations_board_is_warmed_as_the_shell_route_asks():
    """T-2584: the header strip's /api/shell/health (web server) forwards ideas' operations board; the warm asks for
    the same path."""
    route = (WEB / "app" / "api" / "shell" / "health" / "route.js").read_text(encoding="utf-8")
    assert ("ops_board", "/api/ideas/operations/board") in startup_warm.WARM_READS
    for name, path in startup_warm.SHELL_READS:
        assert f"${{serverBackend('ideas')}}{path}`" in route, f"{name}: {path} is not the shell route's read"


def test_t2584_after_the_start_up_warm_the_first_board_read_computes_nothing(warm_on, tmp_path, monkeypatch):
    """Old code: the board was not warmed, so the first header read after a start (live 31 Oct: 3.0 s, outside the
    start window) waited for the board's full compute on the request path."""
    from ideas import aiad_text
    monkeypatch.setattr(aiad_text, "_cfg", lambda: ("http://127.0.0.1:9", ""))   # AI section: not configured, no network
    with TestClient(_app(tmp_path / "o.sqlite3")) as c:
        _wait_warm(c)
        ready = c.get("/health/ready").json()
        assert ready["startup_warm"]["reads"]["ops_board"]["status"] == 200
        board = c.app.state.ops_board
        assert board is not None and board.computations == 1
        first = c.get("/api/ideas/operations/board")
        assert first.status_code == 200 and first.json()["schema"] == "mm.operations_board.v1"
        assert board.computations == 1                    # answered from the warm build


def test_t2198_a_hung_warm_read_holds_readiness_only_until_the_bound(warm_on, tmp_path, monkeypatch):
    held = threading.Event()

    def hung_getter(app, client=None):
        async def get(name, path):
            if name == "ideas":
                await asyncio.to_thread(held.wait, 60)    # a source that does not answer
            return 200
        return get
    import shared.startup_warm as shared_warm
    monkeypatch.setattr(shared_warm, "asgi_getter", hung_getter)   # T-3020: the one shared runner
    clock = FakeClock()
    app = _app(tmp_path / "o.sqlite3")
    app.state.startup_warm.monotonic = clock
    try:
        with TestClient(app) as c:
            first = c.get("/health/ready")
            assert first.status_code == 503 and first.json()["failed_checks"] == ["warm"]
            assert first.json()["startup_warm"]["state"] == "warming"
            # T-3020: the compose healthcheck (/health/live) is not healthy while the warm runs (old: 200 at once)
            assert c.get("/health/live").status_code == 503 and c.get("/health/live").json()["status"] == "warming"
            clock.t += app.state.startup_warm.bound_s     # the bound passed (Settings.startup_warm_seconds)
            later = c.get("/health/ready")
            # T-3487: the bound passed with the Desk's required read still running: readiness says so (old: 200,
            # "bound_passed", the first Desk list after start then built cold)
            assert later.status_code == 503 and later.json()["failed_checks"] == ["warm"], later.json()
            assert later.json()["startup_warm"]["state"] == "incomplete"
            assert later.json()["startup_warm"]["reads"]["ideas"]["outcome"] == "pending"
            assert c.get("/health/live").status_code == 200   # T-3020: liveness never held past the bound
            held.set()                                    # before the stop: the held worker thread ends at once
    finally:
        held.set()


def test_t2198_the_bound_is_a_setting(monkeypatch, tmp_path):
    from ideas.config import load_settings
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(tmp_path / "absent.env"))   # no credentials file is read
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ORCHESTRATOR_STARTUP_WARM_SECONDS", "7.5")
    assert load_settings().startup_warm_seconds == 7.5
    monkeypatch.delenv("ORCHESTRATOR_STARTUP_WARM_SECONDS")
    assert load_settings().startup_warm_seconds == 20.0
