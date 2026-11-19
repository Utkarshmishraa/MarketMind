"""T-3734: the off-screen alert interface is a dry run: it logs what it would send, sends nothing, and refuses any
external channel the owner has not switched on or an alert no person approved."""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import shared.contracts.off_screen as off
from shared.contracts.off_screen import DRY_RUN, FAILED, REFUSED, Dispatcher, DryRunChannel

AT = "2026-11-19T10:05:00+05:30"
EVENT = {"event_id": "e1", "event_type": "ALERT_CE", "underlying": "NIFTY",
         "setup": {"entry_trigger": "25000", "invalidation": "24900"},
         "created_at": "2026-11-19T04:30:00Z"}


class FakePhone:
    name = "phone_push"
    external = True

    def __init__(self):
        self.sent = []

    def deliver(self, message):
        self.sent.append(message)
        return off.Delivery(self.name, off.SENT, True, "sent", message.event_id, message.at)


def test_dry_run_logs_the_text_and_sends_nothing(caplog):
    caplog.set_level(logging.INFO, logger="off_screen")
    [d] = Dispatcher([DryRunChannel()]).dispatch(EVENT, approved=False, at=AT)
    assert (d.status, d.sent, d.channel, d.event_id) == (DRY_RUN, False, "dry_run", "e1")
    record = next(r for r in caplog.records if r.message == "off_screen_dry_run")
    assert record.sent is False and record.would_send is True
    assert "ALERT CE" in record.text and "Instrument: NIFTY" in record.text and "never places orders" in record.text


def test_an_external_channel_is_refused_unless_switched_on_and_the_alert_was_approved():
    phone = FakePhone()
    off_switch = Dispatcher([phone]).dispatch(EVENT, approved=True, at=AT)[0]
    assert (off_switch.status, off_switch.sent, off_switch.reason) == (REFUSED, False, off.REFUSED_SWITCHED_OFF)
    unapproved = Dispatcher([phone], external_enabled=["phone_push"]).dispatch(EVENT, approved=False, at=AT)[0]
    assert (unapproved.status, unapproved.reason) == (REFUSED, off.REFUSED_UNAPPROVED)
    assert phone.sent == []
    ok = Dispatcher([phone], external_enabled=["phone_push"]).dispatch(EVENT, approved=True, at=AT)[0]
    assert ok.sent is True and len(phone.sent) == 1 and phone.sent[0].event_id == "e1"


def test_the_dry_run_still_runs_beside_a_refused_external_channel_and_a_failing_channel_is_isolated():
    class Boom:
        name = "chat"
        external = False

        def deliver(self, message):
            raise RuntimeError("token=abc123")

    out = Dispatcher([FakePhone(), Boom(), DryRunChannel()]).dispatch(EVENT, approved=False, at=AT)
    assert [(d.channel, d.status) for d in out] == [("phone_push", REFUSED), ("chat", FAILED), ("dry_run", DRY_RUN)]
    assert "abc123" not in out[1].reason


def test_the_message_is_redacted_and_bounded():
    event = {**EVENT, "message": "Trade closed. access_token=SECRET123 " + "x" * 2000}
    m = off.build_message(event, AT)
    assert "SECRET123" not in m.text and "[REDACTED]" in m.text and len(m.text) < off.MAX_TEXT_CHARS + 60


def test_no_network_or_broker_library_is_imported_by_the_interface():
    tree = ast.parse(Path(off.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert not names & {"httpx", "requests", "smtplib", "urllib", "socket", "telegram", "kiteconnect", "aiohttp"}
