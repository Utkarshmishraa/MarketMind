"""T-3318: the BANKNIFTY down-day filter alone, as a research rule of the nightly library (backtest/studies/research_rules.yaml,
backtest/research_rules.py). RESEARCH ONLY, paper, not advice: no Kite call, never an idea, an alert or an order; nothing here changes a live
rule, card or setting. The rule is its pre-registration, backtest/studies/t3318_banknifty_down_day_filter_preregistration.json (written
12 Nov 2026 before any figure of it existed); this module only reads it out, through the live checks themselves, never a copy:

* NIFTY day: ``backtest.alert_filter`` nifty_day (``_nifty_condition`` through ``shared.contracts.nifty_day.with_day``), direction -1,
  since_open_pct 0.3, m60_against_max_pct 20.0, side "with", on NIFTY's 5-minute bars closed by the candle's close;
* both Supertrends down: ``alert_filter._supertrend_conditions`` with settings [[7, 3], [10, 3]], require_green true, require_flip false, on
  the 15-minute candles (``supertrend_timeframe``), the series read as the live row reads it (``my_strategy_rules.live_series``: earlier
  sessions' closed 15-minute candles over the live file's ``warm_days``, then the day's bars);
* time: ``extras.time_window`` 0 to 225 minutes after the session's own open, as ``alert_filter._extra_conditions`` applies it.

No EMA or DEMA cross, no volume, gap, trend or expiry rule. Entry: the close of the FIRST 15-minute candle of the session where all three
pass; one trade a session; short only. Exit: ``alert_filter.held_exit`` with the live row's plan (same day, stop 0.75 x ATR(14) of the
15-minute candles above the entry, target 3.0 x ATR under it, stop first on a bar touching both), the bars cut at the session's plan exit
(``my_strategy_rules.exit_series``, ``lifecycle.plan_exit_time``). Costs are the registry row's (one futures round trip).

What the library reports is its usual figure (n, after-cost mean, day-clustered t, halves, years) on development and forward; the
pre-registration's comparison lines (every session at the same clock, the DEMA row on the same days, the 60-minute fixed-clock reading) and
its holdout read are the study's run, not built here. One reading, so by the library's tier rule it cannot rise above NO EDGE.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from backtest import alert_filter as af
from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr
from ideas.ideas import my_strategies as my
from ideas.ideas.series import IST
from shared.contracts import indicators as ind

LINE = "down_day"
SIDE = -1                     # short only (breakdown)
SYMBOL = "BANKNIFTY"
# The pre-registration's values, fixed 12 Nov 2026 (the live row banknifty-breakdown-dema-15's, without its cross); a different value is a
# different rule with its own pre-registration.
CONFIG = af.validate_config({
    "timeframe_minutes": 15,
    "supertrend": {"settings": [[7, 3], [10, 3]], "require_green": True, "require_flip": False},
    "hold": {"horizon": "same_day", "stop_atr": 0.75, "target_atr": 3.0},
    "extras": {"nifty_day": {"enabled": True, "side": "with", "since_open_pct": 0.3, "m60_against_max_pct": 20.0},
               "time_window": {"enabled": True, "from_minutes_after_open": 0, "to_minutes_after_open": 225}},
})
MINUTES = CONFIG["timeframe_minutes"]


def version_of(row: dict) -> str:
    """The one value read from a config file (the live file's ``warm_days``, the look-back of the series): a change is a new rule version."""
    return f"warm_days={my.load().warm_days}"


def wants_symbol(row: dict, symbol: str) -> bool:
    return msr.root_of(symbol) == SYMBOL


def holds(symbol: str, bars: list, nifty: list | None, at: datetime, memo: dict) -> bool:
    """All three conditions pass on the candle closing at ``at`` (any NO_DATA or FAIL is not a pass: the checks fail closed)."""
    idea = af.IdeaFacts(f"t3318|{at.isoformat()}", symbol, SIDE, at, is_index=True)
    view = af._Known(symbol, bars, at, memo)
    if af._todays_candles_missing(view, at, MINUTES):
        return False
    st_tf = af.supertrend_timeframe(MINUTES, CONFIG["supertrend"]["min_timeframe_minutes"])
    conditions = af._supertrend_conditions(view, st_tf, SIDE, CONFIG["supertrend"])
    conditions += af._extra_conditions(view, idea, MINUTES, CONFIG["extras"], nifty, memo)
    return len(conditions) == 4 and all(c["state"] == af.PASS for c in conditions)   # two Supertrends, the time window, the NIFTY day


def candle_closes(day: date) -> list[datetime]:
    """The day's 15-minute candle closes from the session's real open to the window's end (the window check itself is the gate)."""
    opened = shared.session.fetch_start(day).astimezone(IST)
    last = CONFIG["extras"]["time_window"]["to_minutes_after_open"]
    return [opened + timedelta(minutes=m) for m in range(MINUTES, last + 1, MINUTES)]


def _trade(symbol: str, bars: list, at: datetime, exits: list, day: date, memo: dict) -> dict | None:
    candles = af._Known(symbol, bars, at, memo).candles(MINUTES)
    atr = ind.atr(*af._hlc(candles), my.ATR_PERIOD)[-1]
    if atr is None or atr <= 0:
        return None
    hold = CONFIG["hold"]
    entry = float(candles[-1].close)
    stop, target = entry - SIDE * hold["stop_atr"] * atr, entry + SIDE * hold["target_atr"] * atr
    done = af.held_exit(entry, SIDE, atr, at, exits, hold, None)
    if not done["complete"]:
        return rr.event(LINE, rr.PRIMARY, SIDE, day, day, entry, stop, target, None, "OPEN", entry, None)
    gross = SIDE * (float(done["price"]) / entry - 1) * 100
    return rr.event(LINE, rr.PRIMARY, SIDE, day, day, entry, stop, target, gross, done["reason"], entry, float(done["price"]))


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """One short a session at the first 15-minute candle close where the down-day filter holds, scored on the live row's plan."""
    if msr.root_of(inp.symbol) != SYMBOL or not inp.intraday or not inp.bar_minutes:
        return []
    sessions = sorted(inp.intraday)
    warm = timedelta(days=my.load().warm_days)
    exits = msr.exit_series(CONFIG["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    history: dict = {}
    out = []
    for i, day in enumerate(sessions):
        if not inp.scored(day):
            continue
        bars = msr.live_series(inp.intraday, sessions, i, warm, history)
        nifty = (inp.nifty or {}).get(day)
        memo: dict = {}   # one session's memo: alert_filter keys its cache by symbol and bar count, which can repeat across sessions
        for at in candle_closes(day):
            if holds(inp.symbol, bars, nifty, at, memo):
                ev = _trade(inp.symbol, bars, at, exits, day, memo)
                if ev is not None:
                    out.append(ev)
                break
    return out


research_rule.tries = [(LINE, rr.PRIMARY)]
