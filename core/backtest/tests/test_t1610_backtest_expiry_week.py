"""T-1610: the backtest labels an intraday option trade with the live lane's expiry rule. From E-4 (options.same_day_exit_due)
the trade's bars stop at the entry session's F&O close and its horizon is that one session; before, the 2-session
labelling horizon carried an expiry-week trade overnight into delivery margin (and the live lane, then, closed it
at once). Expiry 27 Oct 2026 (last Tuesday, Kite NFO list); 20 Oct is an NSE holiday."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core.engine import expiry_week_cut

OCT = Contract("HINDZINC26OCT500PE", 1, "HINDZINC", date(2026, 10, 27), 500.0, "PE", 1225)
NOV = Contract("HINDZINC26NOV500PE", 2, "HINDZINC", date(2026, 11, 23), 500.0, "PE", 1225)
WED_21, THU_22, MON_19 = date(2026, 10, 21), date(2026, 10, 22), date(2026, 10, 19)


def minutes(day: date) -> list[Bar]:
    at = datetime.combine(day, time(9, 15), IST)
    out = []
    while at < datetime.combine(day, time(15, 40), IST):
        out.append(Bar(at, 10, 10.2, 9.8, 10, 10))
        at += timedelta(minutes=1)
    return out


def test_an_e4_trade_ends_at_the_entry_session_fo_close():
    bars, cut = expiry_week_cut(minutes(WED_21) + minutes(THU_22), OCT, WED_21, 1)
    assert {b.session for b in bars} == {WED_21} and bars[-1].ts == datetime(2026, 10, 21, 15, 39, tzinfo=IST)
    assert cut == {"horizon_end": "2026-10-21", "horizon_complete": True, "horizon_sessions": 1}


def test_earlier_or_next_month_trades_keep_the_horizon():
    whole = minutes(MON_19) + minutes(WED_21)
    assert expiry_week_cut(whole, OCT, MON_19, 1) == (whole, {})          # E-5: may be carried into E-4
    assert expiry_week_cut(minutes(WED_21), NOV, WED_21, 1)[1] == {}     # next month: far from expiry
