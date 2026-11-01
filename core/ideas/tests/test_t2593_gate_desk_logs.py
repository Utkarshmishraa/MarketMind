"""T-2593 (spec 16 target logs, 21 Oct gap): one log line per gate PASS / BLOCK that says why, for which strategy and
under which policy version, and one per Desk approve / reject that names the strategy and that policy version. Both go
through shared.observability (structured fields for the collector; the console line is console_text's plain
sentence, the current Docker log format). SIMULATED fixtures; fixed clock values. Old code: the gate line had no
outcome, reason or policy version, and the Desk line no strategy or policy version."""
from __future__ import annotations

import logging
from datetime import datetime

from ideas.ideas import backtest_gate
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from shared.observability.console_text import sentence

T0 = datetime(2026, 11, 2, 9, 40, tzinfo=IST)


def _gate_lines(caplog) -> list[dict]:
    return [r.log_fields for r in caplog.records if getattr(r, "log_event", None) == "backtest_gate_verdict"]


def test_a_gate_verdict_logs_pass_or_block_with_reason_strategy_and_policy_version(caplog, monkeypatch):
    monkeypatch.setattr(backtest_gate, "_verdict_log", {"session": None, "seen": {}})
    caplog.set_level(logging.INFO, logger=backtest_gate.log.name)
    backtest_gate.log_verdict("ev1", "PULLBACK", "HOLD", "UNPROVEN_FAMILY", "enforce_negative", T0,
                              reason="the family has no certified backtest", symbol="TCS", policy_version="a1b2c3d4e5f6")
    backtest_gate.log_verdict("ev2", "BREAKOUT", "ELIGIBLE", "OK", "enforce_negative", T0,
                              reason="every condition met", symbol="INFY", policy_version="a1b2c3d4e5f6")
    block, passed = _gate_lines(caplog)
    assert block == {"event_id": "ev1", "outcome": "BLOCK", "family": "PULLBACK", "symbol": "TCS", "verdict": "HOLD",
                     "code": "UNPROVEN_FAMILY", "reason": "the family has no certified backtest",
                     "mode": "enforce_negative", "policy_version": "a1b2c3d4e5f6"}
    assert (passed["outcome"], passed["family"], passed["reason"]) == ("PASS", "BREAKOUT", "every condition met")
    assert sentence("backtest_gate_verdict", "backtest_gate_verdict", block) == (
        "Gate BLOCK for PULLBACK on TCS: the family has no certified backtest (policy a1b2c3d4e5f6, enforce_negative)")


def test_a_desk_decision_names_the_strategy_and_the_policy_version(tmp_path, caplog):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    gate = {"family": "PULLBACK", "config_version": "a1b2c3d4e5f6", "verdict": "ELIGIBLE"}
    store.inbox.accept(event_id="event-1", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                       message="SIMULATED fixture", symbol="TCS", payload={"idea_id": "idea-1", "backtest_gate": gate})
    store.inbox.accept(event_id="event-2", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                       message="SIMULATED fixture", symbol="INFY", payload={"idea_id": "idea-2"})
    caplog.set_level(logging.INFO, logger="ideas.inbox")
    store.inbox.decide("event-1", True, "private note text")
    store.inbox.decide("event-2", False, "")
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("desk_action ")]
    approve, reject = (dict(p.split("=", 1) for p in line.split(" ")[1:]) for line in lines)
    assert (approve["action"], approve["family"], approve["policy_version"]) == ("APPROVE", "PULLBACK", "a1b2c3d4e5f6")
    assert (reject["action"], reject["family"], reject["policy_version"]) == ("REJECT", "-", "-")
    assert not any("private note" in line for line in lines)
