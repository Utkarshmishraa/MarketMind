"""T-2006 (live 26 Oct 2026: TARGET_1_HIT TATACONSUM recorded 10:25:54 and 10:26:23): a position linked to an idea gets
the same level event from the Tracker (personal leg) and from the idea monitor. Both are one alert (linked_trade), and
now one firing keeps its first evidence ref, so every reader (service.read event_id, the alert history's one row per
event_id) shows it once. SIMULATED, fixed clock."""
from __future__ import annotations

from datetime import date, datetime, time

from orchestrator.alert_history import default_source
from orchestrator.alerts import service
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

DAY = date(2026, 10, 26)
CONTRACT = {"tradingsymbol": "TATACONSUM26NOV920PE", "instrument_token": 7, "exchange": "NFO", "underlying": "TATACONSUM"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def test_linked_position_target_is_one_alert_and_one_history_row(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_now", lambda: at("10:20"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    item = {"event_id": "e1", "category": "OPTION_IDEA", "payload": {"idea_id": "i1", "event_type": "IDEA"}}
    link = store.create_link(item, {"contract": CONTRACT}, at("10:00").isoformat(), at("15:40").isoformat(),
                             DAY.isoformat())
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                          position_id="p1", at=at("10:05").isoformat(), reason="auto", by="auto-link")
    common = dict(kind="TARGET_1_HIT", severity="action", tradingsymbol=CONTRACT["tradingsymbol"], symbol="TATACONSUM")
    with store.connect() as conn:
        personal = service.report_in(conn, service.Fact(subject="pos:p1", producer="TRACKER:PERSONAL_TRADE",
                                                        producer_ref="personal-t1", at=at("10:25"), position_id="p1",
                                                        category="PERSONAL_TRADE", **common), at("10:25:54"))
        idea = service.report_in(conn, service.linked_trade(conn, service.Fact(
            subject="idea:i1", producer="IDEAS:OPTION_IDEA", producer_ref="idea-t1", at=at("10:26"), idea_id="i1",
            category="OPTION_IDEA", **common)), at("10:26:23"))
        rows = [a for a in service.read(conn, open_only=False, day=DAY.isoformat(), now=at("10:30"))
                if a["kind"] == "TARGET_1_HIT"]
    assert personal["alert_id"] == idea["alert_id"]
    assert [(r["event_id"], r["fire_no"], r["reports"]) for r in rows] == [("personal-t1", 1, 2)]
    history = [h for h in default_source(store)(DAY.isoformat()) if h["event_type"] == "TARGET_1_HIT"]
    assert [h["event_id"] for h in history] == ["personal-t1"]
