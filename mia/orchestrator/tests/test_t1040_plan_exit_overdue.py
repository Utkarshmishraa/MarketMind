"""T-1040 (approve-to-track AT-6): a tracked trade (ENTERED link) still open N minutes after its plan ended re-fires ONE
CRITICAL PLAN_EXIT_OVERDUE alert; never for an unlinked position, never twice for a link, and no other alert changes.
Before this the alert service had no overdue kind: a trade held past its stop was silent after the first alert.
SIMULATED, no Kite."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

from orchestrator.alerts import service
from orchestrator.alerts import config as service_config
from orchestrator.alerts.kinds import spec_kind_of
from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

DAY = date(2026, 10, 5)
CONTRACT = {"tradingsymbol": "X26OCT100CE", "instrument_token": 7, "exchange": "NFO", "underlying": "X"}


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def alerts(store: IdeaStore) -> list[dict]:
    with store.connect() as conn:
        return service.read(conn, open_only=False, day=DAY.isoformat(), now=at("11:00"))


def entered(store: IdeaStore, n: int, position_id: str) -> dict:
    item = {"event_id": f"e{n}", "category": "OPTION_IDEA", "payload": {"idea_id": f"i{n}", "event_type": "IDEA"}}
    link = store.create_link(item, {"contract": CONTRACT}, at("10:00").isoformat(), at("15:40").isoformat(),
                             DAY.isoformat())
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL",
                          position_id=position_id, at=at("10:05").isoformat(), reason="I took this", by="person")
    return link


def test_held_past_the_plan_end_fires_once_and_leaves_other_alerts_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    held, closed_pos = entered(store, 1, "p1"), entered(store, 2, "p2")
    with store.connect() as conn:   # an existing held-position alert on the same subject
        service.report_in(conn, service.Fact(kind="STOP_HIT", subject=f"link:{held['link_id']}", severity="critical",
                                             producer="TRACKER", producer_ref="t:1", at=at("10:20"), position_id="p1"))
    before = {a["alert_id"]: (a["kind"], a["severity"], a["state"], a["fire_no"]) for a in alerts(store)}
    stop = {"events": [{"type": "STOP_HIT", "at": at("10:20").isoformat()}]}
    monkeypatch.setattr(store, "ideas_by_id", lambda ids: {i: stop for i in ids})
    positions = {"p1": {"status": "OPEN"}, "p2": {"status": "CLOSED"}, "p9": {"status": "OPEN"}}   # p9: no link

    assert monitor.report_overdue(store, positions, at("10:29")) == 0          # 9 min: not yet
    assert monitor.report_overdue(store, positions, at("10:31")) == 1          # 11 min: one re-fire
    assert monitor.report_overdue(store, positions, at("10:45")) == 0          # later passes: silence
    found = [a for a in alerts(store) if a["kind"] == "PLAN_EXIT_OVERDUE"]
    assert [(a["subject"], a["severity"], a["position_id"]) for a in found] == [(f"link:{held['link_id']}", "critical", "p1")]
    assert "Still holding X26OCT100CE: the stop was reached 11 min ago" in found[0]["title"]
    after = {a["alert_id"]: (a["kind"], a["severity"], a["state"], a["fire_no"]) for a in alerts(store)
             if a["kind"] != "PLAN_EXIT_OVERDUE"}
    assert after == before
    assert closed_pos["link_id"] not in {a["subject"].split(":", 1)[1] for a in found}


def test_a_plan_that_ended_before_the_buy_or_has_not_ended_raises_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    entered(store, 1, "p1")
    entered(store, 2, "p2")
    events = {"i1": {"events": [{"type": "TIME_EXIT", "at": at("09:50").isoformat()}]}, "i2": {"events": []}}
    monkeypatch.setattr(store, "ideas_by_id", lambda ids: {i: events[i] for i in ids})
    positions = {"p1": {"status": "OPEN"}, "p2": {"status": "OPEN"}}
    assert monitor.report_overdue(store, positions, at("12:00")) == 0
    assert [a for a in alerts(store) if a["kind"] == "PLAN_EXIT_OVERDUE"] == []


def test_minutes_come_from_alerts_yaml_and_the_kind_is_critical_and_mapped():
    assert service_config.load()["overdue_minutes"] == 10.0
    assert service_config.parse({"service": {**_block(), "plan_exit_overdue_minutes": 5}})["overdue_minutes"] == 5.0
    with pytest.raises(service_config.AlertServiceConfigError):
        service_config.parse({"service": {**_block(), "plan_exit_overdue_minutes": 0}})
    from config_cache import load_yaml
    assert "PLAN_EXIT_OVERDUE" in load_yaml(service_config.ALERTS_CONFIG)["tiers"]["critical"]["events"]
    assert spec_kind_of("PLAN_EXIT_OVERDUE") == "plan_exit_overdue"


def test_own_trade_with_his_plan_refires_once_after_his_stop_or_exit_time(tmp_path, monkeypatch):
    """T-1906 (T-1035 slice 2): an own trade (no link) with the owner's plan is held past its end (his stop hit, his
    exit time passed): one PLAN_EXIT_OVERDUE on pos:<id>. Before, report_overdue looked at ENTERED links only, so an
    own trade held past his own stop never re-fired. Events from before he recorded the plan never count."""
    monkeypatch.setattr(service, "_now", lambda: at("10:06"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    plan = {"stop": 90.0, "targets": [110.0], "initial_set_at": at("10:05").isoformat()}
    positions = {
        "own": {"status": "OPEN", "tradingsymbol": "Y26OCT50PE", "user_plan": plan,
                "events": [{"type": "STOP_HIT", "at": at("10:00").isoformat()},      # rule stop, before his plan
                           {"type": "STOP_HIT", "at": at("10:20").isoformat()}]},
        "timed": {"status": "OPEN", "tradingsymbol": "Z26OCT10CE", "events": [],
                  "user_plan": {**plan, "exit_at": at("10:30").isoformat()}},
        "noplan": {"status": "OPEN", "tradingsymbol": "W26OCT5CE",
                   "events": [{"type": "STOP_HIT", "at": at("10:20").isoformat()}]},
    }
    assert monitor.report_overdue(store, positions, at("10:29")) == 0          # 9 min after his stop: not yet
    assert monitor.report_overdue(store, positions, at("10:31")) == 1          # his stop, 11 min: one re-fire
    assert monitor.report_overdue(store, positions, at("10:41")) == 1          # his exit time 10:30, 11 min
    assert monitor.report_overdue(store, positions, at("11:00")) == 0          # then silence
    found = sorted((a["subject"], a["position_id"], a["severity"]) for a in alerts(store)
                   if a["kind"] == "PLAN_EXIT_OVERDUE")
    assert found == [("pos:own", "own", "critical"), ("pos:timed", "timed", "critical")]
    titles = {a["subject"]: a["title"] for a in alerts(store) if a["kind"] == "PLAN_EXIT_OVERDUE"}
    assert "the stop was reached 11 min ago" in titles["pos:own"]
    assert "the plan exit time passed 11 min ago" in titles["pos:timed"]


def _block() -> dict:
    return {"ttl_seconds": {"critical": 259200, "action": 600, "info": 300}, "cooldown_seconds": {"default": 300},
            "derived": {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03}}}
