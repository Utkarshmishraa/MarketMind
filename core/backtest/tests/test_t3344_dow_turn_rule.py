"""T-3344: the stock day Dow turn (buy) of T-3232 is a research library row (graded by the library's one grader), read through
swing_structure_study's own signals and trades.

Fails on the old code: backtest/tools/dow_turn_rule.py did not exist. SIMULATED day candles: a down structure (lower highs and lows), a
lower high, a higher low, then the close crosses above the last swing high (the turn), then a steady rise; no data root, no clock read."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from backtest import research_rules as rr
from backtest.tools import dow_turn_rule as d
from backtest.tools import swing_structure_study as sw
from ideas.ideas.series import IST, Bar

LEAD = [130 - i * 1.0 + (1.5 if i % 2 else 0.0) for i in range(26)]
TURN = [102, 99, 97, 100, 98, 95, 97, 96, 93, 95.5, 94, 91, 93, 94.5, 93, 92, 93.5, 95]
RISE = [96 + i for i in range(30)]
TURN_AT = len(LEAD) + len(TURN) - 1   # the close 95 crosses above the lower high's swing high (94.7)


def _bars(closes: list[float]) -> list[Bar]:
    out, prev, day = [], 100.0, date(2024, 1, 1)
    for c in closes:
        o = (prev + c) / 2
        out.append(Bar(datetime.combine(day, datetime.min.time(), IST), o, max(o, c) + 0.2, min(o, c) - 0.2, c, 1000.0))
        prev, day = c, day + timedelta(days=1)
    return out


BARS = _bars(LEAD + TURN + RISE)


def test_turned_today_only_on_the_turn_candle():
    assert d.turned_today(BARS[:TURN_AT + 1])
    assert not d.turned_today(BARS[:TURN_AT]) and not d.turned_today(BARS[:TURN_AT + 2])
    assert not d.turned_today(BARS[:d.MIN_BARS - 1]), "fewer candles than the look-back: no reading"


def test_one_long_trade_per_reading_from_the_next_open_scored_sessions_only():
    inp = rr.RuleInput("RELIANCE", BARS, first_signal=BARS[0].session)
    events = d.research_rule(inp)
    primary = [e for e in events if e["reading"] == rr.PRIMARY]
    assert len(primary) == 1
    ev = primary[0]
    assert ev["line"] == d.LINE and ev["side"] == 1 and ev["signal_day"] == BARS[TURN_AT].session.isoformat()
    assert ev["entry_day"] == BARS[TURN_AT + 1].session.isoformat() and ev["entry_price"] == round(BARS[TURN_AT + 1].open, 4)
    assert ev["stop"] < ev["entry_price"] and ev["gross_pct"] > 0 and ev["outcome"] in ("TIME", "SWING", "STOP")
    assert {e["reading"] for e in events} <= set(sw.readings_for("day"))
    late = rr.RuleInput("RELIANCE", BARS, first_signal=BARS[TURN_AT + 1].session)
    assert d.research_rule(late) == [], "a signal before the first scored session is not scored"
    assert [e["reading"] for e in d.research_rule(rr.RuleInput("RELIANCE", BARS, first_signal=BARS[0].session, readings=rr.PRIMARY))] == [rr.PRIMARY]


def test_the_tries_are_the_preregistered_daily_readings():
    assert d.research_rule.tries == [(d.LINE, name) for name in sw.readings_for("day")]
    assert d.research_rule.tries[0] == (d.LINE, rr.PRIMARY)
