"""T-3555: the 7 Dec 2026 schedule from the primary circulars (all read 14 Nov 2026), never derived from the reader:
  NSE/CMTR/77355 (6 Nov 2026) sec. 2: CAS 15:30-15:40 order entry, matching and trade confirmation 15:40-15:45,
    post-close 15:50-16:00 (https://nsearchives.nseindia.com/content/circulars/CMTR77355.zip);
  NSE/FAOP/77356 (6 Nov 2026) sec. 1: pre-open 09:00-09:10, normal market 09:15-15:45, expiring index contracts to 15:30,
    trade modification 16:15; sec. 4: daily close VWAP 15:15-15:45; sec. 5.1: index final settlement on the
    constituents' VWAP 15:00-15:30 (https://nsearchives.nseindia.com/content/circulars/FAOP77356.zip);
  SEBI HO/47/11/11(3)2025-MRD-POD2/I/23843/2026 (15 Oct 2026, to all recognised stock exchanges) para 4.2.4 / 4.2.5 /
    4.9.1 / 6.1 for BSE, whose notices 20261016-14 / 20261016-23 only enclose it.
Fixed dates: Fri 4 Dec 2026 (old eras), Tue 8 Dec and Thu 10 Dec 2026 (new eras). Old code: the NSE era left the official
close at a 15:50 bound and the F&O close method unknown; no BSE era and no BSE settlement row existed after 6 Dec 2026.
"""
from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import shared.session as ms
from shared.contracts import fo_settlement as fs

IST = ZoneInfo("Asia/Kolkata")
OLD, NEW, BSE_EXPIRY = date(2026, 12, 4), date(2026, 12, 8), date(2026, 12, 10)
NEW_BASIS = "INDEX_FROM_CONSTITUENT_VWAP_LAST_30_MIN_CTS"


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def test_nse_close_facts_follow_the_6_nov_circulars():
    s = ms.load()
    assert s.official_close_known_at(NEW, "CM_CAS") == time(15, 45)          # CMTR/77355: matching ends 15:45
    assert s.official_close_known_at(NEW, "INDEX") == time(15, 45)
    assert s.window(NEW, "INDEX", "frozen") == (time(15, 30), time(15, 45))
    assert s.official_close_known_at(NEW, "FO") == time(15, 45)              # FAOP/77356 sec. 4
    assert s.era_of(NEW).segments["FO"]["close_method"] == "VWAP_15:15-15:45"
    assert s.window(NEW, "FO", "preopen") == (time(9, 0), time(9, 10))
    assert s.era_of(NEW).segments["FO"]["trade_modification_end"] == time(16, 15)
    # the old era keeps its own close facts
    assert s.official_close_known_at(OLD, "CM_CAS") == time(15, 35) and s.official_close_known_at(OLD, "FO") == time(15, 40)


def test_bse_era_from_7_dec_2026():
    s = ms.load()
    assert s.bse_problems == ()
    era = s.bse_fo_era(NEW)
    assert era.id == "BSE-FO-CAS-2026-12" and s.bse_fo_era(OLD).id == "BSE-FO-CAS-2026-09"
    assert "https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf" in era.sources
    assert era.unvalidated                                                  # carried rows are labelled
    assert s.bse_fo_window(NEW) == (time(9, 15), time(15, 45)) and s.bse_fo_window(OLD) == (time(9, 15), time(15, 40))
    assert ms.bse_fo_in_session(at(NEW, 15, 44)) is True and ms.bse_fo_in_session(at(OLD, 15, 44)) is False
    assert ms.bse_fo_in_session(at(date(2027, 1, 4), 11, 0)) is None         # no verified BSE 2027 holiday list


def test_an_expiring_bse_index_contract_stops_at_1530():
    assert ms.bse_fo_contract_trading(at(BSE_EXPIRY, 15, 29), BSE_EXPIRY, index=True) is True
    assert ms.bse_fo_contract_trading(at(BSE_EXPIRY, 15, 30), BSE_EXPIRY, index=True) is False
    assert ms.bse_fo_contract_trading(at(BSE_EXPIRY, 15, 30), date(2026, 12, 17), index=True) is True
    assert ms.bse_fo_contract_trading(at(BSE_EXPIRY, 15, 30), BSE_EXPIRY, index=False) is True   # stock: to 15:45
    # old era: no early stop for an expiring contract (continuous to 15:40)
    assert ms.bse_fo_contract_trading(at(date(2026, 12, 3), 15, 35), date(2026, 12, 3), index=True) is True
    assert ms.bse_fo_contract_trading(at(date(2027, 1, 7), 11, 0), date(2027, 1, 7), index=True) is None


def test_index_final_settlement_is_dated_for_both_exchanges():
    assert fs.index_final_settlement(date(2026, 12, 6), "BSE") == fs.INDEX_CLOSE   # T-3467: SEBI ch. 5 cl. 1.1.9
    assert fs.index_final_settlement(date(2026, 12, 7), "BSE") == NEW_BASIS
    assert fs.index_final_settlement(date(2026, 12, 7), "NSE") == NEW_BASIS
    assert fs.index_final_settlement(date(2026, 12, 4), "NSE") == fs.INDEX_CLOSE
