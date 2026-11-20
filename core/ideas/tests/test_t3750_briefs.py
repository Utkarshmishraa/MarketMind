"""T-3750 slice 1: the pre-market and after-close briefs from the plan's own read, stored once before the open, judged at the
close. Fixture plan, fixed clock, no network."""
from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import brief as B
from ideas import brief_service as S
from ideas.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
THU = date(2026, 11, 19)
BEFORE_OPEN = datetime(2026, 11, 19, 8, 45, tzinfo=IST)
IN_SESSION = datetime(2026, 11, 19, 10, 0, tzinfo=IST)
AFTER_CLOSE = datetime(2026, 11, 19, 16, 30, tzinfo=IST)
NEXT_MORNING = datetime(2026, 11, 20, 8, 30, tzinfo=IST)
NAMES = {"NIFTY": "NIFTY 50", "BANKNIFTY": "BANK NIFTY"}


def plan(session="2026-11-19", visible=False, ban=("ABC",), pdh=24800.0, pdl=24500.0, ideas=3):
    return {
        "session": session, "as_of": "2026-11-19T08:44:00+05:30",
        "backdrop": {"indices": {
            "NIFTY": {"pdh": pdh, "pdl": pdl, "pdh_source": "Kite daily candle of 2026-11-18 (stored)", "pdh_as_of": "2026-11-18",
                      "pdl_source": "Kite daily candle of 2026-11-18 (stored)", "pdl_as_of": "2026-11-18",
                      "resistance_wall": {"strike": 25000}, "support_wall": {"strike": 24400}},
            "BANKNIFTY": {"pdh": None, "pdl": None}},
            "india_vix": {"value": 13.4, "source": "index snapshot", "as_of": "2026-11-19T08:40:00+05:30", "stale": False}},
        "calendar": {"events_today": [{"label": "RBI policy decision"}], "fno_ban": list(ban), "events_sources": "event calendar"},
        "yesterday": {"counts": {"triggered": 2, "t1_before_stop": 1, "stop_first": 1}, "as_of": "2026-11-18T16:00:00+05:30"},
        "evening_recap": {"visible": visible, "session": session, "ideas": ideas, "hits": 2, "stops": 1, "as_of": "2026-11-19T16:20:00+05:30",
                          "biggest_mover": {"symbol": "RELIANCE", "r": 1.4}},
    }


def bar(day, high, low):
    return SimpleNamespace(ts=datetime(day.year, day.month, day.day, tzinfo=IST), high=high, low=low)


# --- the lines ---------------------------------------------------------------------------------------------------------

def test_premarket_lines_restate_the_plans_levels_in_plain_words_and_leave_out_what_is_not_held():
    lines = B.premarket_lines(plan(), NAMES)
    text = {l["key"]: l["text"] for l in lines}
    assert text["NIFTY:above"] == "NIFTY 50: the first test up is yesterday's high 24,800, then the call wall 25,000"
    assert text["NIFTY:below"] == "NIFTY 50: the first test down is yesterday's low 24,500, then the put wall 24,400"
    assert text["BANKNIFTY:none"] == "BANK NIFTY: yesterday's high and low are not held, so no level plan"
    assert text["vix"] == "India VIX is 13.4" and text["events"] == "Today: RBI policy decision"
    assert text["ban"] == "1 name is in the F&O ban list: ABC"   # T-4307: the count agrees with its noun and the name is said
    assert text["yesterday"] == "Last session: 2 ideas triggered; 1 reached the first target before the stop, 1 hit the stop first"
    claims = [l["claim"] for l in lines if l["claim"]]
    assert claims == [{"symbol": "NIFTY", "level": 24800.0, "side": "above"}, {"symbol": "NIFTY", "level": 24500.0, "side": "below"}]
    guard = re.compile(r"\bT-\d+\b|\b[A-Za-z0-9]+_[A-Za-z0-9_]+\b|\b(buy|sell)\b", re.I)
    assert not [l["text"] for l in lines if guard.search(l["text"])]


def test_a_wall_on_the_wrong_side_of_the_level_is_not_named():
    p = plan()
    p["backdrop"]["indices"]["NIFTY"]["resistance_wall"] = {"strike": 24700}      # under yesterday's high: no next level up
    assert [l["text"] for l in B.premarket_lines(p, NAMES) if l["key"] == "NIFTY:above"] == ["NIFTY 50: the first test up is yesterday's high 24,800"]


def test_levels_are_judged_against_the_days_high_and_low_and_a_missing_range_is_never_guessed():
    lines = B.premarket_lines(plan(), NAMES)
    up, down = [l["id"] for l in lines if l["claim"]]
    assert B.score_levels(lines, {"NIFTY": {"high": 24810.0, "low": 24520.0}}) == {up: True, down: False}
    assert B.score_levels(lines, {"NIFTY": {"high": 24790.0, "low": 24490.0}}) == {up: False, down: True}
    assert B.score_levels(lines, {}) == {up: None, down: None}
    assert B.record_of({up: True, down: False}) == {"judged": 2, "reached": 1, "label": "1 of 2 plan levels were reached"}
    assert B.record_of({up: None})["label"] == B.UNSCORED


def test_the_day_range_is_the_stored_candle_of_that_session_only():
    assert B.day_range([bar(date(2026, 11, 18), 1, 0), bar(THU, 24810.0, 24490.0)], THU) == {"high": 24810.0, "low": 24490.0, "as_of": "2026-11-19T00:00:00+05:30"}
    assert B.day_range([bar(date(2026, 11, 18), 1, 0)], THU) is None


# --- the store and the worker ------------------------------------------------------------------------------------------

