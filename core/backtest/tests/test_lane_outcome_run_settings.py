"""The replay judge (backtest.sandbox.lane_outcome.run_outcomes) judges a run with that run's own settings (owner 12 Nov
2026 lane replay of every recorded day). Two defects it had:

* the exit plan came from the checkout's config/ideas.yaml, never from the run's own copy (``ideas.override.yaml``,
  written by ``run_day --override``): a run replayed with ``option_lane.exit_plan=plan`` was judged held to the close;
* every contract was walked with one flat tick (costs.yaml's 0.05 slippage floor), although the research package's
  ``scorecard.tick_of`` knows a stock option on a sub-Rs 250 underlying ticks 0.01 (NSE/FAOP/70382).

SYNTHETIC run folder; the bars, catalogue and execution model are stubbed (only what the judge passes them is checked).
Fails on the code before the fix (exit at the close, tick 0.05)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from backtest.research import costs as research_costs
from backtest.research import execution
from backtest.sandbox import lane_outcome as lo
from backtest.sandbox import lane_pass, ports
from backtest.sandbox.run_day import write_override_config
from ideas.clock import IST
from ideas.ideas import params as ideas_params

SESSION = date(2026, 11, 5)
FIRED = datetime(2026, 11, 5, 10, 0, 5, tzinfo=IST)
PLAN_AT = datetime(2026, 11, 5, 15, 15, tzinfo=IST)
CLOSE_AT = datetime(2026, 11, 5, 15, 30, tzinfo=IST)
ROWS = [
    {"state": "ALERTED", "contract": "ABC26NOV200CE", "symbol": "ABC", "side": "CE", "family": "f", "source": "list",
     "bar_close_at": "2026-11-05T10:00:00+05:30", "fired_at": FIRED.isoformat(), "entry": 20.0, "stop": 15.0,
     "targets": [30.0]},
    {"state": "ALERTED", "contract": "NIFTY26N1024000CE", "symbol": "NIFTY", "side": "CE", "family": "f",
     "source": "index", "bar_close_at": "2026-11-05T10:00:00+05:30", "fired_at": FIRED.isoformat(), "entry": 100.0,
     "stop": 80.0, "targets": [140.0]},
]


class _Bars:
    def __init__(self, *_):
        pass

    def minute(self, _name):
        return []


class _Catalogue:
    def __init__(self, *_):
        pass

    def nfo(self):
        return [{"tradingsymbol": "ABC26NOV200CE", "lot_size": 1000, "tick_size": ""},
                {"tradingsymbol": "NIFTY26N1024000CE", "lot_size": 65, "tick_size": ""}]


@pytest.fixture
def judged(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(ports, "RecordedBars", _Bars)
    monkeypatch.setattr(ports, "ReplayCatalogue", _Catalogue)
    monkeypatch.setattr(lane_pass, "read_lane", lambda _run: ROWS)
    monkeypatch.setattr(research_costs, "dated", lambda _day, *a: ({}, {}))
    monkeypatch.setattr(lo, "session_exits", lambda _day: (PLAN_AT, CLOSE_AT))
    monkeypatch.setattr(execution, "simulate", lambda **kw: seen.append(kw) or {"result": execution.UNAVAILABLE})
    (tmp_path / "manifest.json").write_text(json.dumps({"session": SESSION.isoformat(),
                                                        "inputs": {"data_dir": str(tmp_path)}}), encoding="utf-8")
    return tmp_path, seen


def test_a_run_replayed_with_the_plan_exit_is_judged_with_the_plan_exit(judged):
    run, seen = judged
    write_override_config(ideas_params.DEFAULT_PATH, {"option_lane.exit_plan": "plan"}, run)
    lo.run_outcomes(run, models=("base",))
    assert seen and all(kw["exit_at"] == PLAN_AT for kw in seen)


def test_a_run_replayed_held_to_the_close_is_judged_to_the_close(judged):
    run, seen = judged
    write_override_config(ideas_params.DEFAULT_PATH, {"option_lane.exit_plan": "close"}, run)
    lo.run_outcomes(run, models=("base",))
    assert seen and all(kw["exit_at"] == CLOSE_AT for kw in seen)


def test_each_contract_is_walked_with_its_own_tick(judged):
    run, seen = judged
    lo.run_outcomes(run, models=("base",))
    ticks = {kw["symbol"]: kw["tick"] for kw in seen}
    assert ticks == {"ABC26NOV200CE": 0.01, "NIFTY26N1024000CE": 0.05}   # NSE/FAOP/70382: strike below Rs 250


def test_an_explicit_exit_plan_wins_over_the_run_config(judged):
    run, seen = judged
    write_override_config(ideas_params.DEFAULT_PATH, {"option_lane.exit_plan": "close"}, run)
    lo.run_outcomes(run, models=("base",), exit_plan="plan")
    assert seen and all(kw["exit_at"] == PLAN_AT and kw["start"] == FIRED.replace(second=0) + timedelta(minutes=1)
                        for kw in seen)
