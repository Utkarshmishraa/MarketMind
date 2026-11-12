"""T-3236 (owner 8 Nov 2026: small edges go live, labelled, scored, behind the alert filter): the research library's ORB reversal line
(ORB_GROWW_NIFTY REVERSAL|60, SMALL EDGE) as two live My strategy rows, detected by the study's own code through the alert filter.

Old code: no detector existed (alert_filter had no orb_reversal, my_strategies.yaml no such row), so the line could never alert; a stop was
always placed in ATRs. Fixed clock, mocked NIFTY 1-minute bars; nothing reads the network."""
from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta

from backtest import alert_filter as af
from backtest import research_rules as rr
from backtest.core.data import resample
from backtest.tools import groww_orb_replication as orb
from ideas.ideas import my_strategies as my
from ideas.ideas.series import IST, Bar
from ideas.tests.test_t3144_my_strategies import REAL

DAY = date(2026, 11, 3)   # a normal Tuesday session, open 09:15
IDS = ("nifty-orb-reversal-60-calls", "nifty-orb-reversal-60-puts")
HI, LO = 24010.0, 23990.0


def at(hhmm: str, second: int = 0) -> datetime:
    h, m = hhmm.split(":")
    return datetime(DAY.year, DAY.month, DAY.day, int(h), int(m), second, tzinfo=IST)


def _block(start: datetime, close: float, n: int = 5) -> list[Bar]:
    return [Bar(start + timedelta(minutes=i), close, close + 1, close - 1, close, 0.0) for i in range(n)]


def today_bars(drop_minute: str | None = None, poison_after: str | None = None) -> list[Bar]:
    """The 60-minute range 23990-24010 (09:15-10:15), then 5-minute candles closing above it (10:15), back inside (10:20), below it
    (10:25: the reversal, closed at 10:30) and below again (10:30)."""
    rows = [Bar(at("09:15") + timedelta(minutes=i), 24000.0, HI if i == 7 else 24002.0, LO if i == 40 else 23998.0, 24000.0, 0.0)
            for i in range(60)]
    for k, close in enumerate((24020.0, 24000.0, 23980.0, 23970.0, 23965.0)):
        rows += _block(at("10:15") + timedelta(minutes=5 * k), close)
    if drop_minute:
        rows = [b for b in rows if not at(drop_minute) <= b.ts < at(drop_minute) + timedelta(minutes=5)]
    if poison_after:
        rows = [b if b.ts < at(poison_after) else Bar(b.ts, 1.0, 99999.0, 1.0, 99999.0, 0.0) for b in rows]
    return rows


def history() -> list[Bar]:
    out, day = [], date(2026, 10, 27)
    while day < DAY:
        if day.weekday() < 5:
            out += [Bar(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=15 * k), 24000.0, 24015.0, 23985.0,
                        24000.0, 0.0) for k in range(25)]
        day += timedelta(days=1)
    return out


def row(**kw) -> my.Row:
    return my.Row("NIFTY", True, my.series_of(history(), today_bars(**kw), DAY), "2026-11-25", 256265)


def orb_settings() -> my.Settings:
    loaded = my.load(REAL)
    return dataclasses.replace(loaded, strategies=tuple(s for s in loaded.strategies if s.id in IDS))


def test_both_sides_are_live_small_edge_rows_on_nifty_reading_the_study_detector():
    loaded = my.load(REAL)
    by = {s.id: s for s in loaded.live()}
    for key, direction in zip(IDS, (1, -1)):
        s = by[key]
        assert s.grade == rr.SMALL_EDGE and "+0.066 %" in s.grade_line and "both sides together" in s.grade_line
        assert s.direction == direction and s.watchlist == frozenset({"NIFTY"}) and s.universe == "NIFTY" and s.minutes == 5
        assert s.config["extras"]["orb_reversal"] == {"enabled": True, "range_minutes": 60} and s.config["ema"]["mode"] == "off"
        assert s.config["hold"]["horizon"] == "same_day" and not s.holds_overnight


def test_the_reversal_alerts_once_on_its_own_candle_as_a_put_with_the_side_first_broken_as_its_stop():
    signals, stats = my.scan(orb_settings(), [row()], None, at("10:30", 30), {})
    assert stats["failed"] == 0 and len(signals) == 1
    s = signals[0]
    assert s["family"] == "MY_NIFTY_ORB_REVERSAL_60_PUTS" and s["side"] == "PE" and s["trigger_bar"]["tf"] == "5m"
    assert s["trigger_bar"]["ts_open"] == at("10:25").isoformat() and s["trigger_close"] == 23980.0
    assert s["invalidation"] == HI and "target_level" not in s   # the study's stop: the range side first broken, no target
    assert not s["data_quality"]["gap_open"]


def test_no_signal_before_the_reversal_closes_nor_on_a_later_candle():
    for when in (at("10:20", 30), at("10:25", 30), at("10:35", 30)):
        assert my.scan(orb_settings(), [row()], None, when, {})[0] == [], when


def test_a_later_bar_is_never_read():
    assert my.scan(orb_settings(), [row(poison_after="10:30")], None, at("10:30", 30), {})[0][0]["invalidation"] == HI


def test_a_range_not_fully_held_is_no_data_never_a_pass():
    cfg = orb_settings().strategies[1].config
    idea = af.IdeaFacts("x", "NIFTY", -1, at("10:30"), is_index=True)
    verdict = af.evaluate_idea(idea, row(drop_minute="09:40").bars, cfg, None, {})
    assert verdict["verdict"] == af.UNKNOWN and "orb_reversal" in verdict["no_data"]
    assert my.scan(orb_settings(), [row(drop_minute="09:40")], None, at("10:30", 30), {})[0] == []


def test_the_live_detector_is_the_study_rule_on_the_same_candles():
    candles = [c for c in resample(today_bars(), 5)]
    trades = orb.day_trades(candles, 60, 5, at("09:15"), candles[-1].ts)
    rev = trades["REVERSAL"]
    assert rev is not None and rev.side == "SHORT" and rev.entry_at == at("10:25").isoformat() and (rev.range_high, rev.range_low) == (HI, LO)
    after = [c for c in candles if c.ts >= at("10:15")]
    assert orb.reversal_entry([c.close for c in after], HI, LO) == (2, "SHORT", "LONG")
    assert orb.reversal_entry([24020.0, 23980.0], HI, LO) is None   # straight from outside: the plain reading needs a close back inside
    assert orb.reversal_entry([24020.0, 23980.0], HI, LO, needs_inside=False) == (1, "SHORT", "LONG")
