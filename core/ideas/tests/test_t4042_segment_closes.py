"""T-4042 (live 17 Nov 2026, 15:16-15:28 IST, weekly expiry): System > Health said "Ready to trade: Not ready", "Market
data: Late · 10 min" and the header chip FIX, while nothing was wrong: in the CAS era the cash segment's continuous
session (CM_CAS) ends at 15:15, so stock ticks, stock 1-minute bars and the index (made of cash prices) rightly stop then,
while F&O (segment FO) trades to 15:40. The lane's side is test_t4042_lane_stock_close.py.

Root cause: the market-data freshness read judged the NIFTY context (which stops with its own segment, INDEX, at 15:15)
with "some instrument trades" (MarketSessionEngine.is_trading_active, true through the closing auction). Now each check
reads the phase of the SEGMENT it is about from the one session owner (shared.session Schedule.segment_phase), and while
only F&O trades its own feed is judged by the same limit.

Fixed clock, the real session schedule and calendar (17 Nov 2026: a verified trading day of era NSE-CAS-2026-09), fake
feeds; no Kite, no network."""
from __future__ import annotations

from datetime import date, datetime, timezone

import shared.session
from ideas import header_facts as hf, system_status as ss
from ideas.system_view import readiness as rd
from shared.session import IST

DAY = date(2026, 11, 17)               # Tue, weekly expiry, era NSE-CAS-2026-09
SATURDAY = date(2026, 11, 21)
MD = {"id": "market-data", "label": "Market data", "health": "OK"}
BUDGET = 60.0                          # the freshness limit as live ("it should be within 1 min"); not changed here


def _at(hh: int, mm: int, ss_: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, ss_, tzinfo=IST)


def _sched():
    return shared.session.load()


# ── the session owner ───────────────────────────────────────────────────────────────────────────────────────────────
def test_each_segment_has_its_own_phase_from_its_own_windows():
    s = _sched()
    assert s.segment_phase(_at(15, 20), "CM_CAS") == "closing_auction"   # continuous ended 15:15, auction to 15:35
    assert s.segment_phase(_at(15, 20), "FO") == "continuous"            # F&O trades to 15:40
    assert s.segment_phase(_at(15, 20), "INDEX") == "closed"             # the index stopped with the cash prices
    assert {s.segment_phase(_at(15, 10), g) for g in ("CM_CAS", "FO", "INDEX")} == {"continuous"}
    assert s.segment_phase(_at(9, 5), "CM_CAS") == "pre_open" and s.segment_phase(_at(8, 30), "CM_CAS") == "before_open"
    assert s.segment_phase(_at(15, 55), "CM_CAS") == "post_close" and s.segment_phase(_at(15, 45), "FO") == "closed"
    assert s.segment_phase(_at(11, 0, day=SATURDAY), "FO") == "no_session"
    assert s.segment_phase(_at(11, 0, day=date(2031, 3, 4)), "FO") == "unknown"   # no verified calendar: fail closed
    assert s.segment_end(DAY, "CM_CAS").strftime("%H:%M") == "15:35" and s.segment_end(DAY, "FO").strftime("%H:%M") == "15:40"


def test_the_words_say_which_segment_is_open_and_which_is_closed():
    s = _sched()
    assert shared.session.segments_text(_at(15, 20), s) == \
        "Stocks: continuous trading ended 15:15, closing auction to 15:35 · F&O open to 15:40"
    assert shared.session.segments_split(_at(15, 20), s) is True
    assert shared.session.segments_split(_at(15, 10), s) is False and shared.session.segments_split(_at(15, 45), s) is False
    assert shared.session.segments_split(_at(11, 0, day=date(2031, 3, 4)), s) is False


# ── the market-data freshness read and the header / readiness words ────────────────────────────────────────────────
def _data(now: datetime, context_at: datetime) -> dict:
    """The data source as wired (system_status.wire): the NIFTY context as of ``context_at``."""
    read = ss.data_source(lambda: {"as_of": context_at.astimezone(timezone.utc).isoformat()}, BUDGET, now=lambda: now,
                          **ss.segment_reads(_sched()))
    return read()


