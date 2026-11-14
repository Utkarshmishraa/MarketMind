"""T-3559: SENSEX50 is a BSE index. Kite's BFO instrument list (cached master instruments_BFO, Fri 13 Nov 2026) names
its futures and options' underlying "SENSEX50" (e.g. SENSEX5026DECFUT, lot 75); the spot index is "SNSX50" ("BSE INDEX
SNSX50", segment INDICES, token 286729, cached master instruments-BSE 8 Nov 2026).
Old code: SENSEX50 was missing from shared.contracts.kite_names INDEX_SPOT_NAMES, so is_index("SENSEX50") was False, an
expiring SENSEX50 contract was judged like a stock option after 15:30 on its expiry day (SEBI para 4.2.4: an expiring
index contract ceases trading at 15:30), its option exchange was NFO and its settlement segment STOCK_OPTION."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from collector import instruments as ins
from shared.contracts import kite_names as K

IST = ZoneInfo("Asia/Kolkata")
EXPIRY = date(2026, 12, 31)                  # SENSEX50 December monthly (instruments_BFO: SENSEX5026DECFUT 2026-12-31)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def test_sensex50_is_a_bse_index_in_every_alias_form():
    for name in ("SENSEX50", "SNSX50", "BSE:SENSEX50", "BSE:SNSX50", "sensex50 "):
        assert K.index_root(name) == "SENSEX50", name
    assert K.is_index("SENSEX50") and K.index_spot_name("SENSEX50") == "SNSX50"
    assert K.option_exchange("SENSEX50") == "BFO"


def test_an_expiring_sensex50_contract_is_judged_as_an_index(tmp_path):
    from collector.capture_pool import RawCapture
    now = at(EXPIRY, 15, 35)
    raw = RawCapture(tmp_path, extra_connections=1, per_connection=10, clock=lambda: now.timestamp())
    expiring = ins.Instrument("BFO:SENSEX5026DEC25000CE", 21, "BFO", "BFO-OPT", "SENSEX5026DEC25000CE", "SENSEX50",
                              "OPT", EXPIRY.isoformat(), 25000.0, "CE", 75, 0.05)
    later = ins.Instrument("BFO:SENSEX5027JAN25000CE", 22, "BFO", "BFO-OPT", "SENSEX5027JAN25000CE", "SENSEX50",
                           "OPT", "2027-01-28", 25000.0, "CE", 75, 0.05)
    raw.set_plan(now.date(), [expiring, later], [[expiring, later]])
    assert raw.unjudged_at(now.timestamp()) == {21}                     # ceased at 15:30; the next expiry still trades
    assert raw.unjudged_at(at(EXPIRY, 11, 0).timestamp()) == set()
