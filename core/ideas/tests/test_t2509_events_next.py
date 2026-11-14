"""T-2509 F6: the premarket plan's calendar.events_next {session, items}: after the close, at weekends and on holidays
the next trading session's events, from shared.session (never a hard-coded weekday); null while the market can move.

Old code: calendar had events_today only, so the Dashboard's "Next session" group said "the plan lists today's events
only". The real session schedule and holiday list; SIMULATED events; fixed clocks."""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from ideas import premarket_plan as pp
from shared.contracts import option_facts

IST = shared.session.IST
EVENTS = [{"date": date(2026, 10, 30), "kind": "RESULTS", "label": "SIMULATED Friday result", "symbols": ["X"]},
          {"date": date(2026, 11, 2), "kind": "RBI", "label": "SIMULATED Monday event", "symbols": []}]


def test_friday_evening_and_the_weekend_show_monday():
    holidays = option_facts.holidays()
    for now in (datetime(2026, 10, 30, 16, 30, tzinfo=IST), datetime(2026, 10, 31, 11, 0, tzinfo=IST),
                datetime(2026, 11, 1, 21, 0, tzinfo=IST)):
        nxt = pp.next_session_after_close(now, holidays)
        assert nxt == date(2026, 11, 2), now
        cal = pp.calendar_block(now.date(), EVENTS, [], None, holidays, None, nxt)
        assert cal["events_next"] == {"session": "2026-11-02", "items": [
            {"kind": "RBI", "label": "SIMULATED Monday event", "symbols": [], "source": "config/event_calendar.yaml",
             "source_url": None}], "reason": None}


def test_in_session_there_is_no_next_session_block():
    holidays = option_facts.holidays()
    now = datetime(2026, 10, 30, 11, 0, tzinfo=IST)
    assert pp.next_session_after_close(now, holidays) is None
    cal = pp.calendar_block(now.date(), EVENTS, [], None, holidays)
    assert cal["events_next"] is None and cal["events_today"][0]["label"] == "SIMULATED Friday result"


def test_an_unreadable_calendar_gives_no_invented_date():
    assert pp.next_session_after_close(datetime(2026, 10, 30, 16, 30, tzinfo=IST), None) is None


def test_the_next_listed_event_is_one_structured_field():
    """Dashboard 14 Nov: the Next event tile said 'None listed' while the Events card's words named the next expiry;
    both now read calendar.next_listed (the first listed event after today; a holiday is not an event)."""
    holidays = option_facts.holidays()
    now = datetime(2026, 10, 31, 11, 0, tzinfo=IST)
    cal = pp.calendar_block(now.date(), EVENTS, [], None, holidays, None, date(2026, 11, 2))
    assert cal["next_listed"] == {"date": "2026-11-02", "kind": "RBI", "label": "SIMULATED Monday event", "symbols": [],
                                  "source": "config/event_calendar.yaml"}
    only_holiday = [{"date": date(2026, 11, 10), "kind": "HOLIDAY", "label": "SIMULATED holiday", "symbols": []}]
    assert pp.calendar_block(now.date(), only_holiday, [], None, holidays)["next_listed"] is None
