"""T-3543: the collector judges a BSE (BFO) contract quiet only inside a verified BSE derivatives session
(shared.session.bse_fo_in_session; BSE notices 20260801-2 / 20260803-36: continuous 09:15-15:40 from 3 Aug 2026).
Old code: a BSE contract was never judged quiet (RawCapture passed every BFO token as unjudged at all times)."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from collector import instruments as ins
from collector.raw_capture import CaptureHealth

IST = ZoneInfo("Asia/Kolkata")
SEP, LATE = date(2026, 11, 16), date(2026, 12, 8)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def _pool(tmp_path, now: datetime):
    from collector.capture_pool import RawCapture
    raw = RawCapture(tmp_path, extra_connections=1, per_connection=10, clock=lambda: now.timestamp())
    nfo = ins.Instrument("NFO:NIFTY26NOV24000CE", 1, "NFO", "NFO-OPT", "NIFTY26NOV24000CE", "NIFTY", "OPT",
                         "2026-11-17", 24000.0, "CE", 75, 0.05)
    bfo = ins.Instrument("BFO:SENSEX26NOV80000CE", 2, "BFO", "BFO-OPT", "SENSEX26NOV80000CE", "SENSEX", "OPT",
                         "2026-11-19", 80000.0, "CE", 20, 0.05)
    raw.set_plan(now.date(), [nfo, bfo], [[nfo, bfo]])
    return raw


def test_the_collector_judges_bse_contracts_only_inside_the_bse_session(tmp_path):
    inside = _pool(tmp_path / "a", at(SEP, 11, 0))
    assert inside.unjudged == {2}
    assert inside.unjudged_at(at(SEP, 11, 0).timestamp()) == set()           # judged like an NSE contract
    assert inside.unjudged_at(at(SEP, 15, 42).timestamp()) == {2}            # after the BSE close
    assert inside.unjudged_at(at(date(2027, 1, 4), 11, 0).timestamp()) == {2}   # no known BSE session (2027)
    health = CaptureHealth(clock=lambda: 0, in_session=lambda _e: True, silent_after_s=60)
    now = at(SEP, 11, 0).timestamp()
    view = health.view(now, expected=2, subscribed={1, 2}, connections=[{"state": "connected"}], spool={},
                       since=None, unjudged=inside.unjudged_at(now))
    assert view["instruments"]["silent"] == 2                                # a silent BSE contract now counts
