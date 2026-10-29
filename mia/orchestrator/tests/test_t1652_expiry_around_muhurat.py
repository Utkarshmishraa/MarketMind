"""T-1652: F&O expiries around the Muhurat session of Sun 8 Nov 2026 follow NSE, and never land on a special session.

Primary sources (read 29 Oct 2026; expected dates written from them, never derived from the code):
  * NSE/FAOP/68747 (25 Jun 2025): NIFTY weekly = Tuesday of the week, monthlies (index and stock) = last Tuesday;
    "Dates may be subject to change on account of any holiday declared" (e.g. 25 Dec 2025 holiday -> 24 Dec).
  * NSE/FAOP/71777 (12 Dec 2025, config/market_calendar.json): Tue 10 Nov 2026 (Diwali Balipratipada) and Tue 24 Nov
    2026 (Guru Nanak Jayanti) are trading holidays; Muhurat on Sun 8 Nov 2026 (NSE/FAOP/76940: F&O 14:20-15:40).
  * NSE F&O bhavcopy of 28 Oct 2026 (nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_20261028_F_0000.csv.zip):
    NIFTY options expire 3, 9, 17, 23 Nov 2026; NIFTY/BANKNIFTY/FINNIFTY futures and RELIANCE monthlies on 23 Nov 2026.
    No contract expires on Sun 8 Nov.
  * Precedent: NSE F&O bhavcopies of 17 and 23 Oct 2025: the NIFTY weekly due Tue 21 Oct 2025 (Diwali Laxmi Pujan
    holiday, Muhurat session that evening) expired Mon 20 Oct 2025, not on the Muhurat session.
Before T-1652 the expiry walk counted a special session as an expiry day: an expiry due ON the Muhurat day stayed on it,
and an expiry whose previous weekday was also closed walked back onto it.
"""
from __future__ import annotations

from datetime import date

import market_schedule as ms
from replay_lab.backtest import engine
from signal_engine import validation

FRI, MUHURAT, MON, HOLIDAY_TUE = date(2026, 11, 6), date(2026, 11, 8), date(2026, 11, 9), date(2026, 11, 10)
MODEL = {"expiry_weekday": [{"from": "2000-01-01", "weekday": 3}, {"from": "2025-09-01", "weekday": 1}],
         "weekly_expiries": {"NIFTY": [{"from": "2019-02-11", "to": None}]}}


def test_november_2026_modelled_expiries_equal_the_nse_listed_contracts():
    holidays = ms.load().holidays
    nifty = [d for d in engine.modelled_expiries("NIFTY", date(2026, 10, 29), MODEL, holidays=holidays) if d.month == 11]
    assert nifty == [date(2026, 11, 3), MON, date(2026, 11, 17), date(2026, 11, 23)]
    stock = engine.modelled_expiries("RELIANCE", date(2026, 10, 29), MODEL, holidays=holidays)
    assert date(2026, 11, 23) in stock and date(2026, 11, 24) not in stock and MUHURAT not in stock
    assert validation.modelled_expiries("NIFTY", date(2026, 10, 29), MODEL, holidays=holidays) == \
        engine.modelled_expiries("NIFTY", date(2026, 10, 29), MODEL, holidays=holidays)


def test_an_expiry_never_lands_on_a_special_session():
    holidays = ms.load().holidays
    assert ms.expiry_day(HOLIDAY_TUE, holidays) == MON
    assert ms.expiry_day(MUHURAT, holidays) == FRI                     # old (previous_session inclusive): MUHURAT
    both_closed = {2026: set(holidays[2026]) | {"2026-11-09"}}         # hypothetical: Mon 9 Nov also a holiday
    assert ms.expiry_day(HOLIDAY_TUE, both_closed) == FRI              # old: MUHURAT (Sun 8 Nov)
    assert engine.previous_trading_day(HOLIDAY_TUE, both_closed) == FRI
    assert FRI in validation.modelled_expiries("NIFTY", date(2026, 11, 2), MODEL, holidays=both_closed)
    assert MUHURAT not in validation.modelled_expiries("NIFTY", date(2026, 11, 2), MODEL, holidays=both_closed)
    assert ms.previous_session(HOLIDAY_TUE, both_closed, inclusive=True) == MUHURAT   # a session still counts as one
