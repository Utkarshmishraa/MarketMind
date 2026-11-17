"""T-4020 (owner 17 Nov 2026 12:47: "is nifty market trend still up and valid in home?"). Old behaviour: the served
regime read (premarket plan backdrop.regime / morning_brief.bias) carried the verdict and its time only: no facts it
rests on (``reasons: {}``), no word that the reading is live, and nothing when NIFTY was 47 points under its 12:00 high
after three lower 15-minute closes. Now the snapshot's own classifier votes are served as plain facts, the reading says
whether it is live (shared.session), and a words-only, UNCALIBRATED pull-back line is served when the last close is under
the day's high by more than the median range of today's finished 15-minute spans. Fixed clock and bars, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from ideas import premarket_plan as pp
from ideas.nifty_context_source import day_high_facts
from ideas.session import IST

OPEN = datetime(2026, 11, 17, 9, 15, tzinfo=IST)
SNAPSHOT = {"instrument": "NIFTY", "regime": "TRENDING_BULLISH", "confidence": "STRONG", "trend_score": 4,
            "ema_alignment": "BULLISH", "supertrend_signal": "BULLISH", "price_vs_vwap": "UNAVAILABLE",
            "rsi_zone": "BULLISH", "breadth_signal": "UNAVAILABLE", "reasons": [], "conflicts": []}


def bars(rows):
    """5-minute bars from (high, low, close), one per 5 minutes from the open."""
    return [SimpleNamespace(open_time=OPEN + timedelta(minutes=5 * i), high=h, low=lo, close=c)
            for i, (h, lo, c) in enumerate(rows)]


# four finished 15-minute spans of about 20 points; the high 25,501 in the third span (09:45); the last close 25,454
DAY = bars([(25450, 25435, 25445), (25455, 25440, 25450), (25452, 25438, 25448),
            (25470, 25455, 25465), (25480, 25462, 25475), (25478, 25460, 25470),
            (25501, 25485, 25495), (25498, 25484, 25487), (25490, 25479, 25485),
            (25486, 25470, 25478), (25475, 25460, 25462), (25465, 25450, 25454)])


def test_the_day_high_facts_come_from_todays_bars():
    d = day_high_facts(DAY)
    assert d["day_high"] == 25501 and d["day_high_at"] == (OPEN + timedelta(minutes=30)).isoformat()
    assert d["last_close"] == 25454 and d["off_high_pts"] == 47
    assert d["spans_15m"] == 4 and d["usual_15m_range"] == 23.5   # span ranges 20, 25, 22, 36: median 23.5
    assert d["status"] == "UNCALIBRATED"
    assert day_high_facts([]) is None


def test_an_unfinished_span_is_not_counted_as_usual():
    d = day_high_facts(DAY[:7])   # two finished spans and one bar of the third
    assert d["spans_15m"] == 2


def test_the_regime_read_serves_its_facts_live_and_the_pull_back_line():
    now = datetime(2026, 11, 17, 12, 48, tzinfo=IST)
    block = pp.regime_block({**SNAPSHOT, "day_range": day_high_facts(DAY)}, now.isoformat(), now)
    assert block["canonical"] == "TREND_UP" and block["index"] == "NIFTY" and block["live"] is True
    assert block["facts"] == ["Moving averages (20, 50, 200 five-minute bars) point up", "Supertrend points up",
                              "RSI in its rising zone"]
    assert block["pullback"]["text"] == "Pulling back: 47 points under the day's high 25,501 (09:45)"
    assert block["pullback"]["status"] == "UNCALIBRATED"
    assert all(len(s) < 100 for s in block["facts"] + [block["pullback"]["text"]])
    # the verdict is unchanged by the words: still TREND_UP / STRONG
    assert block["confidence"] == "STRONG"


def test_no_pull_back_line_inside_the_usual_range_and_not_live_after_the_close():
    near = {**day_high_facts(DAY), "off_high_pts": 10.0}
    after = datetime(2026, 11, 17, 18, 0, tzinfo=IST)
    block = pp.regime_block({**SNAPSHOT, "day_range": near}, after.replace(hour=15, minute=29).isoformat(), after)
    assert block["pullback"] is None and block["live"] is False
    assert pp.regime_block({**SNAPSHOT}, after.isoformat(), after)["pullback"] is None   # a snapshot stored before


def test_the_morning_brief_bias_carries_the_basis():
    now = datetime(2026, 11, 17, 12, 48, tzinfo=IST)
    backdrop = {"regime": pp.regime_block({**SNAPSHOT, "day_range": day_high_facts(DAY)}, now.isoformat(), now),
                "indices": {}, "india_vix": pp.vix_block(None)}
    bias = pp.morning_brief_block(backdrop, {}, {}, now)["bias"]
    assert bias["index"] == "NIFTY" and bias["live"] is True and len(bias["facts"]) == 3
    assert bias["pullback"]["text"].startswith("Pulling back: 47 points")
