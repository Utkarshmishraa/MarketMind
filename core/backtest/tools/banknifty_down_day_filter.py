"""T-3318: the BANKNIFTY down-day filter alone, as a research rule of the nightly library (backtest/studies/research_rules.yaml,
backtest/research_rules.py). RESEARCH ONLY, paper, not advice: no Kite call, never an idea, an alert or an order; nothing here changes a live
rule, card or setting. The rule is its pre-registration, backtest/studies/t3318_banknifty_down_day_filter_preregistration.json (written
12 Nov 2026 before any figure of it existed); this module only reads it out, through the live checks themselves, never a copy:

* NIFTY day: ``shared.contracts.setup_evaluator`` nifty_day (``_nifty_condition`` through ``shared.contracts.nifty_day.with_day``), direction -1,
  since_open_pct 0.3, m60_against_max_pct 20.0, side "with", on NIFTY's 5-minute bars closed by the candle's close;
* both Supertrends down: ``setup_evaluator.supertrend_conditions`` with settings [[7, 3], [10, 3]], require_green true, require_flip false, on
  the 15-minute candles (``supertrend_timeframe``), the series read as the live row reads it (``my_strategy_rules.live_series``: earlier
  sessions' closed 15-minute candles over the live file's ``warm_days``, then the day's bars);
* time: ``extras.time_window`` 0 to 225 minutes after the session's own open, as ``setup_evaluator.extra_conditions`` applies it.

No EMA or DEMA cross, no volume, gap, trend or expiry rule. Entry: the close of the FIRST 15-minute candle of the session where all three
pass; one trade a session; short only. Exit: ``setup_evaluator.held_exit`` with the live row's plan (same day, stop 0.75 x ATR(14) of the
15-minute candles above the entry, target 3.0 x ATR under it, stop first on a bar touching both), the bars cut at the session's plan exit
(``my_strategy_rules.exit_series``, ``lifecycle.plan_exit_time``). Costs are the registry row's (one futures round trip).

What the library reports is its usual figure (n, after-cost mean, day-clustered t, halves, years) on development and forward. One reading,
so by the library's tier rule it cannot rise above NO EDGE. The holdout read is the study's run, not built here.

T-3351: the pre-registration's comparison lines and its development pass rule. On development only (``RuleInput.readings`` "all"), the rule
also emits three COMPARISON lines (reading ``COMPARE``, the detector's ``comparisons``: scored beside the rule, never a try, never graded):
* ``same_clock``: a BANKNIFTY short on EVERY scored session at each clock (minutes after the session's open) the rule itself entered at in
  the run, no filter, same plan and cost: what the clock alone earns;
* ``dema_same_days``: the live DEMA 10/21 row's trades (``my_strategy_rules.live_signals`` on banknifty-breakdown-dema-15) on the sessions
  the filter fired, labelled; none while that row is not live;
* ``fixed_60min``: the filter read once at the 15-minute candle closing 60 minutes after the open, entered only if it holds then (EXPLORATORY).
``pass_rule(development)`` reads the pre-registration's four development checks off the library's figure (in % of entry, the library's
unit, not R): n >= 200 over >= 40 sessions; mean > 0 with a day-clustered t >= 2; both halves (to 2021-12-31, from 2022-01-01, from the
year blocks) > 0; mean excess over ``same_clock`` > 0 with t >= 2 (Welch's t on the two day-clustered standard errors,
``research_rules.edge_over_control``). PASS opens the owner-approved holdout read; anything else is FAIL ("no read"). A label: it never
changes a grade, an alert or a live row.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from shared.contracts import setup_evaluator as af
from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr
from shared.contracts import indicators as ind

LINE = "down_day"
SIDE = -1                     # short only (breakdown)
SYMBOL = "BANKNIFTY"
COMPARE = "comparison"        # T-3351: the comparison lines' reading (no primary reading: never graded, never a try)
SAME_CLOCK, DEMA_DAYS, AT_60 = "same_clock", "dema_same_days", "fixed_60min"
DEMA_ROW = "banknifty-breakdown-dema-15"
FIXED_CLOCK = 60              # the pre-registration's fixed-clock reading: the candle closing 60 minutes after the open
# The pre-registration's development pass rule (fixed 12 Nov 2026; validation.yaml minimum_sample; halves split at 2022-01-01)
PASS_MIN_N, PASS_MIN_SESSIONS, PASS_T, SECOND_HALF_FROM = 200, 40, 2.0, "2022"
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
    """The values read from config files (the live file's ``warm_days``, the look-back of the series; the DEMA row the comparison reads):
    a change is a new rule version."""
    dema = "live" if _dema_row() else "not live"
    if dema == "live":
        dema = msr.version_of({"params": {"my_strategy": DEMA_ROW}})
    return f"warm_days={msr.warm_days()}; dema={dema}"


def _dema_row():
    """(settings, strategy) of the live DEMA row the pre-registration compares against; None while it is not live."""
    settings = msr.my.load()
    return msr.strategy_of(DEMA_ROW, settings) if any(s.id == DEMA_ROW and s.enabled for s in settings.strategies) else None


def wants_symbol(row: dict, symbol: str) -> bool:
    return msr.root_of(symbol) == SYMBOL


def holds(symbol: str, bars: list, nifty: list | None, at: datetime, memo: dict) -> bool:
    """All three conditions pass on the candle closing at ``at`` (any NO_DATA or FAIL is not a pass: the checks fail closed)."""
    idea = af.IdeaFacts(f"t3318|{at.isoformat()}", symbol, SIDE, at, is_index=True)
    view = af.KnownBars(symbol, bars, at, memo)
    if af.todays_candles_missing(view, at, MINUTES):
        return False
    st_tf = af.supertrend_timeframe(MINUTES, CONFIG["supertrend"]["min_timeframe_minutes"])
    conditions = af.supertrend_conditions(view, st_tf, SIDE, CONFIG["supertrend"])
    conditions += af.extra_conditions(view, idea, MINUTES, CONFIG["extras"], nifty, memo)
    return len(conditions) == 4 and all(c["state"] == af.PASS for c in conditions)   # two Supertrends, the time window, the NIFTY day


def _opened(day: date) -> datetime:
    return shared.session.fetch_start(day).astimezone(shared.session.IST)


def candle_closes(day: date) -> list[datetime]:
    """The day's 15-minute candle closes from the session's real open to the window's end (the window check itself is the gate)."""
    last = CONFIG["extras"]["time_window"]["to_minutes_after_open"]
    return [_opened(day) + timedelta(minutes=m) for m in range(MINUTES, last + 1, MINUTES)]


def _trade(symbol: str, bars: list, at: datetime, exits: list, day: date, memo: dict, line: str = LINE,
           reading: str = rr.PRIMARY) -> dict | None:
    candles = af.KnownBars(symbol, bars, at, memo).candles(MINUTES)
    atr = ind.atr(*af.hlc(candles), msr.ATR_PERIOD)[-1]
    if atr is None or atr <= 0:
        return None
    hold = CONFIG["hold"]
    entry = float(candles[-1].close)
    stop, target = entry - SIDE * hold["stop_atr"] * atr, entry + SIDE * hold["target_atr"] * atr
    done = af.held_exit(entry, SIDE, atr, at, exits, hold, None)
    if not done["complete"]:
        return rr.event(line, reading, SIDE, day, day, entry, stop, target, None, "OPEN", entry, None)
    gross = SIDE * (float(done["price"]) / entry - 1) * 100
    return rr.event(line, reading, SIDE, day, day, entry, stop, target, gross, done["reason"], entry, float(done["price"]))


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """One short a session at the first 15-minute candle close where the down-day filter holds, scored on the live row's plan; on
    development also the three comparison lines (T-3351)."""
    if msr.root_of(inp.symbol) != SYMBOL or not inp.intraday or not inp.bar_minutes:
        return []
    compare = inp.wants(COMPARE)
    sessions = sorted(inp.intraday)
    warm = timedelta(days=msr.warm_days())
    exits = msr.exit_series(CONFIG["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    history: dict = {}
    out, clocks, fired = [], set(), set()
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
                    clocks.add(int((at - _opened(day)).total_seconds() // 60))
                    fired.add(day)
                break
        if compare:
            at = _opened(day) + timedelta(minutes=FIXED_CLOCK)
            ev = _trade(inp.symbol, bars, at, exits, day, memo, AT_60, COMPARE) if holds(inp.symbol, bars, nifty, at, memo) else None
            if ev is not None:
                out.append(ev)
    if compare:
        out += _same_clock(inp, sessions, warm, history, exits, sorted(clocks)) + _dema_same_days(inp, fired)
    return out


def _same_clock(inp: rr.RuleInput, sessions: list[date], warm: timedelta, history: dict, exits: list, clocks: list[int]) -> list[dict]:
    """A short on every scored session at each clock the rule entered at, no filter, same plan and cost (what the clock alone earns)."""
    out = []
    for i, day in enumerate(sessions):
        if not clocks or not inp.scored(day):
            continue
        bars = msr.live_series(inp.intraday, sessions, i, warm, history)
        memo: dict = {}
        for minutes in clocks:
            at = _opened(day) + timedelta(minutes=minutes)
            if af.todays_candles_missing(af.KnownBars(inp.symbol, bars, at, memo), at, MINUTES):
                continue
            ev = _trade(inp.symbol, bars, at, exits, day, memo, SAME_CLOCK, COMPARE)
            if ev is not None:
                out.append(ev)
    return out


def _dema_same_days(inp: rr.RuleInput, fired: set) -> list[dict]:
    """The live DEMA row's trades on the sessions the filter fired (beside it, labelled; never a verdict)."""
    dema = _dema_row() if fired else None
    if dema is None:
        return []
    settings, strategy = dema
    exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    return [{**ev, "line": DEMA_DAYS, "reading": COMPARE} for day, _, _, ev in msr.live_signals(inp, settings, strategy, exits) if day in fired]


def _halves(years: dict) -> dict:
    """The pre-registration's halves (to 2021-12-31, from 2022-01-01) from the year blocks: n and the per-trade mean of each."""
    out = {}
    for half, first in (("to_2021", True), ("from_2022", False)):
        blocks = [b for y, b in years.items() if (y < SECOND_HALF_FROM) == first and b.get("n") and b.get("mean") is not None]
        n = sum(int(b["n"]) for b in blocks)
        out[half] = {"n": n, "mean": round(sum(int(b["n"]) * float(b["mean"]) for b in blocks) / n, 4) if n else None}
    return out


def pass_rule(development: dict) -> dict:
    """T-3351: the pre-registration's four development checks on the library's development figure, the comparison lines beside."""
    lines = (development or {}).get("lines") or {}
    rule = (lines.get(LINE) or {}).get(rr.PRIMARY) or {}
    a = rule.get("all") or {}
    t = a.get("t_cluster") if a.get("t_cluster") is not None else a.get("t")
    halves = _halves(rule.get("years") or {})
    excess = (rr.edge_over_control(rule, (lines.get(SAME_CLOCK) or {}).get(COMPARE)) or {}).get("all") or {}
    checks = {
        f"n>={PASS_MIN_N} over >={PASS_MIN_SESSIONS} sessions": (a.get("n") or 0) >= PASS_MIN_N and (a.get("days") or 0) >= PASS_MIN_SESSIONS,
        f"mean>0 with day-clustered t>={PASS_T:g}": (a.get("mean") or 0) > 0 and t is not None and t >= PASS_T,
        "both halves>0": all(h["n"] and (h["mean"] or 0) > 0 for h in halves.values()),
        f"beats every session at the same clock (excess>0, t>={PASS_T:g})": (excess.get("mean") or 0) > 0 and (excess.get("t") or 0) >= PASS_T,
    }
    passed = all(checks.values())
    side = {k: ((lines.get(k) or {}).get(COMPARE) or {}).get("all") for k in (SAME_CLOCK, DEMA_DAYS, AT_60)}
    return {"verdict": "PASS" if passed else "FAIL", "checks": checks, "failed": [k for k, ok in checks.items() if not ok],
            "next": "the owner-approved holdout read (one read, never repeated)" if passed else "no read: the holdout stays unspent for this rule",
            "t_cluster": t, "halves": halves, "excess_over_same_clock": excess or None,
            "comparison": {SAME_CLOCK: side[SAME_CLOCK], DEMA_DAYS: side[DEMA_DAYS], f"{AT_60} (EXPLORATORY)": side[AT_60]},
            "basis": "pre-registration t3318 development pass rule, % of entry after costs (the library's unit, not R); a label: never a grade, "
                     "an alert or a live row"}


research_rule.tries = [(LINE, rr.PRIMARY)]
research_rule.comparisons = [(SAME_CLOCK, COMPARE), (DEMA_DAYS, COMPARE), (AT_60, COMPARE)]
research_rule.pass_rule = pass_rule
