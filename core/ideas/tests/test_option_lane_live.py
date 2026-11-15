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
    return {**params, "option_lane": {**params["option_lane"], "qualification": {"enabled": False}}}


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


def test_the_worker_starts_the_lane_before_every_fast_pass():
    service = Path(__file__).resolve().parents[1] / "ideas" / "service.py"
    tree = ast.parse(service.read_text(encoding="utf-8"))
    worker = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "worker")
    calls = [n.func.attr for n in ast.walk(worker) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert "start_option_lane" in calls and calls.index("start_option_lane") < calls.index("_run_fast")


def test_lane_modules_stay_small():
    folder = Path(__file__).resolve().parents[1] / "ideas" / "option_lane"
    for path in folder.glob("*.py"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 400, path.name
