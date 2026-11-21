"""T-3244 (owner 8 Nov 2026: "the backtest must cover every live-alert strategy"): every live My strategy row (config/my_strategies.yaml) as a
row of the nightly research rule library (backtest/studies/research_rules.yaml, backtest/research_rules.py). RESEARCH ONLY: no Kite call, no
idea, no alert, no order.

One detector for every row, ``research_rule``: the row's params name its my_strategies.yaml id, and the entry is the LIVE pass itself, never a
copy of it: ``ideas.ideas.my_strategies.scan`` (the alert filter's ``evaluate_idea`` with the row's settings and live_settings, its group,
watchlist, cross and stop/target placement) at every candle close inside the live entry window (``my_strategies.entry_window``, the route's
window: the session open to its plan exit, or the F&O close for a plan held overnight, less ``entry_until_minutes_before_exit``). The series
is the one the live pass reads (``my_strategies.series_of``): the earlier sessions' closed 15-minute candles over ``warm_days`` calendar days
behind the day, then the day's own bars; the day and week trend reads the stored day closes, as live. One signal per cross and session (the
live ``signal_id``), and a plan held overnight takes no new signal on its symbol while it holds (the route's HELD check).

Scored on the underlying from the candle's close through ``shared.contracts.setup_evaluator.held_exit`` with the row's own plan: its hold (same day, next
open, 2 or 3 sessions), its stop and target in ATR(14) of its candles (``exit_plan``, else the file's ``stop_atr``), a same-day or sessions
plan ending at the session's plan exit (``lifecycle.plan_exit_time``, the era's own time). Net after one futures round trip (registry costs).

What differs from live, said once here and on every row's title in the registry:
* the day's bars are the stored 5-minute bars, not 1-minute bars, so the live data-gap guard (``min_minute_share`` of a candle's minutes held)
  is not applied: it guards a live feed, it is not part of the rule;
* the option is not priced: the route's premium stop and targets, the contract choice (monthly, days to expiry) and its last day are not
  modelled; the monthly contract a row names expires after its exit session by construction, so it never cuts the plan on the underlying;
* the registry's universes are F&O stocks (today's list: survivorship) and the NSE indexes the backtest stores bars for; an index row reads
  every index of its live watchlist held there, a row with no watchlist NIFTY and BANKNIFTY; SENSEX and BANKEX have no stored history yet
  (T-3662), so their live alerts are not in the figure;
* a row has one reading (no neighbours registered), so by the library's tier rule it cannot rise above NO EDGE; its n, after-cost mean and t
  are the nightly figure.
"""
from __future__ import annotations

import dataclasses
import json
from bisect import bisect_left
from datetime import date, datetime, timedelta

import shared.session
from backtest import research_rules as rr
from shared.contracts.setup_evaluator import held_exit
from backtest.core.data import resample
from ideas.ideas import my_strategies as my
from shared.session import IST
from shared.contracts.kite_names import index_root

LINE = "signal"
HISTORY_MINUTES = 15   # the live pass's earlier sessions: closed 15-minute candles (IdeasService, my_strategies.series_of)
_PARAMS: dict = {}
ATR_PERIOD = my.ATR_PERIOD   # the live pass's ATR length; T-3318's down-day rule places its stop with it


def strategy_of(key: str, settings: my.Settings | None = None) -> tuple[my.Settings, my.Strategy]:
    """The live row ``key`` of my_strategies.yaml and the file's settings; a row that is not live is an error (the night records it FAILED)."""
    settings = settings or my.load()
    for s in settings.strategies:
        if s.id == key and s.enabled:
            return settings, s
    raise ValueError(f"{key}: not a live row of my_strategies.yaml")


def version_of(row: dict) -> str:
    """The row's live rule as tested tonight: a tuned value in my_strategies.yaml is a new rule version (new tries, development re-run)."""
    settings, s = strategy_of(row["params"]["my_strategy"])
    return json.dumps({"config": s.config, "direction": s.direction, "universe": s.universe, "stop_atr": s.stop_atr, "target_atr": s.target_atr,
                       "watchlist": None if s.watchlist is None else sorted(s.watchlist), "file_stop_atr": settings.stop_atr,
                       "warm_days": settings.warm_days, "entry_until": settings.entry_until_minutes_before_exit}, sort_keys=True, default=str)


def root_of(symbol: str) -> str:
    """The option root the live pass names a symbol by (NIFTY 50 -> NIFTY, NIFTY BANK -> BANKNIFTY, a stock its own name)."""
    return index_root(symbol) or str(symbol).upper()


def wants_symbol(row: dict, symbol: str) -> bool:
    """The row's watchlist (absent: its whole group): the library skips any other symbol before reading its bars."""
    _, s = strategy_of(row["params"]["my_strategy"])
    return s.watchlist is None or root_of(symbol) in s.watchlist


def _route_params() -> dict:
    """The route's plan exit (ideas params, early_exit.yaml time_stop): read once per process."""
    if "p" not in _PARAMS:
        from shared.contracts.ideas_params import load_params
        _PARAMS["p"] = load_params()
    return _PARAMS["p"]


def candle_closes(settings: my.Settings, strategy: my.Strategy, params: dict, day: date) -> list[datetime]:
    """The day's candle closes of the row's length, anchored on the session's real open, inside the live entry window."""
    window = my.entry_window(settings, params, day, strategy)
    if window is None:
        return []
    step = timedelta(minutes=strategy.minutes)
    at, out = shared.session.fetch_start(day).astimezone(IST) + step, []
    while at <= window[1]:
        if at > window[0]:
            out.append(at)
        at += step
    return out


