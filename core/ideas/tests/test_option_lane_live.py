"""T-3266: the options alert lane inside the ideas service (option_lane/live.py) and a whole special session close.
One task per 1-minute close, one at a time, a failure shown and never raised into the worker; the worker starts it
before every fast pass; the Muhurat 8 Nov 2026 session fires on its own 14:20 candles. Mocked bars and quotes, fixed
instants; every price is SIMULATED. Fails on the code before T-3266 (no lane, and the staged lane skipped special
sessions)."""
from __future__ import annotations

import asyncio
import ast
import itertools
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import live, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only


def _four_checks(params: dict) -> dict:
    """These tests judge the four trading checks alone: the T-3291 qualification step is switched off here (its own
    tests: test_t3291_lane_qualification.py)."""
    return {**params, "option_lane": {**params["option_lane"], "qualification": {"enabled": False},
                                              "min_minutes_left": 15}}   # owner 9 Dec 2026: the shipped 120 is its own test


MUHURAT = date(2026, 11, 8)
OPENED = shared.session.session_open_at(MUHURAT)
NIFTY = [Contract(f"NIFTY26N17{k}CE", 2000 + k, "NIFTY", date(2026, 11, 17), float(k), "CE", 75, 0.05, "NFO")
         for k in range(25000, 25400, 50)]


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def test_the_muhurat_session_alerts_on_its_own_candles(store):
    """Index row NIFTY CE above the previous session's high 25100: the 14:20-14:25 candle closes at 25120."""
    ticks = itertools.count()

    async def bars(token, interval, since):
        assert since == OPENED
        return [Bar(OPENED + timedelta(minutes=i), c, c + 5, c - 5, c, 0) for i, c in enumerate([25090] * 4 + [25120] * 2)]

    async def quotes(contracts):
        now = OPENED + timedelta(minutes=5, seconds=4)
        return {c["tradingsymbol"]: ({"source": "KITE_WS_LIVE", "timestamp": now.isoformat(),
                                      "leg": {"bidprice": 61.0, "askPrice": 61.5, "openInterest": 750000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 600000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    at = OPENED + timedelta(minutes=5, seconds=2)
    deps = LaneDeps(params=baseline_only(_four_checks(load_params())), tokens={}, contracts={"NIFTY": NIFTY}, index_tokens={"NIFTY": 256265},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: None,
                    prev_levels=lambda day, roots: {"NIFTY": (25100.0, 24900.0)}, signals=signals,
                    clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), mine=my_strategies.Settings())
    (result,) = asyncio.run(runner.run_bar_close(at, deps))
    assert result.state == "ALERTED" and result.symbol == "NIFTY" and result.side == "CE"
    assert result.bar_close_at == OPENED + timedelta(minutes=5) and result.delay_s == 5.0
    assert result.contract == "NIFTY26N1725150CE"


class FakeService:
    def __init__(self, store, run):
        self.store, self.state, self.clock = store, {}, lambda: OPENED
        self.sessions = None
        self._run = run


def test_one_lane_run_at_a_time_and_a_failure_is_shown_never_raised(store, monkeypatch):
    gate = asyncio.Event()
    calls = []

    async def slow_run(at, deps):
        calls.append(at)
        await gate.wait()
        return []

    async def failing_run(at, deps):
        raise RuntimeError("quote read broke")

    async def scenario():
        lane = live.LiveLane(FakeService(store, None))

        async def deps():
            return None
        lane.deps = deps
        monkeypatch.setattr(runner, "run_bar_close", slow_run)
        first = lane.start(OPENED)
        await asyncio.sleep(0)
        assert lane.start(OPENED + timedelta(minutes=1)) is None   # the running close is left to finish
        gate.set()
        await first
        assert calls == [OPENED] and lane.service.state["option_lane"]["decisions"] == 0
        monkeypatch.setattr(runner, "run_bar_close", failing_run)
        await lane.start(OPENED + timedelta(minutes=2))
        assert lane.service.state["option_lane"]["state"].startswith("failed: RuntimeError: quote read broke")
    asyncio.run(scenario())


def test_the_lane_has_its_own_loop_and_the_fast_pass_worker_no_longer_starts_it():
    """T-4012: the worker used to start the lane only when its loop came round (behind the scan check and the previous fast
    pass of up to 75 s); now option_lane_worker starts it on every 1-minute close by itself."""
    service = Path(__file__).resolve().parents[1] / "ideas" / "service.py"
    tree = ast.parse(service.read_text(encoding="utf-8"))

    def calls(name: str) -> list[str]:
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
        return [n.func.attr for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert "start_option_lane" not in calls("worker") and "start_option_lane" in calls("option_lane_worker")
    api = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert 'sv.spawn("option_lane"' in api and "option_lane_worker" in api


def test_the_lane_loop_starts_each_close_settle_seconds_after_it_whatever_the_fast_pass_does():
    from types import SimpleNamespace
    from ideas import clock as clk
    from ideas.clock import IST
    from ideas.ideas.service import IdeasService
    now = [datetime(2026, 11, 17, 10, 0, 20, tzinfo=IST)]
    started, naps, beats = [], [], []

    class Stop(Exception):
        pass

    async def sleep(seconds):
        naps.append(seconds)
        now[0] += timedelta(seconds=seconds)

    me = SimpleNamespace(clock=lambda: now[0], tuning=SimpleNamespace(bar_settle_s=5.0), _credentials_ready=lambda: True)

    def start(at):
        started.append(at)
        if len(started) == 2:
            raise Stop

    me.start_option_lane = start
    orig = clk.sleep
    clk.sleep = sleep
    try:
        with pytest.raises(Stop):
            asyncio.run(IdeasService.option_lane_worker(me, beat=lambda: beats.append(1)))
    finally:
        clk.sleep = orig
    assert [at.strftime("%H:%M:%S") for at in started] == ["10:01:05", "10:02:05"]   # close + 5 s, then the next close
    assert all(n <= 30.0 for n in naps) and len(beats) >= 2   # the heartbeat beats while it waits


def test_the_lane_loop_does_not_start_a_close_while_credentials_are_missing():
    from types import SimpleNamespace
    from ideas import clock as clk
    from ideas.clock import IST
    from ideas.ideas.service import IdeasService
    now = [datetime(2026, 11, 17, 10, 0, 20, tzinfo=IST)]
    started = []
    ready = iter([False, True])

    class Stop(Exception):
        pass

    async def sleep(seconds):
        now[0] += timedelta(seconds=seconds)

    def start(at):
        started.append(at)
        raise Stop
    me = SimpleNamespace(clock=lambda: now[0], tuning=SimpleNamespace(bar_settle_s=5.0), start_option_lane=start,
                         _credentials_ready=lambda: next(ready))
    orig = clk.sleep
    clk.sleep = sleep
    try:
        with pytest.raises(Stop):
            asyncio.run(IdeasService.option_lane_worker(me))
    finally:
        clk.sleep = orig
    assert [at.strftime("%H:%M:%S") for at in started] == ["10:02:05"]   # the 10:01 close had no credentials: skipped


def test_lane_modules_stay_small():
    folder = Path(__file__).resolve().parents[1] / "ideas" / "option_lane"
    for path in folder.glob("*.py"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 400, path.name
