"""Review C / workstream A6 (17 Nov 2026): a bar touching both the stop and the target is resolved by ONE rule in every
outcome path: the recorded trades inside the bar when they exist, else the configured ambiguous_bar_rule (stop_first).

Old behaviour this fails on: lane_outcome.walk and research.execution.simulate hard-coded "stop first" and never read
finer data, so a bar whose recorded trades show the target first still counted as a stop, and the two paths did not read
the configured rule the live lifecycle reads. Mocked bars and ticks; no store, no Kite.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backtest import outcomes
from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.sandbox import lane_outcome

T0 = datetime.fromisoformat("2026-10-27T10:01:00+05:30")
BOTH = SimpleNamespace(open_time=T0, close_time=T0 + timedelta(minutes=1), open=100.0, high=125.0, low=85.0, close=100.0)
TARGET_FIRST = [(T0 + timedelta(seconds=5), 101.0), (T0 + timedelta(seconds=20), 125.0), (T0 + timedelta(seconds=40), 85.0)]
STOP_FIRST = [(T0 + timedelta(seconds=5), 89.0), (T0 + timedelta(seconds=20), 125.0)]


def test_the_configured_rule_is_the_live_lifecycles_and_the_labellers():
    from ideas.ideas.lifecycle import ambiguous_rule
    from shared.contracts.ideas_params import load_params
    from backtest.splits import load_validation
    rule = outcomes.ambiguous_rule()
    assert rule == ambiguous_rule(load_params()) == "stop_first"
    # the engine labeller's own key (validation.yaml labelling) must never say something else
    assert (load_validation().get("labelling") or {}).get("ambiguous_bar_rule") == rule


def test_finer_data_decides_and_the_rule_only_without_it():
    assert outcomes.first_in_bar(BOTH, 90.0, 120.0, TARGET_FIRST) == ("t1", False)
    assert outcomes.first_in_bar(BOTH, 90.0, 120.0, STOP_FIRST) == ("stop", False)
    assert outcomes.first_in_bar(BOTH, 90.0, 120.0, None) == ("stop", True)          # stop_first, flagged
    assert outcomes.first_in_bar(BOTH, 90.0, 120.0, [(T0, 100.0)]) == ("stop", True)  # no tick decides
    with pytest.raises(ValueError):
        outcomes.first_in_bar(BOTH, 90.0, 120.0, None, rule="coin_flip")


def test_open_heuristic_reads_as_the_live_lifecycle_step_does():
    gap_up = SimpleNamespace(**{**vars(BOTH), "open": 121.0})
    assert outcomes.first_in_bar(gap_up, 90.0, 120.0, None, rule="open_heuristic") == ("t1", True)
    assert outcomes.first_in_bar(BOTH, 90.0, 120.0, None, rule="open_heuristic") == ("stop", True)


def test_the_lane_walk_uses_the_trades_inside_the_bar():
    walked = lane_outcome.walk(100.0, 90.0, 120.0, [BOTH], T0, None, ticks_of=lambda b: TARGET_FIRST)
    assert walked["result"] == lane_outcome.T1 and walked["ambiguous"] is False
    walked = lane_outcome.walk(100.0, 90.0, 120.0, [BOTH], T0, None)
    assert walked["result"] == lane_outcome.STOP and walked["ambiguous"] is True


def test_the_execution_model_uses_the_same_resolver():
    def sim(ticks_of):
        return ex.simulate(ask=100.0, stop=90.0, target=110.0, bars=[BOTH], start=T0, exit_at=T0 + timedelta(minutes=2),
                           lot=50.0, model=ex.MODELS["base"], cell={"median": 0.5, "pct": 1.0, "p90": 2.0}, tick=0.05,
                           costs=rc.dated("2026-10-27")[0], symbol="X26NOV100CE", ticks_of=ticks_of)
    with_ticks, without = sim(lambda b: TARGET_FIRST), sim(None)
    assert with_ticks["result"] == ex.TARGET and with_ticks["ambiguous"] is False
    assert without["result"] == ex.STOP and without["ambiguous"] is True


def test_the_tape_reader_returns_only_the_trades_inside_the_bar(monkeypatch):
    from datetime import timezone
    from backtest.sandbox import ports
    utc = T0.astimezone(timezone.utc)
    tape = [SimpleNamespace(ts_exchange=utc - timedelta(seconds=1), ltp=1.0),
            SimpleNamespace(ts_exchange=utc + timedelta(seconds=3), ltp=2.0),
            SimpleNamespace(ts_exchange=utc + timedelta(minutes=1), ltp=3.0)]
    calls = []
    monkeypatch.setattr(ports, "tape_minutes", lambda d, s, c: calls.append(c) or {"tape": tape})
    ticks_of = lane_outcome.tape_ticks("data", T0.date(), "X26NOV100CE")
    assert [p for _at, p in ticks_of(BOTH)] == [2.0] and ticks_of(BOTH) and calls == ["X26NOV100CE"]
