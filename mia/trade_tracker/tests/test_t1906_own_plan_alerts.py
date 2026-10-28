"""T-1906 (T-1035 slice 2, owner 18 Oct: a Liquide suggestion taken in Kite): the owner adds his own plan (stop,
targets, exit time, source) to an own trade and it gets the lifecycle alerts of a MarketMind trade on HIS levels.
Before, ``set_plan`` "raises no alert": an own trade at or through his stop stayed silent, and it had no exit time or
source at all. SIMULATED, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker

from trade_tracker.personal_rules import own_plan
from trade_tracker.storage import TradeRepository

DAY = (2026, 10, 6)   # a Tuesday session in config/session_schedule.yaml


def at(hm: str) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(*DAY, h, m, tzinfo=IST)


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    pos = {"id": "liq", "position_key": "NFO|Y26OCT50PE|NRML", "status": "OPEN", "first_seen": at("10:00").isoformat(),
           "tradingsymbol": "Y26OCT50PE", "exchange": "NFO", "product": "NRML", "kind": "OPTION", "side": "BUY",
           "anchor_entry": 100.0, "avg_price": 100.0, "quantity": 75, "lot_size": 75, "ltp": 100.0,
           "levels": {"status": "AVAILABLE", "basis": "RULE_LEVELS", "stop": 80.0, "targets": [130.0]},
           "current_stop": 80.0}
    with t.repo.connect() as conn:
        t._save(conn, pos, at("10:00"))
    return t


def _row(t) -> dict:
    import json
    with t.repo.connect() as conn:
        return json.loads(conn.execute("SELECT payload FROM personal_positions WHERE id='liq'").fetchone()["payload"])


def check(t, ltp: float, hm: str) -> list[str]:
    pos = _row(t)
    pos["ltp"] = ltp
    asyncio.run(t._check(None, pos, at(hm)))
    return [e["event_type"] for e in t.events_for("liq")]


def test_plan_records_exit_time_and_source_and_refuses_bad_ones(tracker):
    plan = tracker.set_plan("liq", 90.0, [110.0, 120.0], at("10:05"), "14:30", "  Liquide  ")["user_plan"]
    assert plan["exit_at"] == at("14:30").isoformat() and plan["idea_source"] == "Liquide"
    assert own_plan(_row(tracker))["stop"] == 90.0
    moved = tracker.set_plan("liq", 92.0, [110.0, 120.0], at("10:06"))["user_plan"]   # a stop move keeps both
    assert (moved["exit_at"], moved["idea_source"]) == (at("14:30").isoformat(), "Liquide")
    for bad in ("25:00", "abc", "08:00", "10:00"):          # not a time, outside the session, already passed
        with pytest.raises(ValueError):
            tracker.set_plan("liq", 90.0, None, at("10:07"), bad)
    with pytest.raises(ValueError):
        tracker.set_plan("liq", 90.0, None, at("10:07"), None, "x" * 41)


def test_own_plan_targets_then_stop_alert_once_each_on_his_levels(tracker):
    tracker.set_plan("liq", 90.0, [110.0], at("10:05"), None, "Liquide")
    assert check(tracker, 95.0, "10:10") == []                        # between his stop and target: quiet
    assert check(tracker, 111.0, "10:20") == ["TARGET_1_HIT"]
    assert check(tracker, 112.0, "10:21") == ["TARGET_1_HIT"]          # once
    assert check(tracker, 89.5, "10:40") == ["TARGET_1_HIT", "STOP_HIT"]
    assert check(tracker, 85.0, "10:41") == ["TARGET_1_HIT", "STOP_HIT"]   # once; the MIA rule stop 80 is not alerted
    hit = tracker.events_for("liq")[-1]
    assert "your stop 90.0 (your plan, from Liquide)" in hit["message"]


def test_no_plan_or_an_idea_plan_keeps_the_mia_levels(tracker):
    """Unchanged: an own trade with no plan of his, or a leg tracked on an approved idea plan, keeps its MIA levels."""
    assert own_plan(_row(tracker)) is None
    tracker.set_plan("liq", 90.0, None, at("10:05"))
    assert own_plan({**_row(tracker), "levels": {"status": "AVAILABLE", "basis": "APPROVED_PLAN"}}) is None


def test_his_exit_time_replaces_the_rule_plan_exit(tracker, monkeypatch):
    tracker.set_plan("liq", 90.0, None, at("10:05"), "13:00")
    monkeypatch.setattr(tracker, "_time_facts", lambda pos, now: {"minutes_to_plan_exit": 200, "minutes_before": 10,
                                                                  "plan_exit_at": at("15:15").isoformat()})
    pos = _row(tracker)
    tracker._time_check(pos, at("12:40"))
    assert [e["event_type"] for e in tracker.events_for("liq")] == []           # 20 min out: before the warning
    tracker._time_check(pos, at("12:51"))
    tracker._time_check(pos, at("13:00"))
    events = tracker.events_for("liq")
    assert [e["event_type"] for e in events] == ["PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED"]
    assert "Your plan exit 13:00 in 9 min" in events[0]["message"] and "13:00 your plan exit reached" in events[1]["message"]
