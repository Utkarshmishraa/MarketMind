"""T-4163 (live 19 Nov 2026, 09:25 IST, Home and Ideas): six of the nine index moods (the indices the market context
does not warm) read 'Read at 09:00-09:04, stale' from the open until the first read point at 09:30, and the overnight
cue never counted: before the open it said it 'counts only in the first hour', from the open that the estimate 'is now
of the next open ... not counted'.

Causes: (1) the chain read kept from before the open (the last close's) was served as this session's positioning for
those indices until 09:30, flagged stale, which made the whole mood stale; (2) market-data serves one GIFT NIFTY
estimate, and from today's open it is of the next session, so today's estimate vanished exactly when its window opened.

Fixed clock, mocked sources (the mood service's own test doubles), a real session calendar. Both tests fail on the old
code."""
from __future__ import annotations

import asyncio
from datetime import datetime

from ideas import clock as clk
from ideas import market_context as mc
from ideas.clock import IST
from ideas.mood import record as rec
from ideas.mood import recorder
from ideas.mood import service as ms
from ideas.tests.test_mood_service import FakeInputs, nifty_chain

DAY = (2026, 11, 17)   # a Tuesday session


def at(hh: int, mm: int) -> datetime:
    return datetime(*DAY, hh, mm, tzinfo=IST)


class Inputs(FakeInputs):
    """Every index has a chain; the GIFT NIFTY estimate is whatever the test sets (market-data's one estimate)."""

    def __init__(self):
        super().__init__("2026-11-16T15:29:00+05:30")
        self.gift = {"status": "OK", "implied_gap_pct": 0.42, "implied_open": 25115.0, "target_session": "2026-11-17"}

    async def option_context(self, root, fresh=False):
        self.chain_reads.append(root)
        analytics, chain = nifty_chain(self.stamp)
        return mc.build_context(root, analytics, chain, {"previous_close": 25000.0}, None, None, mc.load_config(), clk.now()), chain

    async def indices(self):
        return {**await super().indices(), "gift_nifty": dict(self.gift)}


def _service(tmp_path) -> ms.MoodService:
    return ms.MoodService(Inputs(), store=rec.MoodStore(tmp_path / "mood.sqlite3"),
                          history=rec.MoodStore(tmp_path / "none" / "h.sqlite3", read_only=True))


def _mood(svc: ms.MoodService, when: datetime, root: str) -> dict:
    svc._cache.clear()
    with clk.use(clk.ManualClock(when)):
        return asyncio.run(svc.index_mood(root))


def _part(mood: dict, key: str) -> dict:
    return next(p for p in mood["parts"] if p["key"] == key)


def test_between_the_open_and_the_first_read_point_an_index_is_not_stale_on_the_last_closes_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = _service(tmp_path)
    before = _mood(svc, at(9, 2), "FINNIFTY")   # before the open: the last close's chain, read once
    assert svc.inputs.chain_reads == ["FINNIFTY"] and _part(before, "positioning")["status"] == "OK"
    for minute in (16, 25, 29):
        mood = _mood(svc, at(9, minute), "FINNIFTY")
        pos = _part(mood, "positioning")
        assert pos["reason"] == "this index's option chain is read at the fixed read times, the first at 09:30", \
            "old code: the 09:02 read served as this session's positioning"
        assert pos["stale"] is False and mood["stale"] is False and "stale" not in mood["as_of_label"], \
            "old code: 'Read at 09:02, stale' until 09:30"
    assert svc.inputs.chain_reads == ["FINNIFTY"]   # and still no read per minute for an index that is not warmed
    svc.inputs.stamp = "2026-11-17T09:30:20+05:30"
    after = _mood(svc, at(9, 31), "FINNIFTY")   # the first read point: its own read
    assert svc.inputs.chain_reads == ["FINNIFTY", "FINNIFTY"]
    assert _part(after, "positioning")["status"] == "OK" and _part(after, "positioning")["stale"] is False


def test_the_overnight_cue_counts_in_the_first_hour_from_the_estimate_read_before_the_open(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = _service(tmp_path)
    early = _part(_mood(svc, at(9, 10), "NIFTY"), "cues")   # before the open: known, not counted yet
    assert early["reading"] is None and "counts only in the first hour" in early["reason"]
    # from the open market-data's one estimate is of the NEXT session
    svc.inputs.gift = {"status": "OK", "implied_gap_pct": -0.10, "implied_open": 25090.0, "target_session": "2026-11-18"}
    mood = _mood(svc, at(9, 24), "NIFTY")
    cue = _part(mood, "cues")
    assert cue["reading"] == 1, "old code: None ('the GIFT NIFTY estimate is now of the next open ... not counted')"
    assert cue["reason"] == "GIFT NIFTY pointed to a +0.42 % open (basis-adjusted), read before the open at 09:10"
    assert cue["refresh"] == "once, before the open" and cue["stale"] is False and cue["read_label"] == "read at 09:10"
    assert "Overnight cue" not in mood["stale_parts"] and cue["name"] not in mood["stale_parts"]
    late = _part(_mood(svc, at(10, 20), "NIFTY"), "cues")   # after the first hour it no longer counts, and says why
    assert late["reading"] is None and "counts only in the first hour" in late["reason"] and "+0.42" in late["reason"]


def test_the_recorder_holds_todays_estimate_before_the_open_with_no_page_read(tmp_path, monkeypatch):
    """T-3879: with nobody on a mood page before the open, the recorder's own pass holds the estimate."""
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = _service(tmp_path)
    with clk.use(clk.ManualClock(at(9, 5))):
        asyncio.run(recorder.record_once(svc))
    svc.inputs.gift = {"status": "OK", "implied_gap_pct": -0.10, "implied_open": 25090.0, "target_session": "2026-11-18"}
    cue = _part(_mood(svc, at(9, 24), "NIFTY"), "cues")
    assert cue["reading"] == 1
    assert cue["reason"] == "GIFT NIFTY pointed to a +0.42 % open (basis-adjusted), read before the open at 09:05"


def test_after_a_restart_in_the_first_hour_there_is_no_kept_estimate_and_the_cue_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = _service(tmp_path)
    svc.inputs.gift = {"status": "OK", "implied_gap_pct": -0.10, "target_session": "2026-11-18"}
    cue = _part(_mood(svc, at(9, 24), "NIFTY"), "cues")
    assert cue["reading"] is None and "is now of the next open (2026-11-18)" in cue["reason"]
