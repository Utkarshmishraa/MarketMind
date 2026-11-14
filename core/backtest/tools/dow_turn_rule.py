"""T-3344: the stock day Dow turn (buy) as one row of the nightly research library (backtest/studies/research_rules.yaml), so the library's
one grader (backtest.research_rules tier_of, T-3588) grades it; the tomorrow watchlist shows that grade beside a stock whose day candle made
the turn, as a labelled ranking tilt (ideas/tomorrow_watchlist.py). RESEARCH ONLY, paper, not advice: no Kite call, never an idea, an alert
or an order.

The rule is T-3232's pre-registration (backtest/studies/t3232_swing_structure_preregistration.json, written 8 Nov 2026 before its first run),
read through the study's own functions, never a copy: ``swing_structure_study.signals`` (setup "turn": the last decided structure was DOWN,
a higher low has formed, and the close crosses above the last swing high; the first such bar of each DOWN spell) and
``swing_structure_study.trades`` (entry at the next day's open, stop under the last swing low, out at a close under the latest known swing low
or after the hold); every daily reading of the pre-registration is a reading here (primary k 1, look-back 36, hold 20; its neighbours).
Long only: T-3232 found the buy side's small edge (+0.08 R over the random control, development only) and the option model losing, so the
row is scored on the stock (futures costs), and the turn is a tilt, never a live rule.
"""
from __future__ import annotations

from backtest import research_rules as rr
from backtest.tools import double_top_bottom_study as dt
from backtest.tools import swing_structure_study as sw

LINE = "turn_buy"
SETUP = "turn"
TIMEFRAME = "day"
MIN_BARS = sw.PRIMARY.lookback + 2   # the window's swing highs and lows need the look-back of day candles behind the signal


def readings() -> dict[str, sw.Reading]:
    """The pre-registration's daily readings, the primary first."""
    return sw.readings_for(TIMEFRAME)


def turned_today(bars: list) -> bool:
    """The last day candle of ``bars`` (objects with open/high/low/close/session, oldest first) is a Dow turn (buy) signal on the primary
    reading: what the watchlist labels. Fewer than ``MIN_BARS`` candles: no reading (False)."""
    if len(bars) < MIN_BARS:
        return False
    sig = sw.signals(dt.daily_series(list(bars)), sw.PRIMARY, SETUP)
    return bool(len(sig)) and int(sig[-1]) == len(bars) - 1


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Every Dow turn (buy) trade of each reading on the symbol's day candles, signals on scored sessions only."""
    bars = list(inp.daily or [])
    if len(bars) < MIN_BARS:
        return []
    series = dt.daily_series(bars)
    out = []
    for name, reading in readings().items():
        if not inp.wants(name):
            continue
        rows, _ = sw.trades(series, reading, SETUP)
        for t in rows:
            day = bars[t["signal"]].session
            if not inp.scored(day):
                continue
            gross = (t["exit"] / t["entry"] - 1) * 100
            out.append(rr.event(LINE, name, 1, day, bars[t["entry_i"]].session, t["entry"], t["stop"], None, gross, t["outcome"],
                                t["entry"], t["exit"]))
    return out


research_rule.tries = [(LINE, name) for name in readings()]
