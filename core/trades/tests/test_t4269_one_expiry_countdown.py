"""T-4269 (live review 20 Nov 2026, 04:05 IST, before the open): one NIFTY expiry on Mon 23 Nov (Tue 24 Nov is an exchange
holiday) showed "Expires in 1 session" on the Trades card and "Expires in 2 sessions" in Strategies. Root cause: the
Trades card counted from the calendar date of the clock, Strategies from ``session_of`` (the LAST session day until the
pre-open begins, so Thursday). Both now count from the ONE ``shared.session.countdown_day`` (today not counted, the
expiry day counted). Fixed clock, the repository's session calendar; no network.

Fails on the old code: at 04:05 IST on Fri 20 Nov the Strategies line said 2 against the Trades card's 1."""
from __future__ import annotations

from datetime import date, datetime

import pytest

import shared.session
from shared.contracts import option_facts
from trades.strategies import forward_of

IST = shared.session.IST
EXPIRY = date(2026, 11, 23)
LEG = {"instrument_type": "OPTION", "option_right": "CE", "strike": 25400.0, "expiry": EXPIRY.isoformat(),
       "underlying": "NIFTY", "transaction_side": "BUY"}


def _trades_card(now: datetime) -> int:
    schedule = shared.session.load()
    cfg = {**option_facts.load_config(), "holidays": schedule.closed_days()}
    return option_facts.time_facts(expiry=EXPIRY, now=now, cfg=cfg, product="NRML", schedule=schedule)["dte_trading"]


def _strategies_sessions(now: datetime) -> int:
    out = forward_of({"status": "ENTERED", "underlying": "NIFTY"}, [LEG], now)
    return next(i["sessions"] for i in out["items"] if i["kind"] == "EXPIRY")


@pytest.mark.parametrize("now,expected", [
    (datetime(2026, 11, 19, 11, 0, tzinfo=IST), 2),    # Thu in session: Fri and Mon are left
    (datetime(2026, 11, 20, 4, 5, tzinfo=IST), 1),     # Fri before the pre-open (the review's hour): Mon is left
    (datetime(2026, 11, 20, 11, 0, tzinfo=IST), 1),    # Fri in session: the same number once the market has opened
    (datetime(2026, 11, 20, 16, 30, tzinfo=IST), 1),   # Fri after the close
    (datetime(2026, 11, 21, 11, 0, tzinfo=IST), 1),    # Sat: no session today, Mon is day 1
])
def test_trades_and_strategies_count_one_expiry_the_same(now, expected):
    assert _trades_card(now) == expected
    assert _strategies_sessions(now) == expected
    assert shared.session.sessions_left(now, EXPIRY) == expected


def test_the_expiry_day_itself_and_a_later_day_count_zero():
    assert shared.session.sessions_left(datetime(2026, 11, 23, 4, 5, tzinfo=IST), EXPIRY) == 0
    assert shared.session.sessions_left(datetime(2026, 11, 24, 11, 0, tzinfo=IST), EXPIRY) == 0


def test_the_countdown_day_is_the_ist_date_of_the_clock_from_midnight():
    from datetime import timezone
    assert shared.session.countdown_day(datetime(2026, 11, 19, 22, 40, tzinfo=timezone.utc)) == date(2026, 11, 20)   # 04:10 IST
    assert shared.session.countdown_day(datetime(2026, 11, 20, 4, 5, tzinfo=IST)) == date(2026, 11, 20)
