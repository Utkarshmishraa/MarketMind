"""Live 19 Nov 2026 (Trades follow-up): "Plan exit overdue" and the Critical bar fired at 15:50, twenty minutes after the
options closed (F&O continuous ends 15:30), saying "your plan says exit" when no exit can be placed.

Fix: the overdue re-fire (``monitor.report_overdue``) is said only while the position's own session is open
(shared.session, ``monitor._market_open``); a position still held at the close gets its ONE re-fire at the next open
(once per link as before); a day the session owner cannot verify counts as unknown, never closed. SIMULATED, no Kite."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ideas.alerts import service
from ideas.ideas import monitor
from ideas.ideas.store import IdeaStore
from shared.session import IST

DAY = date(2026, 10, 5)   # a Monday session
CONTRACT = {"tradingsymbol": "X26OCT100CE", "instrument_token": 7, "exchange": "NFO", "underlying": "X"}


def at(hm: str, day: date = DAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(hm), IST)


def _store(tmp_path, monkeypatch, plan_exit="15:20"):
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    item = {"event_id": "e1", "category": "OPTION_IDEA", "payload": {"idea_id": "i1", "event_type": "IDEA"}}
    link = store.create_link(item, {"contract": CONTRACT}, at("10:00").isoformat(), at("15:40").isoformat(), DAY.isoformat())
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL", position_id="p1",
                          at=at("10:05").isoformat(), reason="I took this", by="person")
    plan_end = {"events": [{"type": "TIME_EXIT", "at": at(plan_exit).isoformat()}]}   # the plan exit time passed
    monkeypatch.setattr(store, "ideas_by_id", lambda ids: {i: plan_end for i in ids})
    return store


def _fired(store) -> list[dict]:
    with store.connect() as conn:
        day = (DAY + timedelta(days=1)).isoformat()
        return [a for d in (DAY.isoformat(), day) for a in service.read(conn, open_only=False, day=d, now=at("10:00"))
                if a["kind"] == "PLAN_EXIT_OVERDUE"]


def test_no_overdue_alert_after_the_options_closed_one_at_the_next_open(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    held = {"p1": {"status": "OPEN", "kind": "OPTION"}}
    assert monitor.report_overdue(store, held, at("15:25")) == 0          # 5 min: not yet
    assert monitor.report_overdue(store, held, at("15:50")) == 0          # old: 1 (a Critical alert, F&O closed 15:30)
    assert _fired(store) == []
    next_open = at("09:20", DAY + timedelta(days=1))
    assert monitor.report_overdue(store, held, next_open) == 1            # the one re-fire, while it can be acted on
    assert monitor.report_overdue(store, held, next_open + timedelta(minutes=5)) == 0
    assert len(_fired(store)) == 1


def test_it_still_fires_in_session_for_an_option_and_for_a_position_of_no_known_kind(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, plan_exit="14:00")
    assert monitor.report_overdue(store, {"p1": {"status": "OPEN", "kind": "OPTION"}}, at("14:05")) == 0   # 5 min: not yet
    assert monitor.report_overdue(store, {"p1": {"status": "OPEN", "kind": "OPTION"}}, at("14:11")) == 1   # in session
    (tmp_path / "again").mkdir()
    store = _store(tmp_path / "again", monkeypatch, plan_exit="14:00")
    assert monitor.report_overdue(store, {"p1": {"status": "OPEN"}}, at("14:11")) == 1                     # no kind: still said
