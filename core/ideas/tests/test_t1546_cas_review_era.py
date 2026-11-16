"""T-1546: the session era of the SEBI CAS review (circular HO/47/11/11(3)2025-MRD-POD2/I/23843/2026, 15 Oct 2026,
https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf, read 29 Oct 2026), in effect from 7 Dec 2026.

Expected values are written out from the circular (paras 4.2.1-4.2.6, 4.9.1, 6.1), never derived from the reader. Fixed
dates: Fri 4 Dec 2026 (last day of era NSE-CAS-2026-09), Mon 7 Dec and Tue 8 Dec 2026 (era NSE-CAS-2026-12). Every
test below fails on the schedule without the new era (4 Dec and 8 Dec would answer the same).
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

import shared.session as ms
from shared.contracts.option_contract import Contract
from shared.contracts.bar import Bar
from ideas.ideas.simulate import fo_close_at
from ideas.session import MarketSessionEngine

IST = ZoneInfo("Asia/Kolkata")
CORE = Path(__file__).resolve().parents[2]
REAL = CORE / "config" / "session_schedule.yaml"
OLD, NEW_MON, NEW_TUE = date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)
OLD_TUE = date(2026, 12, 1)                       # a Tuesday expiry in the old era
SEBI = "https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf"


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def test_the_era_changes_on_7_dec_2026_and_cites_the_sebi_circular():
    s = ms.load()
    assert s.era_of(OLD).id == "NSE-CAS-2026-09" and s.era_of(date(2026, 12, 6)).id == "NSE-CAS-2026-09"
    assert s.era_for(NEW_MON).id == "NSE-CAS-2026-12" == s.era_for(NEW_TUE).id
    assert s.status(NEW_MON).state == ms.OPEN and s.status(NEW_TUE).state == ms.OPEN
    raw = next(e for e in yaml.safe_load(REAL.read_text(encoding="utf-8"))["eras"] if e["id"] == "NSE-CAS-2026-12")
    assert SEBI in raw["sources"] and raw["valid_from"] == "2026-12-07" and raw["verified_on"] == "2026-11-14"
    assert raw["unvalidated"] and all("14 Nov 2026" in u for u in raw["unvalidated"])     # dated notes (T-3555)


@pytest.mark.parametrize("hhmm,old,new", [
    ((15, 14), "CLOSING", "LATE_SESSION"),          # old: index close 15:15; new: 15:30 (para 4.2.1)
    ((15, 15), "CLOSING_AUCTION", "LATE_SESSION"),
    ((15, 20), "CLOSING_AUCTION", "CLOSING"),
    ((15, 29), "CLOSING_AUCTION", "CLOSING"),
    ((15, 30), "CLOSING_AUCTION", "CLOSING_AUCTION"),
    ((15, 31), "CLOSING_AUCTION", "CLOSING_AUCTION"),
    ((15, 40), "POST_MARKET", "CLOSING_AUCTION"),   # old F&O close 15:40; new 15:45 (para 4.2.4 / 4.2.5)
    ((15, 44), "POST_MARKET", "CLOSING_AUCTION"),
    ((15, 45), "POST_MARKET", "POST_MARKET"),
])
def test_session_state_across_the_era_change(hhmm, old, new):
    engine = MarketSessionEngine()
    assert engine.current_session(at(OLD, *hhmm)).value == old
    assert engine.current_session(at(NEW_TUE, *hhmm)).value == new
    assert engine.current_session(at(NEW_MON, *hhmm)).value == new


def test_new_era_windows_from_the_circular():
    s = ms.load()
    d = NEW_TUE
    assert s.window(d, "CM_CAS") == (time(9, 15), time(15, 30))                 # CTS ends when the CAS starts
    # para 4.2.1; T-3555: NSE/CMTR/77355 sec. 2 adds order matching and trade confirmation 15:40-15:45
    assert s.window(d, "CM_CAS", "auction") == (time(15, 30), time(15, 45))
    phases = s.era_for(d).segments["CM_CAS"]["auction_phases"]
    assert phases == {"reference_price": (time(15, 30), time(15, 31)), "order_entry": (time(15, 31), time(15, 36)),
                      "limit_only": (time(15, 36), time(15, 40)), "random_close": (time(15, 38), time(15, 40)),
                      "matching": (time(15, 40), time(15, 45))}
    assert s.window(d, "CM_CAS", "postclose") == (time(15, 50), time(16, 0))    # para 4.2.6
    assert s.window(d, "CM_NONCAS") == (time(9, 15), time(15, 30))
    assert s.window(d, "FO") == (time(9, 15), time(15, 45)) and s.session_minutes(d, "FO") == 390
    assert s.window(d, "INDEX") == (time(9, 15), time(15, 30))
    assert s.trading_window(d) == (time(9, 15), time(15, 45)) and s.day_bar_end(d) == time(16, 0)
    assert s.last_bar_open(d, "INDEX") == time(15, 29) and s.last_bar_open(d, "FO") == time(15, 44)
    # the old era keeps its own times (replays of 4 Dec are unchanged)
    assert s.window(OLD, "CM_CAS", "auction") == (time(15, 15), time(15, 35)) and s.close_time(OLD, "FO") == time(15, 40)


def test_anchors_follow_the_era_last_entry_and_freeze():
    # risk.yaml last_new_entry_time_ist = INDEX.close; ops.conf freeze = CM_CAS.open-60m .. FO.close+5m
    assert ms.resolve_time("INDEX.close", OLD) == time(15, 15) and ms.resolve_time("INDEX.close", NEW_TUE) == time(15, 30)
    assert ms.resolve_time("FO.close", OLD) == time(15, 40) and ms.resolve_time("FO.close", NEW_TUE) == time(15, 45)
    assert ms.resolve_time("CM_CAS.close", NEW_TUE) == time(15, 30)
    s = ms.load()
    old = ms.hold_window(OLD, "CM_CAS.open-60m", "FO.close+5m", s)
    new = ms.hold_window(NEW_TUE, "CM_CAS.open-60m", "FO.close+5m", s)
    assert (old["start"], old["end"]) == ("08:15", "15:45") and (new["start"], new["end"]) == ("08:15", "15:50")
    assert ms.change_freeze(at(NEW_TUE, 15, 47), s, ("CM_CAS.open-60m", "FO.close+5m"))["held"] is True
    assert ms.change_freeze(at(OLD, 15, 47), s, ("CM_CAS.open-60m", "FO.close+5m"))["held"] is False


def test_ops_scripts_read_the_new_fo_close():
    spec = importlib.util.spec_from_file_location("mm_policy_t1546", CORE.parent / "scripts" / "mm_policy.py")
    policy = importlib.util.module_from_spec(spec)
    sys.modules["mm_policy_t1546"] = policy
    spec.loader.exec_module(policy)
    assert policy.fo_close(OLD) == time(15, 40) and policy.fo_close(NEW_TUE) == time(15, 45)


def test_expiring_index_contracts_stop_at_1530_on_expiry_day():
    s = ms.load()
    # para 4.2.4: expiring index contracts stop at 15:30 on their expiry day; others trade to 15:45
    assert s.contract_close_time(NEW_TUE, NEW_TUE, index=True) == time(15, 30)
    assert s.contract_close_time(NEW_TUE, date(2026, 12, 15), index=True) == time(15, 45)   # not expiring today
    assert s.contract_close_time(NEW_TUE, NEW_TUE, index=False) == time(15, 45)             # para 4.2.5: stocks
    assert s.contract_close_time(OLD_TUE, OLD_TUE, index=True) == time(15, 40)              # old era: no early stop
    assert s.contract_close_time(date(2026, 12, 5), NEW_TUE, index=True) is None             # Saturday: no session
    # the same-day expiry-week exit of an option idea (live lane and backtest) follows it
    assert fo_close_at(NEW_TUE, NEW_TUE, "NIFTY") == datetime(2026, 12, 8, 15, 30, tzinfo=IST)
    assert fo_close_at(NEW_TUE, NEW_TUE, "HINDZINC") == datetime(2026, 12, 8, 15, 45, tzinfo=IST)
    assert fo_close_at(OLD_TUE, OLD_TUE, "NIFTY") == datetime(2026, 12, 1, 15, 40, tzinfo=IST)
    assert fo_close_at(NEW_MON) == datetime(2026, 12, 7, 15, 45, tzinfo=IST)


def test_backtest_expiry_day_cut_stops_index_bars_at_1530():
    from backtest.core.engine import expiry_week_cut
    start, bars = datetime.combine(NEW_TUE, time(9, 15), IST), []
    while start < datetime.combine(NEW_TUE, time(15, 45), IST):
        bars.append(Bar(start, 10, 10.2, 9.8, 10, 10))
        start += timedelta(minutes=1)
    nifty = Contract("NIFTY26D0826000PE", 1, "NIFTY", NEW_TUE, 26000.0, "PE", 65)
    stock = Contract("HINDZINC26DEC500PE", 2, "HINDZINC", NEW_TUE, 500.0, "PE", 1225)
    assert expiry_week_cut(bars, nifty, NEW_TUE, 1)[0][-1].ts == datetime(2026, 12, 8, 15, 29, tzinfo=IST)
    assert expiry_week_cut(bars, stock, NEW_TUE, 1)[0][-1].ts == datetime(2026, 12, 8, 15, 44, tzinfo=IST)


def test_expiry_instant_is_1530_in_the_new_era():
    # para 4.2.4 (trading stops 15:30) and 4.9.1 (settlement on the VWAP of the last 30 minutes of CTS, ending 15:30)
    s = ms.load()
    assert s.index_option_expiry_instant(NEW_TUE) == time(15, 30)
    assert ms.option_expiry_at(NEW_TUE, index=True) == datetime(2026, 12, 8, 15, 30, tzinfo=IST)


def test_unconfirmed_values_are_shown_as_unvalidated():
    s = ms.load()
    health = s.health(at(NEW_TUE, 10, 0))
    # T-3555: only the pre-open rows NSE did not restate stay unvalidated (the close facts are NSE's own now)
    assert health["era"] == "NSE-CAS-2026-12" and any("preopen" in u for u in health["unvalidated"])
    assert not any("official_close_known_at" in u or "close_method" in u for u in health["unvalidated"])
    assert s.health(at(OLD, 10, 0))["unvalidated"] == []
    assert ms.era_json(s.era_of(NEW_TUE))["unvalidated"] == list(s.era_of(NEW_TUE).unvalidated)
