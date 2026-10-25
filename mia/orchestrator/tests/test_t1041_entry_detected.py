"""T-1041 (approve-to-track AT-7): a link moving to ENTERED (auto-link or the user's "I took this") reports one quiet
ENTRY_DETECTED ACTION alert to the one alert service; no other alert's tier or sound changes. SIMULATED, no Kite."""
from __future__ import annotations

from datetime import date, datetime, time

from orchestrator.alerts import service
from orchestrator.alerts.feed import service_only
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

DAY = date(2026, 10, 5)
CONTRACT = {"tradingsymbol": "X26OCT100CE", "instrument_token": 7, "exchange": "NFO", "underlying": "X"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def waiting(store: IdeaStore, n: int) -> dict:
    item = {"event_id": f"e{n}", "category": "OPTION_IDEA", "payload": {"idea_id": f"i{n}", "event_type": "IDEA"}}
    return store.create_link(item, {"contract": CONTRACT}, at("10:00").isoformat(), at("15:40").isoformat(),
                             DAY.isoformat())


def alerts(store: IdeaStore) -> list[dict]:
    with store.connect() as conn:
        return service.read(conn, open_only=False, day=DAY.isoformat(), now=at("10:10"))


def test_an_entered_link_raises_one_quiet_entry_detected_and_leaves_other_alerts_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:   # an existing held-position alert of another kind
        service.report_in(conn, service.Fact(kind="STOP_NEAR", subject="pos:p9", severity="action", producer="TRACKER",
                                             producer_ref="t:1", at=at("10:01"), position_id="p9"))
    before = {a["alert_id"]: (a["kind"], a["severity"]) for a in alerts(store)}

    auto, manual = waiting(store, 1), waiting(store, 2)
    store.transition_link(auto["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                          position_id="p1", at=at("10:05").isoformat(), reason="auto", by="auto-link")
    store.transition_link(manual["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL",
                          position_id="p2", at=at("10:06").isoformat(), reason="I took this", by="person")
    store.transition_link(manual["link_id"], "CLOSED", only_from=("ENTERED",), at=at("10:08").isoformat(),
                          reason="position closed", by="monitor")   # closing raises nothing new

    found = [a for a in alerts(store) if a["kind"] == "ENTRY_DETECTED"]
    assert sorted((a["subject"], a["severity"], a["position_id"]) for a in found) == [
        (f"link:{auto['link_id']}", "action", "p1"), (f"link:{manual['link_id']}", "action", "p2")]
    assert all("Entry found" in a["title"] for a in found)
    assert {a["alert_id"]: (a["kind"], a["severity"]) for a in alerts(store) if a["kind"] != "ENTRY_DETECTED"} == before
    with store.connect() as conn:   # the Desk feed lists it (no inbox row behind it)
        assert {r["event_type"] for r in service_only(conn, at("10:07"))} >= {"ENTRY_DETECTED"}


def test_a_replay_store_raises_nothing(tmp_path):
    store = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    store.initialize()
    link = waiting(store, 3)
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL", position_id="p3",
                          at=at("10:05").isoformat(), reason="test")
    assert [a for a in alerts(store) if a["kind"] == "ENTRY_DETECTED"] == []
