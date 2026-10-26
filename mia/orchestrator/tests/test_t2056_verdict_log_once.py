"""T-2056 (live 26 Oct: 3,889 backtest_gate_verdict rows for ~290 entry events, one held event 80 times): a held
entry event is re-evaluated on every live pass by design, but its verdict is logged only when it is new or changed for
that event within the IST session. Fixed clock values; no wall clock."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import IST

T0 = datetime(2026, 10, 26, 9, 15, tzinfo=IST)


def _lines(caplog) -> list[dict]:
    return [r.log_fields for r in caplog.records if getattr(r, "log_event", None) == "backtest_gate_verdict"]


def test_the_same_held_verdict_logs_once_per_session(caplog, monkeypatch):
    monkeypatch.setattr(backtest_gate, "_verdict_log", {"session": None, "seen": {}})
    caplog.set_level(logging.INFO, logger=backtest_gate.log.name)
    for minute in range(0, 80 * 5, 5):          # 80 live passes, as event f45f686d8a1fd055 on 26 Oct
        backtest_gate.log_verdict("ev1", "BREAKOUT", "HOLD", "UNPROVEN_FAMILY", "enforce_negative",
                                  T0 + timedelta(minutes=minute))
    assert len(_lines(caplog)) == 1


def test_a_changed_verdict_or_a_new_session_logs_again(caplog, monkeypatch):
    monkeypatch.setattr(backtest_gate, "_verdict_log", {"session": None, "seen": {}})
    caplog.set_level(logging.INFO, logger=backtest_gate.log.name)
    assert backtest_gate.log_verdict("ev1", "PULLBACK", "HOLD", "UNPROVEN_FAMILY", "enforce_negative", T0)
    assert backtest_gate.log_verdict("ev2", "PULLBACK", "HOLD", "UNPROVEN_FAMILY", "enforce_negative", T0)
    assert backtest_gate.log_verdict("ev1", "PULLBACK", "ELIGIBLE", "OK", "enforce_negative",
                                     T0 + timedelta(minutes=5))          # the rebuilt cache released it
    assert not backtest_gate.log_verdict("ev1", "PULLBACK", "ELIGIBLE", "OK", "enforce_negative",
                                         T0 + timedelta(minutes=10))
    assert backtest_gate.log_verdict("ev1", "PULLBACK", "ELIGIBLE", "OK", "enforce_negative",
                                     T0 + timedelta(days=1))             # next session starts a fresh memo
    assert [(f["event_id"], f["verdict"]) for f in _lines(caplog)] == [
        ("ev1", "HOLD"), ("ev2", "HOLD"), ("ev1", "ELIGIBLE"), ("ev1", "ELIGIBLE")]
