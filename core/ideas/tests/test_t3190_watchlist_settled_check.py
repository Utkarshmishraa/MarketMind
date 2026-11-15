"""T-3190: the watchlist read says whether the morning rebuild put the coming session's list on the settled closes.
SETTLED once ``ideas.tomorrow_watchlist morning`` marked it; WAITING before the list's session opens; MISSED once that
session opened without it (the picks rest on the first closes); none for the in-session provisional list. SIMULATED list
bodies, fixed clock (shared.session: Thu 5 Nov 2026 opens 09:15 IST). Fails on the old code: the view had no ``closes``."""
from __future__ import annotations

from datetime import datetime

from ideas import tomorrow_watchlist_read as twr
from ideas.clock import IST


def _body(**extra):
    return {"target_session": "2026-11-05", "built_from": "2026-11-04", "built_at": "2026-11-04T16:20:00+05:30",
            "picks": [{"symbol": "S0", "daily_key": "S0", "reasons": ["r"],
                       "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 10.0,
                                  "words": "option buy (CE) on a break above 10.00"}]}], **extra}


def _closes(body, at):
    return twr.view({"body": body, "fired": None}, None, None, at)["closes"]


def test_a_list_rebuilt_from_the_settled_closes_says_so():
    assert _closes(_body(closes_settled=True), datetime(2026, 11, 5, 8, 0, tzinfo=IST))["state"] == "SETTLED"
    assert _closes(_body(closes_settled=True), datetime(2026, 11, 5, 10, 0, tzinfo=IST))["state"] == "SETTLED"


def test_before_the_open_an_unsettled_list_is_waiting_and_after_it_the_rebuild_was_missed():
    assert _closes(_body(), datetime(2026, 11, 4, 18, 0, tzinfo=IST))["state"] == "WAITING"
    assert _closes(_body(), datetime(2026, 11, 5, 9, 14, tzinfo=IST))["state"] == "WAITING"
    missed = _closes(_body(), datetime(2026, 11, 5, 9, 15, tzinfo=IST))
    assert missed["state"] == "MISSED" and "first closes" in missed["text"]


def test_the_provisional_list_is_not_judged():
    provisional = {"body": {**_body(), "target_session": "2026-11-06", "data_to": "2026-11-05T15:00:00+05:30"}}
    out = twr.view({"body": _body(), "fired": None}, None, None, datetime(2026, 11, 5, 15, 5, tzinfo=IST),
                   provisional=provisional)
    assert out["provisional"] and out["closes"] is None


def test_an_unverified_calendar_is_said_never_guessed():
    assert twr.closes_check(_body(), None, datetime(2026, 11, 5, 10, 0, tzinfo=IST))["state"] == "UNVERIFIED"
