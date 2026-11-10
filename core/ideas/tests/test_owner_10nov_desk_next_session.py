"""Owner 10 Nov 2026 ("Desk page has now become empty, nothing shows"): off-session (an NSE holiday, a weekend, an
evening) the Desk's Watch band shows the NEXT session's backtested list with each pick's CE or PE setup, its trigger
level, its grade and "Waits for Wed 11 Nov open", and the NIFTY / BANKNIFTY levels of the last session.

Old code: the band kept only a list for the session in hand (session_today), so on the holiday of Tue 10 Nov 2026 the
12 picks for Wed were dropped, and the index levels were those of the session BEFORE Mon 9 Nov. SIMULATED picks,
fixed instants, the real session calendar (Tue 10 Nov 2026 is a holiday)."""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from ideas import desk_view, desk_view_router
from ideas import tomorrow_watchlist_read as twr
from ideas.tests.test_t3266_desk_view import monitor_result

IST = shared.session.IST
HOLIDAY = datetime(2026, 11, 10, 9, 7, tzinfo=IST)
LIVE = {"state": "WAITING", "session_today": False, "target_session": "2026-11-11", "picks": {
    "PNB": {"state": "WAITING", "call": "CE, bullish", "grade": "Past-data tested", "note": "Waits for Wed 11 Nov to open",
            "triggers": [{"level": 132.48, "state": "not reached yet", "side": "CE"}]},
    "JUBLFOOD": {"state": "WAITING", "call": "PE, bearish", "grade": "On paper", "note": "Waits for Wed 11 Nov to open",
                 "triggers": [{"level": 427.2, "state": "not reached yet", "side": "PE"}]}}}
WATCH = {"levels": {"NIFTY": (25131.85, 24985.3), "BANKNIFTY": (59244.05, 58791.35)}, "session": "2026-11-11",
         "off_session": True, "live": LIVE}


def test_on_a_holiday_the_watch_band_is_the_next_sessions_list_with_its_setups():
    body = desk_view.build(monitor_result(), {"version": "m1"}, None, None, WATCH)
    rows = {r["key"]: r for r in body["rows"] if r["band"] == "watch"}
    pnb, jubl = rows["pick:PNB"], rows["pick:JUBLFOOD"]
    assert pnb["status"] == jubl["status"] == "Waits for Wed 11 Nov open"
    assert pnb["numbers"] == [{"name": "CE above", "value": "132.48"}, {"name": "Grade", "value": "Past-data tested"}]
    assert jubl["numbers"] == [{"name": "PE below", "value": "427.20"}, {"name": "Grade", "value": "On paper"}]
    nifty = rows["level:NIFTY"]
    assert nifty["status"] == "Waits for Wed 11 Nov open"
    assert nifty["numbers"] == [{"name": "CE above", "value": "25,131.85"}, {"name": "PE below", "value": "24,985.30"}]
    assert "level:BANKNIFTY" in rows


def test_off_session_the_levels_are_the_last_sessions_high_and_low():
    assert desk_view_router.watch_day(HOLIDAY) == (date(2026, 11, 11), True)          # holiday: Wed, from Mon's bar
    assert desk_view_router.watch_day(datetime(2026, 11, 9, 18, 0, tzinfo=IST)) == (date(2026, 11, 11), True)  # evening
    assert desk_view_router.watch_day(datetime(2026, 11, 11, 6, 0, tzinfo=IST)) == (date(2026, 11, 11), True)  # early
    assert desk_view_router.watch_day(datetime(2026, 11, 11, 10, 0, tzinfo=IST)) == (date(2026, 11, 11), False)
    assert shared.session.previous_session(date(2026, 11, 11)) == date(2026, 11, 9)


def test_a_pick_carries_its_side_per_level_and_its_grade():
    body = {"target_session": "2026-11-11", "built_from": "2026-11-09"}
    pick = {"symbol": "PNB", "daily_key": "PNB", "close": 132.17,
            "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 132.48,
                       "evidence": {"stage": "BACKTESTED"}}]}
    live = twr.live_pick(pick, body, twr.live_phase("2026-11-11", HOLIDAY), [], None, {})
    assert live["state"] == twr.WAITING and live["grade"] == "Past-data tested"
    assert live["triggers"] == [{"level": 132.48, "state": "not reached yet", "side": "CE"}]
