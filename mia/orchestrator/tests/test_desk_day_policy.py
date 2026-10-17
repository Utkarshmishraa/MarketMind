"""User decisions 8 Oct 2026 (market expert panel Q4): GET /api/orchestrator/desk/day-policy (orchestrator/desk_day.py).

SIMULATED scans and config files only. The new-idea sound policy comes from alerts.yaml; the ranked shortlist is the latest
daily scan cut to ideas.yaml ranking.top_n; the calendar is market_calendar.json. Read-only: nothing is written.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import desk_day

IST_1100 = datetime(2026, 10, 8, 5, 30, tzinfo=timezone.utc)   # Thu 8 Oct 2026 11:00 IST
CONFIG = Path(desk_day.__file__).resolve().parents[1] / "config"


def scan(as_of: str, buy: int = 8, sell: int = 3) -> dict:
    rows = lambda side, n: [{"symbol": f"{side}{i}", "rank": i, "score": 90 - i} for i in range(1, n + 1)]  # noqa: E731
    return {"scan_id": "s1", "as_of": as_of, "buy": rows("B", buy), "sell": rows("S", sell)}


class Store:
    def __init__(self, latest):
        self.latest = latest

    def latest_scan(self):
        return self.latest


class Engine:
    def is_market_open_today(self, day):
        return True

    def trading_day(self, day):
        return True

    def current_session(self, now):
        return "ACTIVE"

    def calendar_verified(self, day):
        return True


def test_committed_alerts_yaml_carries_the_user_decisions():
    p = desk_day.sound_policy()
    assert p["valid"] is True
    # T-874: no new-idea sound after the sourced boundary (INDEX.close, 15:15 in the CAS era), not the owner's 14:45
    assert (p["mode"], p["until_ist"], p["summary_from_ist"]) == ("top_ranked", "15:15", "15:45")
    assert p["exits_always_sound"] is True


def test_invalid_sound_values_make_the_policy_unavailable(tmp_path):
    raw = yaml.safe_load((CONFIG / "alerts.yaml").read_text(encoding="utf-8"))
    raw.update(new_idea_sound="loud", new_idea_sound_until="2:45pm")
    path = tmp_path / "alerts.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    p = desk_day.sound_policy(path)
    assert p["valid"] is False and p["mode"] is None and p["until_ist"] is None
    assert "new_idea_sound must be one of" in p["reason"] and "new_idea_sound_until must be HH:MM" in p["reason"]


def test_shortlist_is_the_scan_cut_to_top_n_and_only_when_current():
    holidays = set(desk_day.load_calendar()["holidays"])
    ok = desk_day.shortlist(scan("2026-10-07"), 6, date(2026, 10, 8), holidays)
    assert ok["available"] is True and ok["top_n"] == 6
    assert [r["symbol"] for r in ok["buy"]] == ["B1", "B2", "B3", "B4", "B5", "B6"]
    assert [r["rank"] for r in ok["sell"]] == [1, 2, 3]
    stale = desk_day.shortlist(scan("2026-10-05"), 6, date(2026, 10, 8), holidays)
    assert stale["available"] is False and "expected 2026-10-07" in stale["reason"]
    # Wed 21 Oct after the Tue 20 Oct NSE holiday: the expected scan is Mon 19 Oct
    assert desk_day.shortlist(scan("2026-10-19"), 6, date(2026, 10, 21), holidays)["available"] is True
    assert desk_day.shortlist(None, 6, date(2026, 10, 8), holidays)["reason"] == "no daily scan stored yet"
    assert desk_day.shortlist(scan("2026-10-07"), True, date(2026, 10, 8), holidays)["available"] is False


def test_calendar_and_router(tmp_path):
    cal = desk_day.load_calendar()
    assert cal["available"] is True and "2026-10-20" in cal["holidays"] and cal["verified_on"]
    assert desk_day.load_calendar(tmp_path / "missing.json")["available"] is False
    body = desk_day.build_policy(Store(scan("2026-10-07")), IST_1100, engine_factory=Engine)
    assert body["today"] == "2026-10-08" and body["ranking"]["available"] is True
    assert body["session"]["trading_day"] is True
    app = FastAPI()
    app.include_router(desk_day.build_router(Store(scan("2026-10-07"))))
    r = TestClient(app).get("/api/orchestrator/desk/day-policy")
    assert r.status_code == 200
    data = r.json()
    assert data["new_idea_sound"]["mode"] == "top_ranked" and data["calendar"]["source"] == "config/market_calendar.json"


def test_a_failing_store_states_the_rank_unavailable():
    class Broken:
        def latest_scan(self):
            raise RuntimeError("db locked")
    body = desk_day.build_policy(Broken(), IST_1100, engine_factory=Engine)
    assert body["ranking"]["available"] is False and "RuntimeError" in body["ranking"]["reason"]


def test_index_underlyings_come_from_instruments_yaml_and_survive_a_missing_scan(tmp_path):
    idx = desk_day.index_underlyings()
    assert {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"} <= set(idx["symbols"]) and idx["reason"] is None
    body = desk_day.build_policy(Store(None), IST_1100, engine_factory=Engine)
    assert body["ranking"]["available"] is False and "NIFTY" in body["ranking"]["index_underlyings"]
    bad = desk_day.index_underlyings(tmp_path / "missing.yaml")
    assert bad["symbols"] == [] and "unreadable" in bad["reason"]