@pytest.fixture
def svc(tmp_path):
    store = S.BriefStore(Repository(tmp_path / "o.sqlite3"))
    store.ensure()
    state = {"plan": plan(), "bars": [bar(THU, 24810.0, 24520.0)], "now": BEFORE_OPEN}
    service = S.BriefService(store, lambda: _async(state["plan"]), lambda symbol: state["bars"], lambda: NAMES, clock=lambda: state["now"])
    return service, state


async def _async(value):
    return value


def run(coro):
    return asyncio.run(coro)


def test_the_premarket_brief_is_stored_once_before_the_open_and_never_rewritten(svc):
    service, state = svc
    assert run(service.store_premarket(BEFORE_OPEN)) is True
    state["plan"] = plan(pdh=99999.0)                       # a later, different plan
    assert run(service.store_premarket(BEFORE_OPEN + timedelta(minutes=5))) is False
    row = service.store.get(B.PREMARKET, "2026-11-19")
    assert [l["facts"]["level"] for l in row["brief"]["lines"] if l["claim"]][0] == 24800.0
    assert row["brief"]["label"] == "EXPERIMENTAL" and row["scored"] is None


def test_nothing_is_stored_once_a_candle_has_opened_or_off_a_session_or_for_another_days_plan_or_without_a_level(svc):
    service, state = svc
    assert run(service.store_premarket(IN_SESSION)) is False                              # after the first candle
    assert run(service.store_premarket(BEFORE_OPEN + timedelta(days=3))) is False         # a Sunday
    state["plan"] = plan(session="2026-11-18")
    assert run(service.store_premarket(BEFORE_OPEN)) is False                             # yesterday's plan
    state["plan"] = plan(pdh=None, pdl=None)
    assert run(service.store_premarket(BEFORE_OPEN)) is False                             # no level held: never an empty plan
    assert service.store.get(B.PREMARKET, "2026-11-19") is None


def test_the_close_judges_the_stored_levels_only_after_the_day_candle_has_settled(svc):
    service, state = svc
    run(service.store_premarket(BEFORE_OPEN))
    assert run(service.score_due(AFTER_CLOSE)) == 0                                       # same evening: provisional, not kept
    assert run(service.score_due(NEXT_MORNING)) == 1                                      # 08:30 is past the 08:03 settle
    row = service.store.get(B.PREMARKET, "2026-11-19")
    assert sorted(row["scored"].values(), key=str) == [False, True]
    assert run(service.score_due(NEXT_MORNING + timedelta(minutes=1))) == 0               # once only


def test_a_day_without_a_stored_candle_stays_unscored(svc):
    service, state = svc
    run(service.store_premarket(BEFORE_OPEN))
    state["bars"] = []
    assert run(service.score_due(NEXT_MORNING)) == 0 and service.store.get(B.PREMARKET, "2026-11-19")["scored"] is None


# --- the reads -----------------------------------------------------------------------------------------------------------

def test_the_premarket_view_serves_the_stored_brief_with_its_record_and_each_lines_verdict(svc):
    service, state = svc
    run(service.store_premarket(BEFORE_OPEN))
    first = run(service.view("premarket", BEFORE_OPEN))
    assert first["stored"] is True and first["label"] == "EXPERIMENTAL" and first["record"]["label"] == B.UNSCORED
    run(service.score_due(NEXT_MORNING))
    later = run(service.view("premarket", NEXT_MORNING))
    assert later["last_session"] is True and later["record"]["label"] == "1 of 2 plan levels were reached"
    verdicts = {l["key"]: l["verdict"] for l in later["lines"]}
    assert verdicts["NIFTY:above"] is True and verdicts["NIFTY:below"] is False and verdicts["vix"] is None


def test_with_nothing_stored_the_premarket_view_is_built_from_the_plan_and_says_so(svc):
    service, _ = svc
    body = run(service.view("premarket", IN_SESSION))
    assert body["stored"] is False and body["note"] == S.NONE_STORED and body["lines"]


def test_the_aftermarket_view_waits_for_the_close_then_judges_the_mornings_levels(svc):
    service, state = svc
    run(service.store_premarket(BEFORE_OPEN))
    assert run(service.view("aftermarket", IN_SESSION))["status"] == "NOT_YET"
    state["plan"] = plan(visible=True)
    body = run(service.view("aftermarket", AFTER_CLOSE))
    text = [l["text"] for l in body["lines"]]
    assert text[0] == "Today: 3 ideas triggered; 2 reached the first target before the stop, 1 hit the stop first"
    assert any("the morning's level 24,800 was reached today (provisional" in t for t in text)
    assert any("the morning's level 24,500 was not reached today (provisional" in t for t in text)
    assert body["record"]["label"] == "1 of 2 plan levels were reached" and body["stored"] is True
    settled = run(service.view("aftermarket", NEXT_MORNING))
    assert not any("provisional" in l["text"] for l in settled["lines"])


def test_the_aftermarket_view_without_a_stored_morning_brief_judges_nothing(svc):
    service, state = svc
    state["plan"] = plan(visible=True)
    body = run(service.view("aftermarket", AFTER_CLOSE))
    assert body["stored"] is False and body["record"]["label"] == B.UNSCORED and "No pre-market brief" in body["note"]


def test_the_route_and_an_unknown_kind(svc, monkeypatch):
    service, _ = svc
    monkeypatch.setattr("ideas.brief_service.clk.now", lambda tz=timezone.utc: IN_SESSION)
    app = FastAPI()
    app.include_router(S.build_router(service))
    client = TestClient(app)
    assert client.get("/api/ideas/brief").json()["kind"] == "premarket"
    assert client.get("/api/ideas/brief", params={"kind": "aftermarket"}).json()["status"] == "NOT_YET"
    assert client.get("/api/ideas/brief", params={"kind": "weekly"}).status_code == 422
