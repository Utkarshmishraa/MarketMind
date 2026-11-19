"""T-4012 item 4 (19 Nov 2026 scorecard): a stop hit of an idea that never had an entry alert says so (28 such action-tier
STOP_HIT alerts on 15-16 Oct were exit news for something the owner was never offered). A wide spread on an open leg is
information (82 LIQUIDITY_WORSENED firings, 5 % pressed Seen); only no bid at all stays an action (test_t3111_alert_truth).
Every idea and quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import never_alerted, service
from ideas.alerts.model import Fact
from ideas.ideas.store import IdeaStore

UTC = timezone.utc
T0 = datetime(2026, 11, 16, 5, 5, 13, tzinfo=UTC)   # SIMULATED


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _fact(kind: str, idea_id: str, ref: str, **more) -> Fact:
    return Fact(kind=kind, subject=f"idea:{idea_id}", severity=more.pop("severity", "info"), producer="IDEAS:OPTION_IDEA",
                producer_ref=ref, at=T0, symbol="X", title="X NOV 100 CE", category="OPTION_IDEA", idea_id=idea_id, **more)


def _alert(conn, kind: str) -> dict:
    row = conn.execute("SELECT title, detail_json FROM alerts WHERE kind=?", (kind,)).fetchone()
    return {"title": row[0], "detail": json.loads(row[1])}


def test_a_stop_hit_of_an_idea_that_had_no_entry_alert_says_it_was_never_alerted(store):
    with store.connect() as conn:
        service._report_row_fact(conn, _fact("STOP_HIT", "I-NO-ENTRY", "e-stop-1"), None, T0, None)
        got = _alert(conn, "STOP_HIT")
    assert got["title"].endswith("(never alerted: no entry alert was sent for this idea)")
    assert got["detail"]["never_alerted"] == never_alerted.WORDS


def test_a_stop_hit_of_an_idea_that_was_alerted_is_a_plain_stop_alert(store):
    with store.connect() as conn:
        service.report_in(conn, _fact("NEW_IDEA", "I-ALERTED", "e-new-1", severity="action", entry=True), T0)
        service._report_row_fact(conn, _fact("STOP_HIT", "I-ALERTED", "e-stop-2"), None, T0 + timedelta(minutes=30), None)
        got = _alert(conn, "STOP_HIT")
    assert "never alerted" not in got["title"] and "never_alerted" not in got["detail"]


def test_the_owners_own_trade_stop_is_never_labelled_never_alerted(store):
    fact = Fact(kind="STOP_HIT", subject="pos:P1", severity="critical", producer="TRADES:PERSONAL_TRADE",
                producer_ref="e-stop-3", at=T0, symbol="X", title="X NOV 100 CE", category="PERSONAL_TRADE")
    with store.connect() as conn:
        assert never_alerted.note(conn, fact) is fact   # no idea id: a position's stop is not an idea's exit
        assert never_alerted.note(conn, _fact("TARGET_1_HIT", "I-X", "e-t1")).detail == {}   # only a stop hit