def exit_series(horizon: str, intraday: dict, params: dict, bar_minutes: int) -> list:
    """Every session's bars in time order; a same-day or sessions plan (``horizon``) ends at each session's plan exit, so a bar past it is
    not read. T-3318's down-day filter reads the same series."""
    from ideas.ideas.lifecycle import plan_exit_time
    cut_days = horizon in ("same_day", "sessions")
    out = []
    for day in sorted(intraday):
        bars = intraday[day]
        cut = plan_exit_time(params, day) if cut_days else None
        if cut is not None:
            end = datetime.combine(day, cut, IST)
            bars = [b for b in bars if b.ts + timedelta(minutes=bar_minutes) <= end]
        out += bars
    return out


def warm_days() -> int:
    """The live file's look-back of closed 15-minute candles behind the day, calendar days (T-3318's down-day rule reads its series with it)."""
    return my.load().warm_days


def live_series(intraday: dict, sessions: list[date], i: int, warm: timedelta, history: dict) -> list:
    """The series the live pass reads at ``sessions[i]`` (``my_strategies.series_of``): the earlier sessions' closed 15-minute candles over
    ``warm`` behind the day, then the day's own bars. ``history``: the caller's cache of resampled earlier sessions. T-3318 reads it too."""
    day = sessions[i]
    earlier = []
    for d in sessions[bisect_left(sessions, day - warm):i]:
        if d not in history:
            history[d] = resample(intraday[d], HISTORY_MINUTES)
        earlier += history[d]
    return my.series_of(earlier, intraday[day], day)


def _trade(strategy: my.Strategy, settings: my.Settings, signal: dict, at: datetime, bars: list, day: date) -> dict:
    side = strategy.direction
    entry, stop = float(signal["trigger_close"]), float(signal["invalidation"])
    stop_atr = strategy.stop_atr or settings.stop_atr
    atr = abs(entry - stop) / stop_atr
    hold = {**strategy.config["hold"], "stop_atr": stop_atr, "target_atr": strategy.target_atr or 0.0}
    done = held_exit(entry, side, atr, at, bars, hold, None)
    target = signal.get("target_level")
    if not done["complete"]:
        return rr.event(LINE, rr.PRIMARY, side, day, day, entry, stop, target, None, "OPEN", entry, None) | {"_exit_at": None}
    gross = side * (float(done["price"]) / entry - 1) * 100
    return rr.event(LINE, rr.PRIMARY, side, day, day, entry, stop, target, gross, done["reason"], entry, float(done["price"])) | {
        "_exit_at": done["exit_at"]}


def live_signals(inp: rr.RuleInput, settings: my.Settings, strategy: my.Strategy, exits: list, keep_exit: bool = False):
    """Every live signal of ``strategy`` over the input's scored sessions, in time order: (day, candle close, signal, its trade event on the
    row's own plan over ``exits``). One per cross and session (the live ``signal_id``); a plan held overnight takes no new signal on its
    symbol while it holds (the route's HELD check). T-3388's sideways-day filter reads the same signals. ``keep_exit`` (T-4333, the real-price final
    run): the event keeps ``exit_at`` (the instant the plan exits, None while open) so a recorded option can be priced between the two instants."""
    root = root_of(inp.symbol)
    is_index = index_root(inp.symbol) is not None
    if not inp.intraday or not inp.bar_minutes or (strategy.watchlist is not None and root not in strategy.watchlist):
        return
    params = _route_params()
    one = dataclasses.replace(settings, enabled=True, strategies=(strategy,))
    sessions = sorted(inp.intraday)
    history: dict = {}
    closes = [(b.session, float(b.close)) for b in inp.daily]
    warm = timedelta(days=settings.warm_days)
    held_until, said = None, set()
    for i, day in enumerate(sessions):
        if not inp.scored(day):
            continue
        ats = candle_closes(settings, strategy, params, day)
        if not ats:
            continue
        row = my.Row(root, is_index, live_series(inp.intraday, sessions, i, warm, history), None, None, closes)
        nifty = (inp.nifty or {}).get(day)
        for at in ats:
            if held_until is not None and at <= held_until:
                continue
            signals, _ = my.scan(one, [row], nifty, at, {})
            for signal in signals:
                if signal["signal_id"] in said:
                    continue
                said.add(signal["signal_id"])
                ev = _trade(strategy, settings, signal, at, exits, day)
                exit_at = ev.pop("_exit_at")
                if strategy.holds_overnight:
                    held_until = exit_at if exit_at is not None else datetime.max.replace(tzinfo=IST)
                yield day, at, signal, ({**ev, "exit_at": exit_at} if keep_exit else ev)


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """The live My strategy ``params.my_strategy`` over the input's sessions: one event per live signal, scored on the row's own plan."""
    settings, strategy = strategy_of(inp.params["my_strategy"])
    if not inp.intraday or not inp.bar_minutes:
        return []
    exits = exit_series(strategy.config["hold"]["horizon"], inp.intraday, _route_params(), inp.bar_minutes)
    return [ev for _, _, _, ev in live_signals(inp, settings, strategy, exits)]


research_rule.tries = [(LINE, rr.PRIMARY)]
