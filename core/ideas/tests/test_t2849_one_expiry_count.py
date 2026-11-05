"""T-2849 (live 5 Nov 2026, UI review): for one expiry the Trades card said "12 sessions left" (option_facts.time_facts
carry.sessions_left: today not counted) while System said "13 trading days counting today and the expiry day"
(header_facts.calendar_detail: its own count from the day before today). Both now read the ONE count,
shared.session.trading_sessions_to_expiry (decision D-22: today not counted, the expiry day counted), and say so
(shared.session.SESSIONS_TO_EXPIRY_BASIS on the Trades block, the same words on System). Fixed clock, the repository's
session calendar.

Fails on the old code: System said 13 against the Trades card's 12."""
from __future__ import annotations

from datetime import date, datetime, timezone

import shared.session
from ideas import header_facts as hf
from shared.contracts import option_facts

NOW = datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc)   # Thu 5 Nov 2026 14:30 IST, a session day
TODAY = date(2026, 11, 5)
EXPIRY = date(2026, 11, 24)                              # the NIFTY monthly the live review read


def test_trades_and_system_show_one_count_for_one_expiry():
    schedule = shared.session.load()
    cfg = {**option_facts.load_config(), "holidays": schedule.closed_days()}
    carry = option_facts.time_facts(expiry=EXPIRY, now=NOW, cfg=cfg, product="NRML", schedule=schedule)["carry"]
    contracts = {"symbols": {"NIFTY": {"symbol": "NIFTY", "state": "FRESH", "nearest_expiry": EXPIRY.isoformat(),
                                       "expiries": [EXPIRY.isoformat()]}}}
    lines = hf.calendar_detail(TODAY, schedule, contracts, None, {})["lines"]
    count = shared.session.trading_sessions_to_expiry(TODAY, EXPIRY, schedule=schedule, holidays=schedule.closed_days())
    assert carry["sessions_left"] == count
    assert carry["sessions_left_basis"] == shared.session.SESSIONS_TO_EXPIRY_BASIS
    nifty = next(line for line in lines if line.startswith("NIFTY "))
    assert f" · {count} trading sessions left after today (expiry day counted)" in nifty


def test_the_count_leaves_today_out_and_counts_the_expiry_day():
    schedule = shared.session.load()
    # Fri 30 Oct 2026 -> Tue 3 Nov 2026: Mon 2 and Tue 3 are left after today (D-22)
    assert shared.session.trading_sessions_to_expiry(date(2026, 10, 30), date(2026, 11, 3), schedule=schedule,
                                                     holidays=schedule.closed_days()) == 2
    assert shared.session.trading_sessions_to_expiry(date(2026, 11, 3), date(2026, 11, 3), schedule=schedule) == 0
