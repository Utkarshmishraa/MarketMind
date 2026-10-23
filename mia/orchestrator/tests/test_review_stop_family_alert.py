"""Review 23 Oct 2026 (double stop siren): the idea's STOP_HIT and the Tracker's TRAILING_STOP_HIT for one linked trade
were two CRITICAL alerts, because alert_id hashed the kind and linked_trade only merges facts of the same kind. Both
kinds are one stop family for identity; the alert shows the more specific kind and its text. SIMULATED ids only."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from orchestrator.alerts import service
from orchestrator.alerts.model import Fact, alert_id, shown_kind
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_t911_alert_service import CFG, T0


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    with s.connect() as conn:
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, session,"
                     " state, position_id, entered_at, updated_at) VALUES ('L-SIM','I-SIM-1','ev-sim','OPTION_IDEA',"
                     "'NFO','2026-10-19','ENTERED','P-SIM-1',?,?)", (T0.isoformat(), T0.isoformat()))
    return s


def _idea_stop(ref="idea-stop"):
    return Fact(kind="STOP_HIT", subject="idea:I-SIM-1", severity="critical", producer="IDEAS", producer_ref=ref,
                at=T0, idea_id="I-SIM-1", category="OPTION_IDEA", title="Idea stop 42 hit")


def _trail_stop(ref="pos-trail"):
    return Fact(kind="TRAILING_STOP_HIT", subject="pos:P-SIM-1", severity="critical", producer="TRACKER",
                producer_ref=ref, at=T0 + timedelta(seconds=2), position_id="P-SIM-1",
                title="traded 47 - at or through the MIA trailing stop 48", detail={"trail": {"text": "trailed"}})


def _open_criticals(conn):
    return conn.execute("SELECT alert_id, kind, title, detail_json FROM alerts WHERE severity='critical'"
                        " AND state IN ('FIRING','ACKED')").fetchall()


@pytest.mark.parametrize("order", ["idea_first", "tracker_first"])
def test_idea_stop_and_tracker_trailing_stop_of_one_linked_trade_are_one_alert(store, order):
    facts = [_idea_stop(), _trail_stop()] if order == "idea_first" else [_trail_stop(), _idea_stop()]
    with store.connect() as conn:
        out = [service.report_in(conn, service.linked_trade(conn, f), T0 + timedelta(seconds=5), cfg=CFG) for f in facts]
        rows = _open_criticals(conn)
    assert out[0]["alert_id"] == out[1]["alert_id"]                      # old: two ids, two sirens
    assert len(rows) == 1
    kind, title, detail = rows[0][1], rows[0][2], json.loads(rows[0][3] or "{}")
    assert kind == "TRAILING_STOP_HIT"                                   # the specific kind is shown either way
    assert title.endswith("trailing stop 48") and detail == {"trail": {"text": "trailed"}}


def test_code_review_9_a_trailing_stop_stored_under_its_old_id_is_found_after_an_in_session_deploy(store):
    """Code review 23 Oct #9: the build before IDENTITY_KIND hashed TRAILING_STOP_HIT under its own kind. A report
    after a deploy inside the session missed that row and FIRED a second critical while the old one stayed FIRING."""
    import hashlib
    with store.connect() as conn:
        first = service.report_in(conn, _trail_stop("pos-trail-old"), T0 + timedelta(seconds=5), cfg=CFG)
        session = conn.execute("SELECT session FROM alerts WHERE alert_id=?", (first["alert_id"],)).fetchone()[0]
        legacy = hashlib.sha256(f"TRAILING_STOP_HIT|pos:P-SIM-1|{session}".encode()).hexdigest()[:24]
        for table in ("alerts", "alert_refs"):   # as the old build stored it (alert_events is append-only)
            conn.execute(f"UPDATE {table} SET alert_id=? WHERE alert_id=?", (legacy, first["alert_id"]))
        again = service.report_in(conn, _trail_stop("pos-trail-new"), T0 + timedelta(seconds=20), cfg=CFG)
        rows = _open_criticals(conn)
        ref = conn.execute("SELECT alert_id FROM alert_refs WHERE producer_ref='pos-trail-new'").fetchone()[0]
    assert again["alert_id"] == legacy and ref == legacy
    assert len(rows) == 1                                                  # old code: two open criticals


def test_plain_stop_ids_unchanged_and_other_kinds_stay_apart():
    assert alert_id("TRAILING_STOP_HIT", "pos:P", "2026-10-19") == alert_id("STOP_HIT", "pos:P", "2026-10-19")
    assert alert_id("STOP_NEAR", "pos:P", "2026-10-19") != alert_id("STOP_HIT", "pos:P", "2026-10-19")
    assert shown_kind("TRAILING_STOP_HIT", "STOP_HIT") == "TRAILING_STOP_HIT"
    assert shown_kind("STOP_HIT", "TRAILING_STOP_HIT") == "TRAILING_STOP_HIT"
    assert shown_kind("STOP_NEAR", "STOP_HIT") == "STOP_NEAR"