def _stream(age: float | None) -> dict:
    return {"level": "ok", "stream": {"answered": True, "connected": True, "last_update_age_s": age}}


def test_at_15_20_a_frozen_index_is_not_late_and_the_f_and_o_feed_is_live():
    # old code: market_trading True through the closing auction, the 15:15 context 5 min old -> WARN and "Late"
    from ideas.session import MarketSessionEngine
    assert MarketSessionEngine().is_trading_active(_at(15, 20))   # the old read: "trading" through the closing auction
    src = _data(_at(15, 20), _at(15, 15))
    assert src["status"] == "OK" and src["market_trading"] is False and src["fo_trading"] is True
    item = hf.market_item(MD, src, _stream(2.0), market_open=True)
    assert item["level"] == "info" and "Late" not in item["words"], item
    assert "Stocks: continuous trading ended 15:15, closing auction to 15:35 · F&O open to 15:40" in item["words"]
    assert item["glance"] == "F&O live · 2 s"
    header = hf.readiness([item])
    assert header["state"] == hf.READY


def test_at_15_20_an_f_and_o_feed_10_minutes_old_is_late():
    src = _data(_at(15, 20), _at(15, 15))
    item = hf.market_item(MD, src, _stream(600.0), market_open=True)
    assert item["level"] == "act"
    assert item["words"].startswith("Late: F&O stream: last update 10 min ago, it should be within 1 min")
    assert hf.market_item(MD, src, {"level": "ok"}, market_open=True)["level"] == "act"   # age not reported: fail closed


def test_before_15_15_stock_data_10_minutes_old_is_late():
    src = _data(_at(15, 10), _at(15, 0))
    assert src["status"] == "WARN" and src["market_trading"] is True
    item = hf.market_item(MD, src, _stream(1.0), market_open=True)
    assert item["level"] == "act" and item["words"].startswith("Late: last update 10 min ago, it should be within 1 min")


def test_after_the_f_and_o_close_nothing_is_judged_and_an_unverified_day_says_nothing_is_open():
    src = _data(_at(15, 45), _at(15, 15))
    assert src["fo_trading"] is False and src["segments"] is None
    assert hf.market_item(MD, src, _stream(None), market_open=False)["words"].startswith("Market closed")
    odd = _data(_at(11, 0, day=date(2031, 3, 4)), _at(10, 0, day=date(2031, 3, 4)))
    assert odd["market_trading"] is False and odd["fo_trading"] is False


def test_the_system_page_says_ready_to_trade_at_15_20():
    # the staged readiness of System > Health: its session phase runs to the latest segment's end (15:40)
    ph = rd.session_phase(_at(15, 20), _sched())
    assert ph["phase"] == "session"
    items = {"cal": {"id": "cal", "level": "info", "words": "Calendar verified"},
             "cash": {"id": "cash", "level": "info", "words": "First margins read 09:00"},
             "market": hf.market_item(MD, _data(_at(15, 20), _at(15, 15)), _stream(1.0), market_open=True)}
    earlier = [{"title": t, "ok": True} for t in ("Services started", "Market data stream")]
    stage = rd.market_stage(earlier, items, ph)
    assert stage["ok"] and stage["words"] == "Ready to trade", stage


# ── the data collection card: the raw capture's "Market closed" while F&O trades ──────────────────────────────────
def test_the_raw_capture_line_names_the_segments_while_f_and_o_trades():
    from ideas import data_collection as dc
    engine = {"raw_capture": {"word": "Market closed", "level": "ok", "text": "12 updates stored on the last capture day"}}
    view = dc.build_view(_at(15, 20), schedule=_sched(), live={}, record=None, record_error="none", engine=engine,
                         engine_error=None, night=None)
    raw = view["raw_capture"]
    assert raw["word"] == "Stocks closed" and raw["tone"] == "ok"
    assert raw["text"].startswith("Stocks: continuous trading ended 15:15, closing auction to 15:35 · F&O open to 15:40.")
    later = dc.build_view(_at(15, 50), schedule=_sched(), live={}, record=None, record_error="none", engine=engine,
                          engine_error=None, night=None)
    assert later["raw_capture"]["word"] == "Market closed"
