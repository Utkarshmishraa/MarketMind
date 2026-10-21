"""T-1188 (spec 16): one INFO line per decision outcome, Desk action and research run, in the existing
`event key=value` form that console_text renders. SIMULATED fixtures only; no Kite, no network, no orders."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from market_observability.console_text import sentence
from orchestrator.alert_acks import AlertAcks
from orchestrator.ideas.store import IdeaStore
from orchestrator.storage import Repository
from orchestrator.tests.test_t409_nifty_context import _analysis, _decide, _kite_only

UTC = timezone.utc


def _lines(caplog, event):
    return [r for r in caplog.records if r.levelno == logging.INFO and r.getMessage().split(" ", 1)[0] == event]


def _pairs(record):
    return dict(p.split("=", 1) for p in record.getMessage().split(" ")[1:])


def test_one_decision_outcome_line_per_saved_decision_with_id_outcome_reasons_strategy_policy(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="orchestrator.engine")
    decision, _ = _decide(tmp_path, _kite_only(datetime.now(UTC)), _analysis())
    [line] = _lines(caplog, "decision_outcome")
    pairs = _pairs(line)
    assert pairs["decision_id"] == decision["decision_id"] and pairs["symbol"] == "NIFTY"
    assert pairs["outcome"] == "PASS" and pairs["reasons"] == "none" and pairs["strategy"] == "pipeline-v1"
    assert pairs["policy"] and pairs["policy"] != "unknown"
    assert sentence(line.getMessage()).startswith("Decision PASS for NIFTY (decision id ")


def test_no_live_source_is_block_with_its_reason_code_and_no_analysis_is_hold(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="orchestrator.engine")
    _decide(tmp_path / "a", [], _analysis())
    _decide(tmp_path / "b", _kite_only(datetime.now(UTC)), None)
    block, hold = (_pairs(r) for r in _lines(caplog, "decision_outcome"))
    assert (block["outcome"], block["reasons"]) == ("BLOCK", "NO_LIVE_SOURCE")
    assert (hold["outcome"], hold["reasons"], hold["strategy"]) == ("HOLD", "ANALYSIS_NOT_READY", "initial-no-trade-v1")


def test_a_build_without_persist_logs_nothing(tmp_path, caplog):
    from dataclasses import replace

    from orchestrator.engine import DecisionEngine
    from orchestrator.tests.test_runtime import make_settings
    caplog.set_level(logging.INFO, logger="orchestrator.engine")
    settings = replace(make_settings(tmp_path / "d.db"), config_dir=tmp_path)
    repo = Repository(settings.database_path)
    repo.initialize()
    DecisionEngine(settings, repo).create_decision([], None, persist=False)
    assert _lines(caplog, "decision_outcome") == []


def test_desk_approve_and_reject_log_one_line_each_without_the_note(tmp_path, caplog):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    for n in (1, 2):
        store.inbox.accept(event_id=f"event-{n}", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                           message="SIMULATED fixture", symbol="RELIANCE", payload={"idea_id": f"idea-{n}"})
    caplog.set_level(logging.INFO, logger="orchestrator.inbox")
    store.inbox.decide("event-1", True, "private note text")
    store.inbox.decide("event-2", False, "private note text")
    approve, reject = (_pairs(r) for r in _lines(caplog, "desk_action"))
    assert approve == {"item": "event-1", "action": "APPROVE", "symbol": "RELIANCE", "status": "APPROVED",
                       "test": approve["test"]}
    assert (reject["item"], reject["action"], reject["status"]) == ("event-2", "REJECT", "REJECTED")
    assert not any("private note" in r.getMessage() for r in caplog.records)


def test_desk_ack_and_snooze_log_one_line_each_without_who(tmp_path, caplog):
    clock = lambda: datetime(2026, 10, 6, 5, 0, tzinfo=UTC)   # noqa: E731
    acks = AlertAcks(Repository(tmp_path / "o.sqlite3"), clock=clock, critical_events={"STOP_HIT"})
    caplog.set_level(logging.INFO, logger="orchestrator.alert_acks")
    acks.ack("k1", symbol="NIFTY", kind="TARGET_HIT", by="Some Person", source="phone")
    acks.snooze("k2", 5, symbol="TCS", kind="TARGET_HIT", by="Some Person")
    ack, snooze = (_pairs(r) for r in _lines(caplog, "desk_action"))
    assert (ack["item"], ack["action"], ack["symbol"], ack["until"], ack["source"]) == ("k1", "ACK", "NIFTY", "-", "phone")
    assert (snooze["action"], snooze["symbol"], snooze["until"]) == ("SNOOZE", "TCS", "2026-10-06T05:05+00:00")
    assert not any("Some Person" in r.getMessage() for r in caplog.records)
    assert sentence("desk_action item=k1 action=ACK symbol=NIFTY") == "Desk ACK on NIFTY (item k1)"


def test_gate_cache_build_logs_start_and_end(tmp_path, monkeypatch, caplog):
    from orchestrator.tests.test_backtest_gate_cache import CONFIG, tr
    from replay_lab.backtest import cli
    import market_observability.client as telemetry

    class Quiet:   # never reach the live Operations collector, never replace pytest's log handlers
        def close(self):
            pass
    monkeypatch.setattr(telemetry, "configure", lambda service, sink=None: Quiet())
    caplog.set_level(logging.INFO, logger="replay_lab.backtest")
    cli.write_gate_cache([tr("AAA", f"2026-03-{d:02d}", 100.0) for d in range(2, 12)], [], CONFIG, tmp_path)
    events = [r.log_event for r in caplog.records if getattr(r, "log_event", "").startswith("backtest_gate_cache")]
    assert events == ["backtest_gate_cache_started", "backtest_gate_cache_written"]
    started = next(r for r in caplog.records if getattr(r, "log_event", "") == "backtest_gate_cache_started")
    assert started.log_fields["trades"] == 10 and started.log_fields["config_version"]


def test_certification_run_logs_start_and_end(tmp_path, monkeypatch, caplog):
    from replay_lab.backtest import certify
    import market_observability.client as telemetry

    class Quiet:
        def close(self):
            pass
    monkeypatch.setattr(telemetry, "configure", lambda service, sink=None: Quiet())
    caplog.set_level(logging.INFO, logger="replay_lab.backtest")
    certify.run(tmp_path)   # empty root: no gate run yet -> certification SKIPPED, still a start and an end line
    events = [r.log_event for r in caplog.records if getattr(r, "log_event", "").startswith("backtest_gate_certify")]
    assert events == ["backtest_gate_certify_started", "backtest_gate_certify"]
    started = caplog.records[[getattr(r, "log_event", "") for r in caplog.records].index("backtest_gate_certify_started")]
    assert started.log_fields["trades"] == 0 and started.log_fields["certify"] is True
