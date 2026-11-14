"""T-3555: from 7 Dec 2026 the collector judges BSE (BFO) contracts inside the new BSE session (continuous to 15:45,
SEBI circular HO/47/11/11(3)2025-MRD-POD2/I/23843/2026 of 15 Oct 2026 para 4.2.4 / 4.2.5), and an EXPIRING BSE index
contract stops being judged at 15:30 on its expiry day (para 4.2.4: it ceases trading then).
Old code: no BSE era from 7 Dec 2026, so every BFO contract stayed unjudged all day (bse_fo_in_session None)."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from collector import instruments as ins

IST = ZoneInfo("Asia/Kolkata")
THU = date(2026, 12, 10)                     # a SENSEX expiry day in the new era (BSE 2026 holiday list: open)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def _pool(tmp_path, now: datetime):
    from collector.capture_pool import RawCapture
    raw = RawCapture(tmp_path, extra_connections=1, per_connection=10, clock=lambda: now.timestamp())
    expiring = ins.Instrument("BFO:SENSEX26D1080000CE", 11, "BFO", "BFO-OPT", "SENSEX26D1080000CE", "SENSEX", "OPT",
                              THU.isoformat(), 80000.0, "CE", 20, 0.05)
    later = ins.Instrument("BFO:SENSEX26D1780000CE", 12, "BFO", "BFO-OPT", "SENSEX26D1780000CE", "SENSEX", "OPT",
                           "2026-12-17", 80000.0, "CE", 20, 0.05)
    nfo = ins.Instrument("NFO:NIFTY26D1526000CE", 1, "NFO", "NFO-OPT", "NIFTY26D1526000CE", "NIFTY", "OPT",
                         "2026-12-15", 26000.0, "CE", 65, 0.05)
    raw.set_plan(now.date(), [nfo, expiring, later], [[nfo, expiring, later]])
    return raw


def test_bse_contracts_are_judged_in_the_december_session(tmp_path):
    pool = _pool(tmp_path, at(THU, 11, 0))
    assert pool.unjudged == {11, 12}
    assert pool.unjudged_at(at(THU, 11, 0).timestamp()) == set()             # judged: BSE era BSE-FO-CAS-2026-12
    assert pool.unjudged_at(at(THU, 15, 29).timestamp()) == set()


def test_an_expiring_bse_index_contract_is_not_judged_after_1530(tmp_path):
    pool = _pool(tmp_path, at(THU, 15, 35))
    assert pool.unjudged_at(at(THU, 15, 35).timestamp()) == {11}             # expired at 15:30; the next expiry trades
    assert pool.unjudged_at(at(THU, 15, 45).timestamp()) == {11, 12}         # segment closed (continuous to 15:45)
    # the day before its expiry the same contract trades to 15:45
    assert pool.unjudged_at(at(date(2026, 12, 9), 15, 35).timestamp()) == set()
