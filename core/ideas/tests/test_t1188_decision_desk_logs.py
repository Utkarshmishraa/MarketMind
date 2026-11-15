"""T-1188 (spec 16): one INFO line per decision outcome, Desk action and research run, in the existing
`event key=value` form that console_text renders. SIMULATED fixtures only; no Kite, no network, no orders."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from shared.observability.console_text import sentence
from ideas.alert_acks import AlertAcks
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository

UTC = timezone.utc


def _lines(caplog, event):
    return [r for r in caplog.records if r.levelno == logging.INFO and r.getMessage().split(" ", 1)[0] == event]


def _pairs(record):
    return dict(p.split("=", 1) for p in record.getMessage().split(" ")[1:])


def test_desk_approve_and_reject_log_one_line_each_without_the_note(tmp_path, caplog):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    store.initialize()
    for n in (1, 2):
        store.inbox.accept(event_id=f"event-{n}", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                           message="SIMULATED fixture", symbol="RELIANCE", payload={"idea_id": f"idea-{n}"})
    caplog.set_level(logging.INFO, logger="ideas.inbox")
    store.inbox.decide("event-1", True, "private note text")
    store.inbox.decide("event-2", False, "private note text")
    approve, reject = (_pairs(r) for r in _lines(caplog, "desk_action"))
    assert approve == {"item": "event-1", "action": "APPROVE", "symbol": "RELIANCE", "status": "APPROVED",
                       "family": "-", "policy_version": "-", "test": approve["test"]}   # T-2593: strategy + policy
    assert (reject["item"], reject["action"], reject["status"]) == ("event-2", "REJECT", "REJECTED")
    assert not any("private note" in r.getMessage() for r in caplog.records)


def test_desk_ack_and_snooze_log_one_line_each_without_who(tmp_path, caplog):
    clock = lambda: datetime(2026, 10, 6, 5, 0, tzinfo=UTC)   # noqa: E731
    acks = AlertAcks(Repository(tmp_path / "o.sqlite3"), clock=clock, critical_events={"STOP_HIT"})
    caplog.set_level(logging.INFO, logger="ideas.alert_acks")
    acks.ack("k1", symbol="NIFTY", kind="TARGET_HIT", by="Some Person", source="phone")
    acks.snooze("k2", 5, symbol="TCS", kind="TARGET_HIT", by="Some Person")
    ack, snooze = (_pairs(r) for r in _lines(caplog, "desk_action"))
    assert (ack["item"], ack["action"], ack["symbol"], ack["until"], ack["source"]) == ("k1", "ACK", "NIFTY", "-", "phone")
    assert (snooze["action"], snooze["symbol"], snooze["until"]) == ("SNOOZE", "TCS", "2026-10-06T05:05+00:00")
    assert not any("Some Person" in r.getMessage() for r in caplog.records)
    assert sentence("desk_action item=k1 action=ACK symbol=NIFTY") == "Ideas ACK on NIFTY (item k1)"


def test_gate_cache_build_logs_start_and_end(tmp_path, monkeypatch, caplog):
    from ideas.tests.test_backtest_gate_cache import CONFIG, tr
    from backtest.core import cli
    import shared.observability.client as telemetry

    class Quiet:   # never reach the live Operations collector, never replace pytest's log handlers
        def close(self):
            pass
    monkeypatch.setattr(telemetry, "configure", lambda service, sink=None: Quiet())
    caplog.set_level(logging.INFO, logger="backtest.core")
    cli.write_gate_cache([tr("AAA", f"2026-03-{d:02d}", 100.0) for d in range(2, 12)], [], CONFIG, tmp_path)
    events = [r.log_event for r in caplog.records if getattr(r, "log_event", "").startswith("backtest_gate_cache")]
    assert events == ["backtest_gate_cache_started", "backtest_gate_cache_written"]
    started = next(r for r in caplog.records if getattr(r, "log_event", "") == "backtest_gate_cache_started")
    assert started.log_fields["trades"] == 10 and started.log_fields["config_version"]


def test_certification_run_logs_start_and_end(tmp_path, monkeypatch, caplog):
    from backtest.core import certify
    import shared.observability.client as telemetry

    class Quiet:
        def close(self):
            pass
    monkeypatch.setattr(telemetry, "configure", lambda service, sink=None: Quiet())
    caplog.set_level(logging.INFO, logger="backtest.core")
    certify.run(tmp_path)   # empty root: no gate run yet -> certification SKIPPED, still a start and an end line
    events = [r.log_event for r in caplog.records if getattr(r, "log_event", "").startswith("backtest_gate_certify")]
    assert events == ["backtest_gate_certify_started", "backtest_gate_certify"]
    started = caplog.records[[getattr(r, "log_event", "") for r in caplog.records].index("backtest_gate_certify_started")]
    assert started.log_fields["trades"] == 0 and started.log_fields["certify"] is True
