"""T-3293 (owner 10 Nov 2026, reported twice) and the owner's 11 Nov audit ("the Desk used to show more information").

Old behaviour: GET /api/ideas/desk/view ignored ``testRun`` and ``review``, so Backtest > Test a day's "Show in Ideas"
and the Dashboard's "Last session's ideas" showed the next session's list; and each idea row had only its levels and
one word, where the old Desk card showed its asset, expiry, My strategy, the risk for 1 lot and since when it is Ready,
the backtest advice, the paper result, the alert price against now, the age of its levels and the idea's own lines.

Pinned here on fixed data (no Kite, every row SIMULATED): a run's replay is labelled "Replay of <day> · SIMULATED" with
its watch list, the lane's alerts and refusals, the replayed ideas, NIFTY's regime decisions and the timings; a session's
review lists its ideas and alerts; both are built once and kept (the live view is not built for them); a failed read
says why and is not kept; and the live idea rows carry the old card's facts again."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import desk_view, desk_view_day, desk_view_days, desk_view_facts, desk_view_router
from ideas.tests.test_t3266_desk_view import idea, monitor_result, strings

CODE = re.compile(r"\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")

REPORT = {
    "session": "2026-11-06", "label": "TEST / HISTORICAL REPLAY (SIMULATED)",
    "run": {"timing": {"wall_seconds": 812.4, "sim_seconds": 22500}},
    "option_lane": {
        "state": "RAN", "result": "FAIL", "fail_reasons": ["1 expected trigger(s) neither reached nor refused by a check"],
        "watchlist": "read", "delay_s": {"p50": 3.2, "p95": 7.9, "max": 11.0, "n": 2},
        "rows": [
            {"root": "NIFTY", "side": "CE", "family": "LEVEL_BREAK", "level": 25310.0, "status": "REACHED",
             "bar_close_at": "2026-11-06T10:16:00+05:30", "contract": "NIFTY25N1125400CE", "delay_s": 3.2,
             "quote": {"regime": "uptrend", "rule": "uptrend rule"}},
            {"root": "NIFTY", "side": "PE", "family": "LEVEL_BREAK", "level": 25050.0, "status": "REFUSED",
             "failed_check": "regime", "bar_close_at": "2026-11-06T13:01:00+05:30",
             "quote": {"regime": "downtrend", "rule": "downtrend: off"}},
            {"root": "BANKNIFTY", "side": "CE", "family": "LEVEL_BREAK", "level": 56900.0, "status": "MISSED",
             "bar_close_at": "2026-11-06T11:31:00+05:30", "why": "the lane never decided this trigger"}],
        "not_crossed": [{"root": "BANKNIFTY", "side": "PE", "level": 56010.0, "bar_close_at": None}]},
    "sim": {"alerts": [{"idea_id": "I-1", "family": "PULLBACK", "symbol": "RELIANCE", "tradingsymbol": "RELIANCE",
                        "side": "BUY", "entered": True, "entry_seen": "2026-11-06T10:40:00+05:30",
                        "facts": {"entry": 1300.0, "stop": 1288.0, "targets": [1320.0], "regime": "uptrend"},
                        "paper": {"net_rupees_1_lot": 1450.0}, "outcome": "T1_BEFORE_STOP"}],
            "watch_only": [{"idea_id": "I-2", "family": "ORB", "symbol": "INFY", "tradingsymbol": "INFY", "side": "SELL",
                            "entered": False, "first_seen": "2026-11-06T09:50:00+05:30", "facts": {}}]},
}

STORY = {"session": "2026-11-10", "ideas": [
    {"idea_id": "I-7", "symbol": "TCS", "contract": "TCS NOV 3500 CE", "fired": [
        {"kind": "NEW_IDEA", "at": "2026-11-10T04:20:00+00:00", "tier": "action", "title": "New idea TCS"}],
     "paper": {"net_rupees_1_lot": -820.0}, "held": {"ready": True, "words": "ready to take", "since": "2026-11-10T04:19:00+00:00"}},
    {"idea_id": "I-8", "symbol": "SBIN", "contract": None, "fired": [], "paper": {"status": "ACTIVE"},
     "held": {"ready": False, "words": "spread too wide", "reason": "spread 2.1% over 1.5%", "since": "2026-11-10T05:00:00+00:00"}}]}


def test_replay_body_is_the_runs_day_labelled_simulated():
    body = desk_view_day.replay_body("RUN1", REPORT, REPORT["option_lane"]["rows"])
    assert body["mode"] == "replay" and body["simulated"] is True
    assert body["label"] == "Replay of 2026-11-06 · SIMULATED" and body["live_href"] == "/ideas"
    by = {r["key"]: r for r in body["rows"]}
    assert by["lane:0"]["status"] == "Alerted" and by["lane:0"]["band"] == "act"
    assert {"name": "Delay", "value": "3.2 s"} in by["lane:0"]["numbers"]
    assert by["lane:1"]["status"] == "Refused" and "regime" in by["lane:1"]["why"]
    assert by["lane:2"]["status"] == "Missed" and by["lane:2"]["band"] == "watch"
    assert by["watch:0"]["status"] == "Not crossed" and by["watch:0"]["label"].startswith("BANKNIFTY PE below")
    assert by["idea:I-1"]["status"] == "Alert" and {"name": "Paper", "value": "+1,450 (1 lot)"} in by["idea:I-1"]["numbers"]
    assert by["idea:I-2"]["status"] == "Not entered"
    up, down = by["regime:uptrend"], by["regime:downtrend"]
    assert {"name": "Refused", "value": "1"} in down["numbers"] and down["why"] == "Rule: downtrend: off"
    assert {"name": "Decisions", "value": "1"} in up["numbers"]
    kpis = {k["key"]: k["value"] for k in body["kpis"]}
    assert kpis["alerted"] == "1" and kpis["refused"] == "1" and kpis["missed"] == "1" and kpis["ideas"] == "1"
    assert kpis["run_took"] == "812.4 s" and kpis["delay_p95"] == "7.9 s"
    assert body["day"]["text"].startswith("Lane check FAIL")
    assert [r["band"] for r in body["rows"]] == sorted((r["band"] for r in body["rows"]), key=["act", "watch", "info"].index)
    assert not [s for s in strings(body["rows"]) if CODE.search(s)]


def test_review_body_lists_the_sessions_ideas_and_alerts():
    body = desk_view_day.review_body("2026-11-10", STORY)
    assert body["mode"] == "review" and body["label"] == "Session of 2026-11-10 · review"
    tcs, sbin = body["rows"]
    assert tcs["status"] == "Alerted" and tcs["band"] == "act" and {"name": "First", "value": "09:50"} in tcs["numbers"]
    assert {"name": "Paper", "value": "-820 (1 lot)"} in tcs["numbers"]
    assert sbin["status"] == "Not ready" and "spread too wide" in sbin["why"]
    assert {k["key"]: k["value"] for k in body["kpis"]} == {"ideas": "2", "alerted": "1", "alerts": "1"}


def test_review_session_words_and_dates():
    now = datetime(2026, 11, 11, 3, 0, tzinfo=timezone.utc)   # Wed 11 Nov 08:30 IST, before the open
    assert desk_view_days.review_session("2026-11-06", now) == "2026-11-06"
    today = desk_view_days.review_session("today", now)
    assert today <= "2026-11-11" and desk_view_days.review_session("alerts", now) == today
    with pytest.raises(desk_view_days.ReviewValueError):
        desk_view_days.review_session("yesterday", now)


def _app(replay=None, story=None, monitor_calls=None):
    calls = monitor_calls if monitor_calls is not None else []

    class Snap:
        async def latest(self, key, wait=True):
            calls.append(key)
            return monitor_result(), {"version": "m1"}
    router = desk_view_router.build_router(Snap())
    router.desk_days.replay, router.desk_days.story = replay, story
    app = FastAPI()
    app.include_router(router)
    return app, router


def test_route_serves_the_run_once_and_keeps_it_without_building_the_live_view():
    reads, monitor = [], []

    def replay(run_id):
        reads.append(run_id)
        return REPORT, REPORT["option_lane"]["rows"]
    app, router = _app(replay=replay, monitor_calls=monitor)
    with TestClient(app) as client:
        first = client.get("/api/ideas/desk/view", params={"testRun": "RUN1"}).json()
        again = client.get("/api/ideas/desk/view", params={"testRun": "RUN1"}).json()
        assert client.get("/api/ideas/desk/view", params={"testRun": "../etc"}).status_code == 422
    assert first == again and first["label"].endswith("SIMULATED")
    assert reads == ["RUN1"] and monitor == []          # kept; the live view's monitor build was never asked
    assert router.desk_days.stats == {"builds": 1, "served": 1}


def test_a_failed_replay_says_why_and_is_tried_again():
    tries = []

    def replay(run_id):
        tries.append(run_id)
        raise LookupError("a replay opens outside the live session (market session live)")
    app, _ = _app(replay=replay)
    with TestClient(app) as client:
        body = client.get("/api/ideas/desk/view", params={"testRun": "RUN2"}).json()
        client.get("/api/ideas/desk/view", params={"testRun": "RUN2"})
    assert body["rows"] == [] and body["parts"]["replay"]["state"] == "error"
    assert "outside the live session" in body["parts"]["replay"]["reason"]
    assert tries == ["RUN2", "RUN2"]


def test_route_review_reads_the_session_and_keeps_a_past_one(monkeypatch):
    asked = []

    def story(session):
        asked.append(session)
        return {**STORY, "session": session}
    app, _ = _app(story=story)
    with TestClient(app) as client:
        body = client.get("/api/ideas/desk/view", params={"review": "2026-11-06"}).json()
        client.get("/api/ideas/desk/view", params={"review": "2026-11-06"})
        assert client.get("/api/ideas/desk/view", params={"review": "bad"}).status_code == 422
    assert body["mode"] == "review" and body["session"] == "2026-11-06" and len(body["rows"]) == 2
    assert asked == ["2026-11-06"]


def test_review_of_the_session_in_hand_is_read_again_after_a_minute(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(desk_view_days, "monotonic", lambda: clock[0])
    asked = []
    days = desk_view_days.DayViews(story=lambda s: asked.append(s) or STORY)
    asyncio.run(days.review("2026-11-10", "2026-11-10"))
    asyncio.run(days.review("2026-11-10", "2026-11-10"))
    clock[0] += desk_view_days.REVIEW_TODAY_SECONDS + 1
    asyncio.run(days.review("2026-11-10", "2026-11-10"))
    assert asked == ["2026-11-10", "2026-11-10"]


def test_live_idea_rows_carry_the_old_cards_facts():
    ready = idea("O9", "TATAMOTORS", "10:15", risk_1_lot={"rupees": 1200.0, "text": "Risk 1 lot: Rs 1,200 (costs and slippage in)"},
                 ready_since="2026-11-09T04:46:00+00:00", backtest_advisory={"text": "Backtest: 212 past trades, T1 61%", "tone": "good"},
                 idea_lines=["Stock score 78", "Another idea type agrees", "third line"], levels_age="Levels are 142 min old (limit 120)",
                 not_actionable="Premium already ran")
    ready["payload"]["contract"]["expiry"] = "2026-11-25"
    ready["payload"]["detail"]["my_strategy"] = True
    watch = idea("W9", "INFY", "10:30", action="WATCH", paper="Paper: +0.4 R so far")
    body = desk_view.build(monitor_result(queue={"items": [ready, watch], "blocked": [], "hard_to_exit": [], "held": [],
                                                "notices": [], "watch": []},
                                          alert_stats={"level": "amber", "current_window": 12, "window_minutes": 15}),
                           {"version": "m2"})
    by = {r["key"]: r for r in body["rows"]}
    r = by["idea:O9"]
    texts = [c["text"] for c in r["chips"]]
    assert texts[0] == "Stock option" and "My strategy" in texts and "Premium already ran" in texts
    assert any(t.startswith("Expires in ") and t.endswith("sessions") for t in texts)
    assert r["lines"][0] == "Risk 1 lot: Rs 1,200 (costs and slippage in) · Ready since 10:16"
    assert "Backtest: 212 past trades, T1 61%" in r["lines"] and "Levels are 142 min old" in r["lines"]
    assert "Stock score 78" in r["lines"] and "third line" not in r["lines"]
    assert {"name": "R:R", "value": "T1 1.01 · T2 2.05"} in r["numbers"]   # T-3909: (140 - 120.50) / (120.50 - 101.25), T2 160
    assert "Alert 120.50, now 121.00 (+0.4%)" in r["lines"]   # the price you would pay now (the ask)
    assert "Paper: +0.4 R so far" in by["idea:W9"]["lines"]
    assert "day" not in body   # owner 12 Nov 2026: no day lines (alert load, setups today) above live Ideas
    assert not [s for s in strings(body["rows"]) if CODE.search(s)]
    json.dumps(body)


# ── round 2 (owner 11 Nov 2026): Stock in play, the index-closed chip, "I took this" ──

def test_index_option_after_the_index_close_says_so():
    # since 3 Aug 2026 the index's continuous session closes 15:15 while F&O trades to 15:30 (config/session_schedule.yaml)
    assert desk_view_facts.index_frozen("index_option", "2026-11-09T09:50:00+00:00") is True    # 15:20 IST, a Monday
    assert desk_view_facts.index_frozen("index_option", "2026-11-09T09:30:00+00:00") is False   # 15:00 IST
    assert desk_view_facts.index_frozen("stock_option", "2026-11-09T09:50:00+00:00") is False
    assert desk_view_facts.index_frozen("index_option", "2026-11-07T09:50:00+00:00") is False   # a Saturday: no session


def test_stock_in_play_chip_carries_its_sentence():
    item = idea("N1", "INFY", "10:30", news_in_play={"stories": 3, "text": "Stock in play: 3 news stories on INFY in the last 24 h"})
    body = desk_view.build(monitor_result(queue={"items": [item], "blocked": [], "hard_to_exit": [], "held": [], "notices": [],
                                                "watch": []}), {"version": "m3"})
    chips = {c["text"]: c for c in {r["key"]: r for r in body["rows"]}["idea:N1"]["chips"]}
    assert chips["Stock in play"]["title"].startswith("Stock in play: 3 news stories on INFY")


def test_t4035_an_index_option_row_never_carries_the_stock_in_play_chip():
    """Fails on the old code: 'Buy SENSEX NOV 82600 CE ... Index option · Stock in play' (live 17 Nov 2026)."""
    news = {"stories": 2, "text": "Stock in play: 2 news stories on SENSEX in the last 24 h"}
    items = [idea("X1", "SENSEX", "10:30", news_in_play=news), idea("X2", "INFY", "10:31", news_in_play=news)]
    body = desk_view.build(monitor_result(queue={"items": items, "blocked": [], "hard_to_exit": [], "held": [], "notices": [],
                                                 "watch": []}), {"version": "m3"})
    rows = {r["key"]: r for r in body["rows"]}
    index_chips = [c["text"] for c in rows["idea:X1"]["chips"]]
    assert rows["idea:X1"]["group"] == "index_option" and "Index option" in index_chips
    assert not any("in play" in c.lower() for c in index_chips)
    assert "Stock in play" in [c["text"] for c in rows["idea:X2"]["chips"]]   # a stock option keeps it


def test_waiting_row_carries_its_link_and_your_unlinked_positions_privately():
    result = monitor_result()
    result["active"].append({"key": "P3", "position_id": "P3", "name": "INFY (SIMULATED)", "side": "BUY", "quantity": 50,
                             "avg_price": 1500.0, "link": {"link_id": "L9"}})
    row = {r["key"]: r for r in desk_view.build(result, {"version": "m4"})["rows"]}["waiting:L1"]
    assert row["link_id"] == "L1" and row["source"] == "PERSONAL"   # stripped for anyone but the owner
    assert [c["id"] for c in row["choices"]] == ["P1", "P2"]           # P3 is already linked
    assert row["choices"][0]["label"].startswith("NIFTY NOV 25000 PE")
