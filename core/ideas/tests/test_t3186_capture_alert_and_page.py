"""T-3186: a real capture loss is ONE alert (T-3190: its own CAPTURE_LOSS kind, urgency watch) that never offers a restart, and the Data page stops calling a session held
because one symbol had a folder. Old behaviour: no producer read a capture check; ``live_row`` said Healthy for a day with one
symbol. Simulated reports, a fixed clock, the real session calendar."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import shared.session

from ideas import data_collection as dc
from ideas.alerts import ops_facts, service
from ideas.ideas.store import IdeaStore

T0 = datetime(2026, 11, 6, 12, 0, tzinfo=timezone.utc)
SCHEDULE = shared.session.load()
CLOSED = datetime(2026, 10, 28, 20, 0, tzinfo=shared.session.IST)
WINDOW = dc.window_of(CLOSED.date(), SCHEDULE)
LOSS = {"session": "2026-11-06", "verdict": "LOSS", "plain": "Data lost on Fri 6 Nov: 2 minutes lost across 1 names."}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _open(conn, now):
    return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == ops_facts.CAPTURE_CHECK]


def test_a_loss_is_one_alert_and_never_offers_a_restart(store):
    with store.connect() as conn:
        assert ops_facts.report_capture_in(conn, LOSS, T0)["fired"] == 1
        assert ops_facts.report_capture_in(conn, LOSS, T0 + timedelta(seconds=30))["fired"] == 0
        (alert,) = _open(conn, T0 + timedelta(minutes=1))
    assert alert["kind"] == "CAPTURE_LOSS" and alert["severity"] == "action" and "Fri 6 Nov" in alert["title"]
    assert "2 minutes lost" in alert["detail"]["what"] and "restart_offer" not in alert["detail"]   # T-3190: no restart at all


def test_a_complete_day_raises_nothing_and_a_newer_check_ends_the_old_alert(store):
    with store.connect() as conn:
        assert ops_facts.report_capture_in(conn, {"session": "2026-11-05", "verdict": "COMPLETE"}, T0)["fired"] == 0
        ops_facts.report_capture_in(conn, LOSS, T0)
        later = T0 + timedelta(hours=1)
        assert ops_facts.report_capture_in(conn, {"session": "2026-11-09", "verdict": "COMPLETE"}, later)["resolved"] == 1
        assert _open(conn, later) == []


def test_a_recovered_loss_ends_the_alert_and_an_unrecovered_one_stays(store):
    with store.connect() as conn:
        partly = {**LOSS, "recovery": {"state": "PARTLY"}}
        assert ops_facts.report_capture_in(conn, partly, T0)["fired"] == 1
        later = T0 + timedelta(minutes=5)
        assert _open(conn, later) and ops_facts.report_capture_in(conn, partly, later)["fired"] == 0
        assert ops_facts.report_capture_in(conn, {**LOSS, "recovery": {"state": "RECOVERED"}}, later)["resolved"] == 1
        assert _open(conn, later) == []


def test_the_newest_report_is_read(tmp_path):
    folder = tmp_path / "reconcile"
    folder.mkdir()
    (folder / "capture-2026-11-05.json").write_text(json.dumps({"session": "2026-11-05"}), encoding="utf-8")
    (folder / "capture-2026-11-06.json").write_text(json.dumps(LOSS), encoding="utf-8")
    (folder / "settle-2026-11-07.json").write_text("{}", encoding="utf-8")
    assert ops_facts.read_capture(tmp_path)["session"] == "2026-11-06"
    assert ops_facts.read_capture(None) is None


def _row(held, capture=None, uncompacted=()):
    return dc.live_row("bars_1m", {"held": held, "error": None, "uncompacted": list(uncompacted)}, WINDOW, "closed", None, capture)


def test_a_session_with_one_symbol_is_partial_not_healthy():
    held = {d: 223 for d in WINDOW}
    held[WINDOW[-2]] = 1
    row = _row(held)
    assert row["word"] == "1 partial session" and row["tone"] == "check" and row["partial"] == [WINDOW[-2]]


def test_a_full_window_stays_healthy_and_a_spool_day_is_not_partial():
    held = {d: 223 for d in WINDOW}
    assert _row(held)["word"] == "Healthy"
    held[WINDOW[-1]] = 1
    assert _row(held, uncompacted=[WINDOW[-1]])["word"] == "Healthy"


def test_the_days_capture_check_speaks_on_the_row():
    held = {d: 223 for d in WINDOW}
    row = _row(held, {"session": WINDOW[-1], "verdict": "LOSS", "plain": "Data lost on Wed 28 Oct"})
    assert row["word"] == "Data lost" and row["tone"] == "act" and row["text"] == "Data lost on Wed 28 Oct"
    done = _row(held, {"session": WINDOW[-1], "verdict": "LOSS", "plain": "x", "recovery": {"state": "RECOVERED"}})
    assert done["word"] == "Recovered from Kite" and done["tone"] == "check"
    assert _row(held, {"session": "2020-01-01", "verdict": "LOSS", "plain": "old"})["word"] == "Healthy"


def test_the_data_page_carries_the_newest_backfill_line_and_it_never_raises_the_level(tmp_path):
    folder = tmp_path / "reconcile"
    folder.mkdir()
    for session, state in (("2026-11-05", "COMPLETE"), ("2026-11-06", "WAITING_LOGIN")):
        (folder / f"backfill_coverage-{session}.json").write_text(json.dumps(
            {"session": session, "state": state, "plain": f"backfill words {session}"}), encoding="utf-8")
    line = dc.read_backfill(tmp_path)
    assert line["session"] == "2026-11-06" and line["word"] == "Waiting" and line["tone"] == "check" and line["text"] == "backfill words 2026-11-06"
    (folder / "backfill_coverage-2026-11-06.json").write_text(json.dumps({"session": "2026-11-06", "state": "COMPLETE", "plain": "done"}), encoding="utf-8")
    assert dc.read_backfill(tmp_path)["word"] == "Done"
    assert dc.read_backfill(tmp_path / "none") is None
    view = dc.build_view(CLOSED, schedule=SCHEDULE, live={}, record=None, record_error="x", engine=None, engine_error="x", night=None, backfill=line)
    plain = dc.build_view(CLOSED, schedule=SCHEDULE, live={}, record=None, record_error="x", engine=None, engine_error="x", night=None)
    assert view["backfill"] == line and view["level"] == plain["level"] and plain["backfill"] is None


def test_the_data_page_carries_the_newest_data_quality_rows_by_index(tmp_path):
    folder = tmp_path / "reconcile"
    folder.mkdir()
    row = {"integrity": {"suspect_bars": 2, "repeated_minutes": 1}, "plain": "NIFTY: index 375/375 minutes"}
    (folder / "sla-2026-11-06.json").write_text(json.dumps({"session": "2026-11-06", "roots": {"NIFTY": row}}), encoding="utf-8")
    quality = dc.read_quality(tmp_path)
    assert (quality["session"], quality["word"], quality["tone"]) == ("2026-11-06", "3 bad bars", "check")
    assert quality["lines"] == [row["plain"]] and dc.read_quality(tmp_path / "none") is None
    view = dc.build_view(CLOSED, schedule=SCHEDULE, live={}, record=None, record_error="x", engine=None, engine_error="x", night=None, quality=quality)
    plain = dc.build_view(CLOSED, schedule=SCHEDULE, live={}, record=None, record_error="x", engine=None, engine_error="x", night=None)
    assert view["quality"] == quality and view["level"] == plain["level"] and plain["quality"] is None
