"""T-3773 (owner roadmap phase 1): the silence card. When nothing on the Ideas page can be taken now, the Desk build says
'Nothing qualifies right now' with its as-of time and names what would change it (the scanner's nearest levels, the
checks the ideas on watch wait for, the session's next open or close).

Old behaviour: no such card; the empty Act now band read 'Nothing to act on now.' and named nothing. Fixed SIMULATED
monitor bodies (test_t3266_desk_view), a fixed clock, the real session calendar; no Kite."""
from __future__ import annotations

import re
from datetime import date, datetime

import shared.session
from ideas import desk_view, desk_view_silence as ds
from ideas.tests.test_t3266_desk_view import idea, monitor_result, strings
from shared.session import IST

CODE = re.compile(r"\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")
TRADE_VERBS = re.compile(r"\b(buy|sell|take|enter|short)\b", re.I)
SCANNER = {"at": "2026-11-09T10:35:00+05:30", "scanned": 180, "shortlist": [
    {"symbol": "TCS", "side": "PE", "level": 3350.0, "distance_pct": 1.8},
    {"symbol": "INFY", "side": "CE", "level": 1512.5, "distance_pct": 0.6},
    {"symbol": "SBIN", "side": "CE", "level": 800.0, "distance_pct": 0.0},   # already at its level: not named
    {"symbol": "HAL", "side": "CE", "level": 4900.0, "distance_pct": 2.9}]}
CLOCK = {"state": "open", "at": "2026-11-09T15:30:00+05:30", "text": "Market closes at 15:30"}


def quiet_result():
    """Every queue idea on watch: nothing can be taken now."""
    items = [idea("W1", "INFY", "10:30", action="WATCH"), idea("W2", "TCS", "10:20", action="WATCH")]
    return monitor_result(queue={"items": items, "blocked": [], "hard_to_exit": [], "held": [], "notices": [],
                                 "watch": [], "why_none": {}}, alerts=[], waiting=[])


def test_nothing_takeable_says_so_with_its_time_and_what_would_change_it():
    body = desk_view.build(quiet_result(), {"version": "m1"}, watch={"scanner": SCANNER, "clock": CLOCK})
    assert not any(r["band"] == "act" for r in body["rows"])
    card = body["silence"]
    assert card["title"] == "Nothing qualifies right now" and card["as_of"] == "2026-11-09T05:00:00+00:00"
    kinds = [c["kind"] for c in card["changes"]]
    assert kinds == ["price", "price", "check", "check", "time"]
    # the nearest level first, never one already reached, in price terms with the side it is crossed on
    assert card["changes"][0]["text"] == "INFY above 1,512.50 reaches its level (0.6% away)"
    assert card["changes"][1]["text"] == "TCS below 3,350.00 reaches its level (1.8% away)"
    assert all("SBIN" not in c["text"] for c in card["changes"])
    # each idea on watch with the one check it waits for, in plain words (no code, no ticket number)
    assert card["changes"][2]["text"].startswith("INFY NOV 25300 CE")
    assert "waiting for the backtest" in card["changes"][2]["text"]
    assert card["changes"][4]["text"] == "Market closes at 15:30"
    words = list(strings(card))
    assert not any(CODE.search(w) for w in words)
    assert not any(TRADE_VERBS.search(c["text"]) for c in card["changes"])   # never recommends a trade


def test_the_card_never_recommends_a_trade():
    card = ds.silence([], {"ideas": {"state": "ok"}}, "2026-11-09T05:00:00+00:00", SCANNER, CLOCK)
    assert card and not any(TRADE_VERBS.search(c["text"]) for c in card["changes"])
    assert "Not a recommendation" in card["basis"]


def test_a_takeable_idea_or_an_unread_idea_part_has_no_silence_card():
    assert desk_view.build(monitor_result(), {"version": "m1"}, watch={"scanner": SCANNER, "clock": CLOCK})["silence"] is None
    take = [{"band": "act", "part": "take", "kind": "idea"}]
    assert ds.silence(take, {"ideas": {"state": "ok"}}, "2026-11-09T05:00:00+00:00") is None
    assert ds.silence([], {"ideas": {"state": "error", "reason": "x"}}, "2026-11-09T05:00:00+00:00") is None
    assert ds.silence([], {"ideas": {"state": "ok"}}, None) is None   # no as-of time: never claimed
    failed = desk_view.build(None, error="the ideas service did not answer", watch={"scanner": SCANNER, "clock": CLOCK})
    assert failed["silence"] is None


def test_a_sent_alert_still_running_does_not_hide_the_card():
    running = [{"band": "act", "part": "running", "kind": "idea"}]
    assert ds.silence(running, {"ideas": {"state": "ok"}}, "2026-11-09T05:00:00+00:00")["title"] == ds.TITLE


def test_nothing_near_enough_is_said_never_an_empty_card():
    card = ds.silence([], {"ideas": {"state": "ok"}}, "2026-11-09T05:00:00+00:00")
    assert card["changes"] == [] and card["none_named"]


def test_market_clock_reads_the_one_session_owner():
    sched = shared.session.load()
    day = date(2026, 11, 18)   # Wed, a trading day: the times are the calendar's F&O continuous session, never typed here
    opens, closes = sched.open_time(day, "FO"), sched.close_time(day, "FO")
    wed = lambda hm: datetime(2026, 11, 18, *hm, tzinfo=IST)   # noqa: E731
    assert ds.market_clock(wed((7, 0)))["text"] == f"Market opens at {opens:%H:%M} today"
    assert ds.market_clock(wed((12, 0)))["text"] == f"Market closes at {closes:%H:%M}"
    after = ds.market_clock(wed((18, 30)))
    thu = sched.open_time(date(2026, 11, 19), "FO")
    assert after["state"] == "closed" and after["text"] == f"Market opens at {thu:%H:%M} on Thu 19 Nov"
    sat = ds.market_clock(datetime(2026, 11, 21, 11, 0, tzinfo=IST))
    assert sat["text"] == f"Market opens at {sched.open_time(date(2026, 11, 23), 'FO'):%H:%M} on Mon 23 Nov"
