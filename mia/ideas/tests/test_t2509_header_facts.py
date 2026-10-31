"""T-2509 F4 / F5: GET /api/operations/board serves header.readiness {state READY|FIX, count, worst {id, words,
fix_href}, items[]} and header.data {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN, capture_reason,
as_of}, computed once on the server (ideas/header_facts.py) from the same facts as System > Health.

Old code: the board header had neither block (the web guessed "Ready" from header.causes and the capture from the
cards). SIMULATED status bodies, a fixed clock, the real session schedule only where named; no network, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

import shared.session
from ideas import header_facts as hf, ops_board
from ideas.tests.test_t1216_ops_board import STATUS, ai_down, store, summary_with  # noqa: F401 (fixture)

NOW = datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc)          # Fri 30 Oct 2026 10:30 IST, a session day
CARDS = [{"id": "ideas", "label": "Ideas", "health": "OK"}, {"id": "collector", "label": "Collector", "health": "OK"},
         {"id": "market-data", "label": "Market data", "health": "OK"}, {"id": "broker", "label": "Broker", "health": "OK"},
         {"id": "trades", "label": "Trades", "health": "OK"}, {"id": "jobs", "label": "Jobs", "health": "OK"},
         {"id": "ai", "label": "AI", "health": "UNAVAILABLE"}, {"id": "web", "label": "Web", "health": "OK"}]
VIEW = {"computed_at": NOW.isoformat(), "ticks": {"state": "live", "last_tick_age_s": 1.4},
        "datasets": [{"id": "ticks", "label": "Ticks", "gaps": [], "tone": "ok", "word": "Collecting now"},
                     {"id": "bars_1m", "label": "1-minute bars", "gaps": [], "tone": "ok", "word": "Collecting now"},
                     {"id": "daily", "label": "Daily bars", "gaps": ["2026-10-20"], "tone": "check"}]}
BAN = {"check": "PASS", "list": {"count": 3}}
GOOD = {**STATUS, "sources": {**STATUS["sources"], "kite": {"status": "OK", "state": "connected"}}}


def build(status=GOOD, cards=CARDS, rest=None, view=VIEW, ban=BAN, schedule=None, now=NOW, budget=120.0):
    return hf.build(status=status, cards=cards, rest=rest, collection=view, collection_error=None if view else "x",
                    ban=ban, ban_error=None, schedule=schedule or shared.session.load(), now=now, budget_seconds=budget)


def test_everything_fine_is_ready_with_the_kite_expiry():
    out = build()
    r = out["readiness"]
    assert r["state"] == "READY" and r["count"] == 0 and r["worst"] is None
    assert [i["id"] for i in r["items"]] == ["kite", "ban", "cal", "data", "services", "jobs"]
    kite = r["items"][0]
    assert kite["words"] == "Kite OK until 06:00" and kite["valid_until"] == "2026-10-31T06:00:00+05:30"
    assert out["data"] == {"prices_age_seconds": 1.4, "budget_seconds": 120.0, "capture": "OK", "capture_reason": None,
                           "as_of": NOW.isoformat(), "market_open": True}


def test_expired_kite_and_a_missing_ban_list_are_to_fix_worst_first():
    status = {**GOOD, "sources": {**GOOD["sources"], "kite": {"status": "FAULT", "state": "expired"}}}
    r = build(status=status, ban={"check": "FAIL", "reason": "no list"})["readiness"]
    assert r["state"] == "FIX" and r["count"] == 2
    assert r["worst"] == {"id": "kite", "words": "Kite login needed: the token has expired",
                          "fix_href": "/system?view=kite"}


def test_a_watch_item_keeps_ready_and_names_the_worst():
    r = build(ban={"check": "WARN", "reason": "Previous trading day's list (29 Oct)"})["readiness"]
    assert r["state"] == "READY" and r["count"] == 0 and r["watch_count"] == 1
    assert r["worst"]["id"] == "ban" and "29 Oct" in r["worst"]["words"]


def test_an_unverified_day_fails_closed():
    class Unverified:
        def day_state(self, day):
            return "UNKNOWN"

        def coverage(self, day):
            return {"state": "BLOCK", "detail": "no verified NSE holiday calendar"}
    r = build(schedule=Unverified())["readiness"]
    assert r["state"] == "FIX" and r["worst"]["id"] == "cal"
    broken = hf.build(status=GOOD, cards=CARDS, rest=None, collection=VIEW, collection_error=None, ban=BAN,
                      ban_error=None, schedule=None, now=NOW, budget_seconds=120.0)["readiness"]
    assert broken["state"] == "FIX" and broken["worst"]["id"] == "cal"


def test_capture_down_in_session_is_to_fix_and_resting_is_information():
    down = [{**c, "health": "FAULT"} if c["id"] == "collector" else c for c in CARDS]
    out = build(cards=down)
    assert out["data"]["capture"] == "DOWN" and "Collector" in out["data"]["capture_reason"]
    assert out["readiness"]["state"] == "FIX" and {i["id"] for i in out["readiness"]["items"] if i["level"] == "act"} \
        == {"data", "services"}
    resting = [{**c, "health": "UNAVAILABLE", "resting": True} if c["id"] == "collector" else c for c in CARDS]
    quiet = build(cards=resting, status={**GOOD, "market_open": False}, rest={"collector": True})
    assert quiet["data"]["capture"] == "RESTING" and quiet["readiness"]["state"] == "READY"


def test_old_ticks_in_session_or_a_live_dataset_gap_is_a_gap_off_market_age_is_not_judged():
    stale = {**VIEW, "ticks": {"state": "live", "last_tick_age_s": 300.0}}
    out = build(view=stale)
    assert out["data"]["capture"] == "GAP" and "300 s old (limit 120 s)" in out["data"]["capture_reason"]
    assert out["readiness"]["state"] == "READY" and out["readiness"]["worst"]["id"] == "data"
    closed = build(view=stale, status={**GOOD, "market_open": False})
    assert closed["data"]["capture"] == "OK" and closed["data"]["prices_age_seconds"] == 300.0
    gap = {**VIEW, "datasets": [{"id": "ticks", "label": "Ticks", "gaps": ["2026-10-29"], "tone": "check",
                                 "text": "missing 29 Oct"}]}
    assert build(view=gap)["data"]["capture"] == "GAP"
    unread = build(view=None)
    assert unread["data"]["capture"] == "GAP" and "not read" in unread["data"]["capture_reason"]


def test_the_board_serves_both_blocks_in_its_header(store):  # noqa: F811
    async def status_get():
        return GOOD

    async def collection():
        return VIEW
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                               aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=ai_down, ttl=10.0,
                               monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
                               rest=lambda now: {"collector": False}, collection=collection, ban=lambda: BAN,
                               quote_stale=lambda: 120.0)
    header = asyncio.run(board.get())["header"]
    assert set(header["readiness"]) == {"state", "count", "watch_count", "worst", "items"}     # old code: KeyError
    assert header["data"]["capture"] in ("OK", "DOWN", "GAP") and header["data"]["budget_seconds"] == 120.0
    assert [i["id"] for i in header["readiness"]["items"]] == ["kite", "ban", "cal", "data", "services", "jobs"]


def test_an_unwired_ban_list_or_view_is_said_never_fine(store):  # noqa: F811
    async def status_get():
        return GOOD
    board = ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                               aiad_cfg=lambda: ("http://ai:8766", "tok"), http_get=ai_down, ttl=10.0,
                               monotonic=lambda: 0.0, now=lambda: NOW, jobs=lambda now: {"health": "OK"},
                               rest=lambda now: {"collector": False})
    header = asyncio.run(board.get())["header"]
    ban = next(i for i in header["readiness"]["items"] if i["id"] == "ban")
    assert ban["level"] == "watch" and "not wired" in ban["words"]
    assert header["data"]["capture"] in ("GAP", "DOWN")


@pytest.mark.parametrize("now, until", [(datetime(2026, 10, 30, 0, 0, tzinfo=timezone.utc), "2026-10-30T06:00:00+05:30"),
                                        (datetime(2026, 10, 30, 0, 30, tzinfo=timezone.utc), "2026-10-31T06:00:00+05:30")])
def test_the_kite_token_works_until_the_next_0600_ist(now, until):
    from shared.contracts.kite_session import token_day, token_valid_until
    assert token_valid_until(now).isoformat() == until
    assert token_day(datetime(2026, 10, 5, 5, 59, tzinfo=shared.session.IST)) == "2026-10-04"
