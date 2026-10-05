"""Descriptive replay of the signal engine's rules over cached 1-minute history (R-084, T-246).

Purpose: answer "how often would this signal have fired and what happened afterwards" -- NOT to tune anything.
Every threshold comes from ``mia/config/signal_engine.yaml`` untouched. The replay feeds closed bars through the
SAME ``IndicatorSeries`` / ``rules.evaluate`` / ``state.step`` code the live service uses (service._on_5m /
_dispatch): 1m -> 5m/15m/60m with ``bars.aggregate`` (closed bars only, 09:15-anchored), 15m EMA200 and 1H RSI taken
from the latest CLOSED higher-timeframe snapshot at each 5m close, previous-day close from the prior session's last
stored 1m close, and the state machine stepped bar by bar for both directions.

Outcomes are measured on the UNDERLYING only (not option P&L; no premium model, no costs) with closed 1m bars after the
trigger bar's close. Constants below are config-free and documented in the generated report.

Run (from ``/mnt/d/Projects/MarketMind/mia`` in WSL)::

    /opt/marketmind/mia/.venv/bin/python -m signal_engine.replay_report \\
        --out docs/reviews/2026-10/08-signal-engine-replay.md [--sessions N] [--symbols A B ...] [--data-dir DIR]

The data is read read-only. Replay output is labelled REPLAY and is never posted anywhere.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import os
import statistics
import sys
import time as _time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Iterable, Optional, Sequence

from . import bars as bars_mod
from . import filters as filters_mod
from . import scanner as scanner_mod
from .bars import IST, bucket_end
from .config import DEFAULT_CONFIG, MIA_ROOT, load_config
from .indicators import IndicatorSeries
from .rules import CONDITION_ORDER, evaluate, to_ist, window_open
from .state import step
from .types import Bar, MarketContext, SymbolState
from .warmup import load_minute_history

# --- config-free outcome constants (documented in the report; NOT engine parameters) -----------------------------------
TARGETS_R = (1.0, 1.5)             # profit targets in multiples of R = |trigger close - invalidation level|
TIME_EXIT = time(14, 30)           # an open trade is marked to market at the close of the last 1m bar before 14:30 IST
BAR_MINUTES = 5
SCAN_SNAPSHOTS = ("10:15", "14:30")  # 5m-close times at which the scanner state is sampled for the pre-filter comparison (T-312)

# The user's eight conditions (spec) and the engine condition ids that implement each.
EIGHT = (
    ("C1 macro (15m EMA200 + 1H RSI)", ("macro_ema200_15m", "macro_rsi_60m")),
    ("C2 pullback + big candle", ("touch_ema44", "big_candle")),
    ("C3 5m RSI zone + cross", ("rsi_zone", "rsi_cross")),
    ("C4 price vs PDC", ("pdc",)),
    ("C5 volume ratio", ("volume",)),
    ("C6 ATR floor", ("atr",)),
    ("C7 09:30-14:30 window", ("window",)),
    ("C8 30-min cooldown", ("cooldown",)),
)
DEFAULT_DATA_DIRS = (
    MIA_ROOT / "replay_lab" / "data" / "minute_history" / "minute",
    MIA_ROOT.parent.parent / "Market Inteli Assist" / "replay_lab" / "data" / "minute_history" / "minute",
)


# --- pure helpers (unit-tested) ------------------------------------------------------------------------------------------
def wilson(k: int, n: int, z: float = 1.959964) -> tuple[Optional[float], Optional[float]]:
    """Wilson score interval for a binomial proportion (95% by default). (None, None) when n == 0."""
    if n <= 0:
        return None, None
    p = k / n
    d = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def measure_outcome(side: str, entry: float, invalidation: float, minutes: Sequence[Bar],
                    targets: Sequence[float] = TARGETS_R) -> dict:
    """Outcome of one signal on the underlying.

    ``minutes``: the CLOSED 1m bars after the trigger bar's close and before the 14:30 exit, oldest first. The stop sits at
    ``invalidation`` (R = |entry - invalidation|); a target is hit when the bar's high (CE) / low (PE) reaches
    entry +/- t*R. A bar that touches both the stop and a target is AMBIGUOUS and counts as the stop (the user's rule).
    No bar after the trigger -> ``NO_BARS``; R <= 0 -> ``DEGENERATE_R`` (both excluded from rates).
    MAE/MFE are in R over the holding path to the stop or the time exit (targets do not truncate it); the stop bar's own
    favourable excursion is not counted (conservative) and MAE is clipped at -1R (the exit is assumed AT the stop).
    """
    s = 1 if side == "CE" else -1
    r = abs(entry - invalidation)
    base: dict = {"side": side, "r_price": r}
    if r <= 0 or (s > 0 and invalidation > entry) or (s < 0 and invalidation < entry):
        return {**base, "status": "DEGENERATE_R", "targets": {}, "mae_r": None, "mfe_r": None, "minutes_to_stop": None}
    if not minutes:
        return {**base, "status": "NO_BARS", "targets": {}, "mae_r": None, "mfe_r": None, "minutes_to_stop": None}
    t0 = to_ist(minutes[0].ts_open)
    close_ts = t0  # elapsed minutes are measured from the first post-trigger bar's open == trigger close

    def elapsed(b: Bar) -> float:
        return (to_ist(b.ts_open) + timedelta(minutes=1) - close_ts).total_seconds() / 60.0

    stop = invalidation
    tgt_price = {t: entry + s * t * r for t in targets}
    res: dict = {t: None for t in targets}
    mae = 0.0
    mfe = 0.0
    stop_bar: Optional[Bar] = None
    last: Optional[Bar] = None
    for b in minutes:
        last = b
        stop_hit = (b.l <= stop) if s > 0 else (b.h >= stop)
        for t in targets:
            if res[t] is not None:
                continue
            hit = (b.h >= tgt_price[t]) if s > 0 else (b.l <= tgt_price[t])
            if stop_hit:                                   # stop first or ambiguous: stop
                res[t] = ("STOP", -1.0, elapsed(b), "ambiguous" if hit else "clean")
            elif hit:
                res[t] = ("TARGET", float(t), elapsed(b), "clean")
        if stop_hit:
            stop_bar = b
            mae = -1.0
            break
        mfe = max(mfe, s * ((b.h if s > 0 else b.l) - entry) / r)
        mae = min(mae, s * ((b.l if s > 0 else b.h) - entry) / r)
    mtm = s * (last.c - entry) / r if last is not None else 0.0
    out_targets = {}
    for t in targets:
        v = res[t]
        if v is None:
            out_targets[t] = {"outcome": "TIME", "r": mtm, "minutes": elapsed(last), "ambiguous": False}
        else:
            out_targets[t] = {"outcome": v[0], "r": v[1], "minutes": v[2], "ambiguous": v[3] == "ambiguous"}
    return {**base, "status": "OK", "targets": out_targets, "mae_r": max(mae, -1.0), "mfe_r": mfe,
            "minutes_to_stop": elapsed(stop_bar) if stop_bar is not None else None, "time_exit_mtm_r": mtm}


def summarize_outcomes(rows: Iterable[dict], target: float) -> dict:
    """Counts, Wilson interval of the hit rate, mean R for one target over signals with a measurable outcome."""
    n = wins = stops = time_x = amb = 0
    rs: list[float] = []
    tmin: list[float] = []
    for row in rows:
        o = row["outcome"]
        if o["status"] != "OK":
            continue
        t = o["targets"].get(str(target)) or o["targets"].get(target)   # report rows use str keys (JSON-safe)
        n += 1
        rs.append(t["r"])
        if t["outcome"] == "TARGET":
            wins += 1
            tmin.append(t["minutes"])
        elif t["outcome"] == "STOP":
            stops += 1
            amb += 1 if t["ambiguous"] else 0
        else:
            time_x += 1
    lo, hi = wilson(wins, n)
    return {"n": n, "wins": wins, "stops": stops, "ambiguous_stops": amb, "time_exits": time_x,
            "hit_rate": (wins / n) if n else None, "wilson_lo": lo, "wilson_hi": hi,
            "mean_r": (sum(rs) / n) if n else None, "median_r": statistics.median(rs) if rs else None,
            "median_min_to_target": statistics.median(tmin) if tmin else None}


# --- per-symbol replay ---------------------------------------------------------------------------------------------------
@dataclass
class SymbolResult:
    symbol: str
    has_volume: bool = False
    n_1m: int = 0
    first_day: Optional[str] = None
    last_day: Optional[str] = None
    sessions: list = field(default_factory=list)              # all session ids in the file
    warm_sessions: list = field(default_factory=list)         # sessions fully warm at the first window bar
    first_warm_session: Optional[str] = None
    signals: list = field(default_factory=list)               # dict rows
    armed: Counter = field(default_factory=Counter)           # by side
    armed_same_bar_trigger: int = 0
    armed_triggered: int = 0
    disarm: Counter = field(default_factory=Counter)          # reason class -> n
    still_armed_at_end: int = 0
    eval_bars: Counter = field(default_factory=Counter)       # stage -> evaluated bar count
    fail_hist: dict = field(default_factory=lambda: defaultdict(Counter))      # stage -> {n_failing: bars}
    single_fail: dict = field(default_factory=lambda: defaultdict(Counter))    # stage -> {cond id: bars}
    marginal_fail: dict = field(default_factory=lambda: defaultdict(Counter))  # stage -> {cond id: bars}
    unknown: dict = field(default_factory=lambda: defaultdict(Counter))        # stage -> {cond id: bars}
    blocked: Counter = field(default_factory=Counter)         # WARMUP / DATA_GAP / COOLDOWN / MAX_SIGNALS bars in window
    both_sides_armed: int = 0
    scan: dict = field(default_factory=dict)                  # session -> {"10:15"/"14:30": {"chg", "tags"}} (not in the digest)

    def digest_payload(self) -> dict:
        return {
            "symbol": self.symbol, "has_volume": self.has_volume, "n_1m": self.n_1m, "sessions": self.sessions,
            "warm_sessions": self.warm_sessions, "signals": self.signals, "armed": dict(self.armed),
            "armed_same_bar_trigger": self.armed_same_bar_trigger, "armed_triggered": self.armed_triggered,
            "disarm": dict(self.disarm), "still_armed_at_end": self.still_armed_at_end,
            "eval_bars": dict(self.eval_bars),
            "fail_hist": {k: dict(v) for k, v in self.fail_hist.items()},
            "single_fail": {k: dict(v) for k, v in self.single_fail.items()},
            "marginal_fail": {k: dict(v) for k, v in self.marginal_fail.items()},
            "unknown": {k: dict(v) for k, v in self.unknown.items()},
            "blocked": dict(self.blocked), "both_sides_armed": self.both_sides_armed,
        }


def _disarm_class(reason: str) -> str:
    r = reason.upper()
    if r.startswith("WINDOW_CLOSED"):
        return "window closed (14:30 reached)"
    if r.startswith("NEW_SESSION"):
        return "new session reset"
    if "MACRO TREND LOST" in r:
        return "macro trend lost (15m EMA200 / 1H RSI flipped)"
    if "MACRO TREND UNKNOWN" in r:
        return "macro trend unknown"
    if "PRICE INVALIDATED" in r:
        return "price closed beyond EMA44 by more than the invalidation ATR"
    if "DISARM LEVEL" in r:
        return "RSI beyond the disarm level"
    if "WITHOUT A TRIGGER" in r:
        return "armed longer than armed_max_bars"
    return "other: " + reason[:40]


def _stage_diag(res: SymbolResult, stage: str, evs: list) -> None:
    """Binding-constraint bookkeeping for one bar: the side nearest to firing is the candidate (fewest failing conditions,
    ties -> CE); the conditions that are not satisfied (False OR unknown) are its failing set."""
    best = None
    for ev in evs:
        failing = [c.id for c in ev.conditions if c.ok is not True]
        if best is None or len(failing) < len(best[1]):
            best = (ev, failing)
    ev, failing = best
    res.eval_bars[stage] += 1
    res.fail_hist[stage][len(failing)] += 1
    if len(failing) == 1:
        res.single_fail[stage][failing[0]] += 1
    for cid in failing:
        res.marginal_fail[stage][cid] += 1
    for cid in ev.unknown:
        res.unknown[stage][cid] += 1


def run_symbol(symbol: str, bars_1m: list[Bar], cfg, eval_sessions: Optional[set] = None) -> SymbolResult:
    """Replay one symbol. ``eval_sessions`` (ISO dates) limits evaluation/diagnostics/signals; earlier sessions still warm up
    the indicators and still step the state machine so cooldown/arming behave as live."""
    return run_symbol_variants(symbol, bars_1m, {"": cfg}, eval_sessions)[""]


def run_symbol_variants(symbol: str, bars_1m: list[Bar], cfgs: dict, eval_sessions: Optional[set] = None) -> dict:
    """Replay one symbol through SEVERAL configs that differ only in ``scanner.prefilter`` (T-312) and/or ``candidate_filters``
    (T-303): the bars, indicators and price-action tracker are computed once, each variant has its own state machine and result.
    -> {variant name: SymbolResult}."""
    names = list(cfgs)
    cfg = cfgs[names[0]]
    for other in names[1:]:                     # the variants may differ ONLY in the pre-filter block
        a, b = cfg.as_dict(), cfgs[other].as_dict()
        for d in (a, b):
            d["scanner"] = dict(d["scanner"], prefilter=None)
            d["candidate_filters"] = None
        if a != b:
            raise ValueError("replay variants may differ only in scanner.prefilter and candidate_filters")
    results = {n: SymbolResult(symbol=symbol) for n in names}
    ind = cfg.rules.indicators
    rules = cfg.rules
    k = cfg.warmup.bars_multiple
    for res in results.values():
        res.n_1m = len(bars_1m)
        res.has_volume = any(b.v > 0 for b in bars_1m)
    if not bars_1m:
        return results
    has_volume = results[names[0]].has_volume

    by_day: dict[date, list[Bar]] = defaultdict(list)
    for b in sorted({to_ist(x.ts_open): x for x in bars_1m if bars_mod.in_session(to_ist(x.ts_open))}.values(),
                    key=lambda x: x.ts_open):
        by_day[to_ist(b.ts_open).date()].append(b)
    days = sorted(by_day)
    day_ts = {d: [to_ist(b.ts_open) for b in by_day[d]] for d in days}
    for res in results.values():
        res.sessions = [d.isoformat() for d in days]
        res.first_day, res.last_day = res.sessions[0], res.sessions[-1]
    last_close = {d: by_day[d][-1].c for d in days}
    prev_day = {d: (days[i - 1] if i else None) for i, d in enumerate(days)}

    flat = [b for d in days for b in by_day[d]]
    b5 = bars_mod.aggregate(flat, "5m")
    b15 = bars_mod.aggregate(flat, "15m")
    b60 = bars_mod.aggregate(flat, "60m")
    ind5 = IndicatorSeries("5m", tuple(ind.ema), ind.rsi, ind.atr, ind.vol_ma, k)
    ind15 = IndicatorSeries("15m", (200,), ind.rsi, ind.atr, ind.vol_ma, k)
    ind60 = IndicatorSeries("60m", (), ind.rsi, ind.atr, ind.vol_ma, k)
    n_look = int(rules.pullback.arm_lookback_bars) + 1
    recent5: deque = deque(maxlen=n_look)
    i15 = i60 = 0
    states = {n: SymbolState(symbol=symbol) for n in names}
    exit_t = TIME_EXIT
    warm_days: set = set()
    tracker = scanner_mod.DayTracker(cfg.scanner)      # price-action facts of the day from CLOSED bars (shared by all variants)
    tracker_day: Optional[date] = None
    j = 0                                             # next 1m bar of the day not yet fed to the tracker
    need_rvol = any(c.candidate_filters.rvol.enabled for c in cfgs.values())
    profile_day: Optional[date] = None
    profile = None                                    # time-of-day volume profile from the sessions BEFORE the current day (T-303)

    for bar5 in b5:
        close = to_ist(bar5.ts_open) + timedelta(minutes=BAR_MINUTES)
        while i15 < len(b15) and bucket_end(to_ist(b15[i15].ts_open), "15m") <= close:
            ind15.push(b15[i15])
            i15 += 1
        while i60 < len(b60) and bucket_end(to_ist(b60[i60].ts_open), "60m") <= close:
            ind60.push(b60[i60])
            i60 += 1
        snap = ind5.push(bar5)
        prev = recent5[-1] if recent5 else None
        recent5.append(bar5)
        day = close.date()
        sess = day.isoformat()
        pd = prev_day.get(day)
        pdc = last_close[pd] if pd is not None else None
        # price-action tracker: PDH/PDL of the previous session, today's CLOSED 1m bars up to this 5m close, then the 5m bar
        if tracker_day != day:
            tracker_day, j = day, 0
            tracker.reset(day, max(b.h for b in by_day[pd]) if pd is not None else None,
                          min(b.l for b in by_day[pd]) if pd is not None else None)
        today_1m = by_day[day]
        while j < len(today_1m) and to_ist(today_1m[j].ts_open) + timedelta(minutes=1) <= close:
            tracker.on_1m(today_1m[j])
            j += 1
        tracker.on_5m(bar5)
        tags = scanner_mod.tags_for(tracker, price=bar5.c, pdh=tracker.pdh, pdl=tracker.pdl)
        tags_known = tracker.pdh is not None or tracker.orb_formed
        s15, s60 = ind15.snapshots(1), ind60.snapshots(1)
        base_ctx = MarketContext(
            symbol=symbol, ts_close=close, bar5=bar5, prev5=prev, snaps5=ind5.snapshots(n_look),
            snap15=s15[-1] if s15 else None, snap60=s60[-1] if s60 else None, pdc=pdc,
            bars5=tuple(recent5), gap_open=False, volume_known=has_volume)
        in_eval = eval_sessions is None or sess in eval_sessions
        in_window = window_open(close, rules)
        warm_all = bool(snap.warm and base_ctx.snap15 is not None and base_ctx.snap15.warm
                        and base_ctx.snap60 is not None and base_ctx.snap60.warm)
        if in_window and warm_all:
            warm_days.add(sess)
        if in_eval and close.strftime("%H:%M") in SCAN_SNAPSHOTS and pdc is not None:
            chg = scanner_mod.pct(bar5.c, pdc)
            for res in results.values():
                res.scan.setdefault(sess, {})[close.strftime("%H:%M")] = {"chg": chg, "tags": tags}

        if need_rvol and profile_day != day:
            profile_day = day
            profile = scanner_mod.build_rvol_profile([b for d in days if d < day for b in by_day[d]], day,
                                                     cfg.scanner.rvol_sessions, cfg.scanner.rvol_min_sessions)
        for name in names:
            vcfg, res = cfgs[name], results[name]
            st = states[name]
            pf = scanner_mod.prefilter_for(vcfg.scanner, price=bar5.c, pdc=pdc, tags=tags, tags_known=tags_known)
            fin = filters_mod.build_inputs(vcfg.candidate_filters, today_1m=today_1m, close=close, profile=profile,
                                           pdh=tracker.pdh, pdl=tracker.pdl)
            ctx = replace(base_ctx, prefilter=pf, filters=fin)

            # binding-constraint diagnostics: exactly the states/bars where step() would evaluate the rules
            if in_eval and in_window and warm_all and pdc is not None:
                eff = SymbolState(symbol=symbol, session=sess) if st.session != sess else st
                if eff.state == "COOLDOWN":
                    res.blocked["in COOLDOWN"] += 1
                elif eff.state == "WATCH" and eff.signals_today >= int(rules.cooldown.max_signals_per_symbol_day):
                    res.blocked["MAX_SIGNALS reached"] += 1
                elif eff.state == "WATCH":
                    _stage_diag(res, "WATCH", [evaluate(side, ctx, eff, rules) for side in ("CE", "PE")])
                elif eff.state == "ARMED":
                    _stage_diag(res, "ARMED", [evaluate(eff.side, ctx, eff, rules)])
            elif in_eval and in_window and not warm_all:
                res.blocked["WARMUP (indicator not warm)"] += 1

            st, transitions, sig = step(st, ctx, vcfg, emit=in_eval, token=0)
            states[name] = st

            armed_now = [t for t in transitions if t.frm == "WATCH" and t.to == "ARMED"]
            trig = [t for t in transitions if t.to == "TRIGGERED"]
            if in_eval:
                for t in armed_now:
                    res.armed[t.side] += 1
                for t in trig:
                    res.armed_triggered += 1
                    if armed_now:
                        res.armed_same_bar_trigger += 1
                for t in transitions:
                    if t.frm == "ARMED" and t.to == "WATCH":
                        res.disarm[_disarm_class(t.reason)] += 1
                if len(armed_now) > 1:
                    res.both_sides_armed += 1
            if sig is not None and in_eval:
                ts_list = day_ts[day]
                lo = bisect.bisect_left(ts_list, close)
                hi = bisect.bisect_left(ts_list, close.replace(hour=exit_t.hour, minute=exit_t.minute, second=0, microsecond=0))
                after = by_day[day][lo:hi]
                outcome = measure_outcome(sig.side, sig.trigger_close, sig.invalidation, after)
                conds = {c.id: {"ok": c.ok, "value": c.value, "threshold": c.threshold} for c in sig.conditions}
                res.signals.append({
                    "symbol": symbol, "side": sig.side, "session": sig.session, "close_ist": close.strftime("%H:%M"),
                    "close_ts": close.isoformat(), "entry": sig.trigger_close, "invalidation": sig.invalidation,
                    "pdc": sig.pdc, "atr": snap.atr14, "inval_quality": sig.data_quality.get("invalidation_quality"),
                    "conditions": conds, "outcome": _jsonable_outcome(outcome), "signal_id": sig.signal_id,
                    "prefilter": sig.data_quality.get("prefilter")})
    for name in names:
        res = results[name]
        if states[name].state == "ARMED":
            res.still_armed_at_end += 1
        res.warm_sessions = sorted(warm_days)
        res.first_warm_session = res.warm_sessions[0] if res.warm_sessions else None
    return results


def _jsonable_outcome(o: dict) -> dict:
    o = dict(o)
    o["targets"] = {str(k): v for k, v in o.get("targets", {}).items()}
    return o


def _target(row: dict, t: float) -> dict:
    return row["outcome"]["targets"][str(t)]


# --- sanity checks ---------------------------------------------------------------------------------------------------------
def sanity_checks(signals: list[dict], cfg) -> list[tuple[str, bool, str]]:
    ws = tuple(int(x) for x in cfg.rules.window.start.split(":"))
    we = tuple(int(x) for x in cfg.rules.window.end.split(":"))
    cd = float(cfg.rules.cooldown.minutes)
    cap = int(cfg.rules.cooldown.max_signals_per_symbol_day)
    out_of_window = [s for s in signals if not (time(*ws) <= time.fromisoformat(s["close_ist"]) <= time(*we))]
    by: dict = defaultdict(list)
    for s in signals:
        by[s["symbol"]].append(datetime.fromisoformat(s["close_ts"]))
    too_close = 0
    for v in by.values():
        v.sort()
        too_close += sum(1 for a, b in zip(v, v[1:]) if (b - a).total_seconds() / 60.0 < cd)
    per_day = Counter((s["symbol"], s["session"]) for s in signals)
    over_cap = sum(1 for n in per_day.values() if n > cap)
    return [
        (f"no signal outside {cfg.rules.window.start}-{cfg.rules.window.end} (bar close)", not out_of_window,
         f"{len(out_of_window)} violations"),
        (f"no two signals on one symbol closer than {cd:g} min", too_close == 0, f"{too_close} violations"),
        (f"at most {cap} signals per symbol per day", over_cap == 0, f"{over_cap} violations"),
        ("signal ids unique", len({s['signal_id'] for s in signals}) == len(signals), f"{len(signals)} signals"),
    ]


# --- report ----------------------------------------------------------------------------------------------------------------
def _pct(x: Optional[float], d: int = 1) -> str:
    return "n/a" if x is None else f"{x * 100:.{d}f}%"


def _num(x: Optional[float], d: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{d}f}"


def _table(head: Sequence[str], rows: Sequence[Sequence]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _cond_cells(sig: dict, ratio_min: float) -> list:
    c = sig["conditions"]
    def v(i): return c[i]["value"]
    def th(i): return c[i]["threshold"]
    ema = (v("macro_ema200_15m") / th("macro_ema200_15m") - 1) * 100 if th("macro_ema200_15m") else None
    pdcp = (sig["entry"] / sig["pdc"] - 1) * 100 if sig.get("pdc") else None
    volr = (v("volume") / (th("volume") / ratio_min)) if th("volume") else None
    return [_num(ema, 2) + "%", _num(v("macro_rsi_60m"), 1), _num(v("big_candle"), 2), _num(v("rsi_cross"), 1),
            _num(pdcp, 2) + "%", _num(volr, 2) + "x", _num(sig["atr"], 2)]


def build_report(*, results: list[SymbolResult], cfg, args_line: str, data_dirs: list[str], data_fingerprint: str,
                 yaml_sha: str, rules_json: str, eval_sessions: Optional[list[str]], deterministic: Optional[bool],
                 skipped: list[str], elapsed_s: float) -> str:
    sigs = sorted((s for r in results for s in r.signals), key=lambda s: (s["session"], s["close_ts"], s["symbol"], s["side"]))
    all_sessions = sorted({d for r in results for d in r.sessions})
    warm_any = {d for r in results for d in r.warm_sessions}
    ev_sessions = [d for d in (eval_sessions or all_sessions) if d in warm_any]   # sessions where signals were possible
    n_sym = len(results)
    spans = f"{all_sessions[0]} to {all_sessions[-1]}" if all_sessions else "n/a"
    ratio_min = float(cfg.rules.volume.ratio_min)
    k = cfg.warmup.bars_multiple
    ema_max = max(cfg.rules.indicators.ema)
    out: list[str] = []
    w = out.append
    w("# Signal engine replay over cached 1-minute history (R-084 / T-246) - REPLAY, descriptive only\n")
    w("> **Status: REPLAY data. Not live recommendations. No option P&L, no costs, no slippage. A few weeks of one market "
      "regime is a tiny, autocorrelated sample: nothing here claims an edge, and no parameter was tuned on it.**\n")
    w("## 1. Method\n")
    w("- Code: `mia/signal_engine/replay_report.py` drives the SAME `IndicatorSeries`, `rules.evaluate` and `state.step` "
      "the live service uses. Nothing in `mia/config/signal_engine.yaml` was changed; the defaults below are what ran.")
    w("- Bars: 1-minute history -> 5m / 15m / 1H with `bars.aggregate` (closed bars only, 09:15-anchored, last 1H bucket "
      "15:15-15:30). At every 5m close the engine sees the latest CLOSED 15m snapshot (EMA200) and CLOSED 1H snapshot (RSI), "
      "exactly like `service._on_5m`.")
    w(f"- Warm-up: indicators are pushed bar by bar from the first session in the file; `warm` needs {k} x period bars "
      f"(5m EMA{ema_max}: {k * ema_max} bars, 15m EMA200: {k * 200} bars = about {math.ceil(k * 200 / 25)} sessions, 1H RSI/ATR/vol: "
      f"{k * 20} bars). The state machine blocks (`WARMUP`) until all three are warm - nothing is loosened or fabricated.")
    w("- PDC = last stored 1m close of the previous session in the file (live prefers the tick's previous close; "
      "`bars.check_pdc` cross-checks the two). The first session has no PDC and cannot signal.")
    w("- Volume: stock volume is the 1m volume sum. Indices carry no volume in these files (the live engine borrows the "
      "nearest FUT); here an index without volume has `volume` unknown and can never signal.")
    w("- Outcome (UNDERLYING only): entry = trigger 5m close; stop = the engine's invalidation level (pullback low for CE / "
      "high for PE), R = |entry - stop|; targets at 1R and 1.5R (config-free constants of this report). Only CLOSED 1m bars "
      "after the trigger bar's close and before 14:30 IST are used. A 1m bar touching both stop and target is AMBIGUOUS = "
      "stop. If neither is hit the trade is marked to market in R at the last 1m close before 14:30 (\"TIME\"). MAE/MFE in R "
      "run to the stop or the 14:30 exit (the stop bar's own high is not counted; MAE clipped at -1R). Signals with no bar "
      "after them (14:30 close) or R <= 0 are excluded from rates.")
    w(f"- Hit rates carry the Wilson 95% interval. Signals within one symbol and one day are not independent and many symbols "
      f"move together, so the intervals are optimistic.\n")
    w("## 2. Reproducibility\n")
    w("```")
    w(args_line)
    w("```")
    w(f"- Config file sha256 `{yaml_sha}`; engine `config_hash` (rules+gateway) `{cfg.hash}`.")
    w(f"- Data: {', '.join(f'`{d}`' for d in data_dirs)}; {n_sym} symbol files; fingerprint (sha256 of name:size list) "
      f"`{data_fingerprint}`; sessions in files {spans} ({len(all_sessions)}).")
    w(f"- Indicator backend: pure Python (`IndicatorSeries.push`). Determinism: " +
      ("each symbol was replayed twice from scratch and the full result digests were IDENTICAL for every symbol."
       if deterministic else ("determinism check NOT RUN." if deterministic is None else "**DETERMINISM CHECK FAILED**.")))
    if skipped:
        w(f"- Skipped (empty/unreadable): {', '.join(skipped)}.")
    w("\nRules block used (from the YAML, UNCALIBRATED except the user-spec values):\n")
    w("```json")
    w(rules_json)
    w("```\n")

    # coverage
    w("## 3. Data coverage\n")
    first_warm = Counter(r.first_warm_session for r in results if r.first_warm_session)
    n_warm_sym = sum(1 for r in results if r.warm_sessions)
    vol_sym = sum(1 for r in results if r.has_volume)
    w(f"- Symbols with data: {n_sym}; with volume: {vol_sym}; fully warm (5m+15m+1H) at some 09:30+ bar: {n_warm_sym}.")
    w(f"- Sessions in the files: {len(all_sessions)} ({spans}). Sessions evaluated for signals: {len(ev_sessions)}.")
    if first_warm:
        fw = sorted(first_warm.items())
        w(f"- The 15m EMA200 needs about {math.ceil(k * 200 / 25)} sessions of warm-up, so the first evaluable session is "
          f"{fw[0][0]} ({fw[0][1]} symbols); every earlier session produced no signal by construction (`WARMUP`, "
          f"counted below), not by market behaviour.")
    else:
        w("- **No symbol had enough history to warm the 15m EMA200 / 1H RSI: zero signals are possible and none are reported.**")
    rows = []
    for d in all_sessions:
        have = sum(1 for r in results if d in r.sessions)
        warm = sum(1 for r in results if d in r.warm_sessions)
        ns = sum(1 for s in sigs if s["session"] == d)
        flag = "" if d in ev_sessions else " (warm-up only)"
        rows.append((d + flag, have, warm, ns))
    w("\n" + _table(["Session", "Symbols with data", "Symbols fully warm", "Signals"], rows) + "\n")

    # results
    w("## 4. Results - signals\n")
    w(f"Total TRIGGERED signals: **{len(sigs)}** (CE {sum(1 for s in sigs if s['side'] == 'CE')}, "
      f"PE {sum(1 for s in sigs if s['side'] == 'PE')}) across {len({s['symbol'] for s in sigs})} symbols and "
      f"{len({s['session'] for s in sigs})} sessions. Evaluable symbol-sessions (warm, in window): "
      f"{sum(len([d for d in r.warm_sessions if d in ev_sessions]) for r in results)}.\n")
    if sigs:
        per_sess = Counter(s["session"] for s in sigs)
        per_sym = Counter(s["symbol"] for s in sigs)
        hour = Counter(s["close_ist"][:2] for s in sigs)
        vals = list(per_sess.values())
        w(f"Per session: min {min(vals)}, median {statistics.median(vals):g}, max {max(vals)} (over sessions with at least one "
          f"signal; {len(ev_sessions) - len(per_sess)} evaluated sessions had none).\n")
        w(_table(["Trigger bar close (hour)", "Signals"], [(f"{h}:00-{h}:59", hour[h]) for h in sorted(hour)]) + "\n")
        top = per_sym.most_common(15)
        w("Per symbol (top 15 of " + str(len(per_sym)) + "): " + ", ".join(f"{s} {n}" for s, n in top) + ".\n")
        rr = [abs(s["entry"] - s["invalidation"]) / s["atr"] for s in sigs if s["atr"]]
        qual = Counter(s["inval_quality"] for s in sigs)
        if rr:
            w(f"Invalidation distance R in ATR units: median {statistics.median(rr):.2f}, min {min(rr):.2f}, max {max(rr):.2f}; "
              f"quality labels: " + ", ".join(f"{k_} {v}" for k_, v in sorted(qual.items(), key=lambda kv: str(kv[0]))) + ".\n")

    w("### Outcomes on the underlying (not option P&L)\n")
    meas = [s for s in sigs if s["outcome"]["status"] == "OK"]
    excl = Counter(s["outcome"]["status"] for s in sigs if s["outcome"]["status"] != "OK")
    w(f"Measurable signals: {len(meas)} of {len(sigs)}" + (f" (excluded: {dict(excl)})" if excl else "") + ".\n")
    rows = []
    for label, sub in (("all", meas), ("CE", [s for s in meas if s["side"] == "CE"]), ("PE", [s for s in meas if s["side"] == "PE"])):
        for t in TARGETS_R:
            m = summarize_outcomes(sub, t)
            rows.append((label, f"{t:g}R", m["n"], m["wins"], m["stops"], m["ambiguous_stops"], m["time_exits"],
                         _pct(m["hit_rate"]), f"{_pct(m['wilson_lo'])} - {_pct(m['wilson_hi'])}", _num(m["mean_r"], 2),
                         _num(m["median_min_to_target"], 0)))
    w(_table(["Set", "Target", "n", "Target first", "Stop first", "of which ambiguous", "Time exit 14:30", "Hit rate",
              "Wilson 95%", "Mean R (gross)", "Median min to target"], rows) + "\n")
    mae = [s["outcome"]["mae_r"] for s in meas]
    mfe = [s["outcome"]["mfe_r"] for s in meas]
    if meas:
        stops = [s["outcome"]["minutes_to_stop"] for s in meas if s["outcome"]["minutes_to_stop"] is not None]
        w(f"MFE (R): median {statistics.median(mfe):.2f}, mean {sum(mfe) / len(mfe):.2f}; MAE (R): median "
          f"{statistics.median(mae):.2f}, mean {sum(mae) / len(mae):.2f}; median minutes to the stop when stopped: "
          f"{_num(statistics.median(stops), 0) if stops else 'n/a'}. Mean R is gross underlying movement: no option premium, "
          f"theta, spread, costs or slippage, so it says nothing about option profitability.\n")

    # armed
    w("## 5. ARMED states that never triggered\n")
    armed_tot = sum(sum(r.armed.values()) for r in results)
    trig_tot = sum(r.armed_triggered for r in results)
    same = sum(r.armed_same_bar_trigger for r in results)
    dis = Counter()
    for r in results:
        dis.update(r.disarm)
    still = sum(r.still_armed_at_end for r in results)
    w(f"WATCH -> ARMED transitions: **{armed_tot}** (CE {sum(r.armed['CE'] for r in results)}, PE {sum(r.armed['PE'] for r in results)}). "
      f"Of those, {trig_tot} reached TRIGGERED ({same} on the same bar that armed them), {sum(dis.values())} were disarmed, "
      f"{still} still armed at the end of the data. Armed -> trigger conversion: {_pct(trig_tot / armed_tot if armed_tot else None)}.\n")
    if dis:
        w(_table(["Why an ARMED setup ended without a trigger", "Count"], sorted(dis.items(), key=lambda kv: (-kv[1], kv[0]))) + "\n")
    both = sum(r.both_sides_armed for r in results)
    if both:
        w(f"Bars where both sides armed at once (state machine refuses to arm): {both}.\n")

    # binding constraints
    w("## 6. Binding constraints (calibration aid, descriptive)\n")
    w("For every evaluated 5m bar (in window, all indicators warm, PDC known, state WATCH or ARMED, not in cooldown) the side "
      "nearest to firing is chosen (fewest conditions not satisfied; ties -> CE). \"Only failing\" counts the bars on which that "
      "condition was the single unsatisfied one while the other ten engine conditions held. A condition that is UNKNOWN "
      "(missing input) counts as not satisfied, as in the engine. The 8 user conditions map to the 11 engine ids "
      "(C1 = macro_ema200_15m + macro_rsi_60m, C2 = touch_ema44 + big_candle, C3 = rsi_zone + rsi_cross). "
      "Window and cooldown cannot fail here by construction.\n")
    for stage in ("WATCH", "ARMED"):
        n_eval = sum(r.eval_bars[stage] for r in results)
        if not n_eval:
            w(f"**{stage}**: no evaluated bars.\n")
            continue
        single, marg, unk = Counter(), Counter(), Counter()
        hist = Counter()
        for r in results:
            single.update(r.single_fail.get(stage, {}))
            marg.update(r.marginal_fail.get(stage, {}))
            unk.update(r.unknown.get(stage, {}))
            for kk, vv in r.fail_hist.get(stage, {}).items():
                hist[int(kk)] += vv
        w(f"**{stage}** stage - {n_eval:,} evaluated bars. Bars by number of unsatisfied conditions: "
          + ", ".join(f"{kk}: {hist[kk]:,}" for kk in sorted(hist)[:8]) + ".\n")
        rows = []
        for cid in (*CONDITION_ORDER, *(("prefilter",) if "prefilter" in marg or "prefilter" in single else ())):
            if cid in ("window", "cooldown"):
                continue
            rows.append((cid, f"{marg[cid]:,}", _pct(marg[cid] / n_eval), f"{single[cid]:,}", _pct(single[cid] / n_eval, 2),
                         f"{unk[cid]:,}"))
        rows.sort(key=lambda r_: -int(r_[3].replace(",", "")))
        w(_table(["Condition", "Unsatisfied bars", "Share of bars", "Only failing (binding)", "Share", "Unknown"], rows) + "\n")
    blocked = Counter()
    for r in results:
        blocked.update(r.blocked)
    if blocked:
        w("Bars in the window not evaluated: " + ", ".join(f"{k_} {v:,}" for k_, v in sorted(blocked.items())) + ".\n")

    # sanity
    w("## 7. Sanity checks\n")
    checks = sanity_checks(sigs, cfg)
    w(_table(["Check", "Result", "Detail"], [(n, "PASS" if ok else "**FAIL**", d) for n, ok, d in checks]) + "\n")
    w(f"Replay of the whole data set twice from scratch gave " + ("identical" if deterministic else ("not-checked" if deterministic is None else "DIFFERENT"))
      + " per-symbol result digests.\n")

    # listing
    max_list = 60
    w(f"## 8. Signal list ({'all' if len(sigs) <= max_list else f'first {max_list} of {len(sigs)}'})\n")
    w("Condition cells: close vs 15m EMA200 (%), 1H RSI, big-candle body in ATR, 5m RSI after the cross, close vs PDC (%), "
      "volume ratio to its 20-bar average, 5m ATR. All eight user conditions held for every row (that is what TRIGGERED means); "
      "the engine's full per-condition values are in the replay rows (`--signals-csv`).\n")
    rows = []
    for s in sigs[:max_list]:
        o = s["outcome"]
        t1 = o["targets"].get("1.0", {}) if o["status"] == "OK" else {}
        t15 = o["targets"].get("1.5", {}) if o["status"] == "OK" else {}
        rows.append([s["session"], s["symbol"], s["side"], s["close_ist"], _num(s["entry"]), _num(s["invalidation"]),
                     *_cond_cells(s, ratio_min), t1.get("outcome", o["status"]), t15.get("outcome", o["status"]),
                     _num(o.get("mfe_r"), 2), _num(o.get("mae_r"), 2)])
    if rows:
        w(_table(["Session", "Symbol", "Side", "Close", "Entry", "Stop", "vs EMA200", "1H RSI", "Body ATR", "RSI5", "vs PDC",
                  "Vol x", "ATR", "1R", "1.5R", "MFE R", "MAE R"], rows) + "\n")

    w("## 9. Limitations\n")
    for line in (
        "Underlying movement only: no option premium, delta/gamma/theta/IV, spreads, costs or slippage. Option P&L after costs is NOT computed.",
        f"Short, single-regime sample ({len(ev_sessions)} evaluated sessions); signals cluster on the same days across correlated symbols; "
        "intervals assume independence and are therefore too narrow.",
        "Index signals are impossible here (no volume in the files); live uses FUT volume. Stock-only.",
        "PDC comes from the stored previous 1m close; live uses the tick's previous close. Corporate-action days may differ.",
        "Minutes without trades are absent from Kite history; no gap handling beyond what `aggregate` does. The live `gap_open` "
        "and reconciliation paths are not exercised.",
        "Stop/target fills are idealised at the exact level; the 1m bar order inside a minute is unknown (ambiguous = stop).",
        "Parameters are UNCALIBRATED. They were not tuned on this sample; any later tuning needs a holdout.",
        "Data window ends at the last archived nightly file; sessions after that are not included.",
    ):
        w(f"- {line}")
    w("\n**The signal family stays UNPROVEN and held by the backtest gate (`backtest_gate.mode: shadow`, "
      "`HOLD UNPROVEN_FAMILY`). This replay changes nothing about that.**")
    return "\n".join(out).rstrip() + "\n"


# --- driver ----------------------------------------------------------------------------------------------------------------
def find_data_dir(explicit: Optional[str]) -> Path:
    cands = [Path(explicit)] if explicit else ([Path(os.environ["MIA_MINUTE_HISTORY_DIR"])]
                                              if os.environ.get("MIA_MINUTE_HISTORY_DIR") else list(DEFAULT_DATA_DIRS))
    for c in cands:
        try:
            if c.is_dir() and any(c.glob("*.json")):
                return c
        except OSError:
            continue
    raise SystemExit("no readable minute_history/minute directory found; pass --data-dir (tried: "
                     + ", ".join(str(c) for c in cands) + ")")


def fingerprint(files: Sequence[Path]) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(f"{f.name}:{f.stat().st_size}\n".encode())
    return h.hexdigest()[:16]


def _digest(res: SymbolResult) -> str:
    return hashlib.sha256(json.dumps(res.digest_payload(), sort_keys=True, default=str).encode()).hexdigest()


# --- T-312: pre-filter comparison ---------------------------------------------------------------------------------------------
VARIANTS = (("off", "pre-filter OFF (scanner.prefilter.enabled=false)", False, False),
            ("on", "pre-filter ON (CE only while Rising, PE only while Falling)", True, False),
            ("on_tag", "pre-filter ON + require_tag (also BREAKOUT_PDH/ORB_UP for CE, BREAKDOWN_PDL/ORB_DOWN for PE)", True, True))
DEFAULT_COMPARE_OUT = "docs/reviews/2026-10/10-prefilter-replay.md"


def variant_configs(cfg) -> dict:
    """{name: Config} differing ONLY in scanner.prefilter (enabled / require_tag); everything else is the file's values."""
    from .config import parse_config
    out = {}
    for name, _label, enabled, require_tag in VARIANTS:
        raw = cfg.as_dict()
        raw["scanner"]["prefilter"] = dict(raw["scanner"]["prefilter"], enabled=enabled, require_tag=require_tag)
        out[name] = parse_config(raw, cfg.source)
    return out


# --- T-303: candidate-filter comparison (each filter off / on on the SAME data; nothing is tuned or enabled) ----------------------
FILTER_VARIANTS = (("off", "all candidate filters OFF (the committed default)", {}),
                   ("vwap", "VWAP side only", {"vwap_side": {"enabled": True}}),
                   ("pdh_pdl", "PDH/PDL proximity only", {"pdh_pdl": {"enabled": True}}),
                   ("rvol", "relative-volume minimum only", {"rvol": {"enabled": True}}),
                   ("all", "all three filters on", {"vwap_side": {"enabled": True}, "pdh_pdl": {"enabled": True},
                                                    "rvol": {"enabled": True}}))
DEFAULT_FILTER_OUT = "docs/reviews/2026-10/14-candidate-filters-replay.md"


def filter_variant_configs(cfg) -> dict:
    """{name: Config} differing ONLY in ``candidate_filters.*.enabled``; the thresholds are the file's values (never tuned here)."""
    from .config import parse_config
    out = {}
    for name, _label, on in FILTER_VARIANTS:
        raw = cfg.as_dict()
        cf = {k: dict(v, enabled=False) for k, v in raw["candidate_filters"].items()}
        for k, v in on.items():
            cf[k]["enabled"] = v["enabled"]
        raw["candidate_filters"] = cf
        out[name] = parse_config(raw, cfg.source)
    return out


def build_filter_report(*, variants: dict, cfg, args_line: str, data_dir: str, data_fingerprint: str, n_files: int,
                        all_sessions: Sequence[str]) -> str:
    """``variants``: {name: [SymbolResult]} from ``run_symbol_variants``. Pure formatting; one line per variant + the difference to off."""
    sigs = {n: sorted((s for r in rs for s in r.signals), key=lambda s: (s["session"], s["close_ts"], s["symbol"], s["side"]))
            for n, rs in variants.items()}
    cf = cfg.candidate_filters
    out: list[str] = []
    w = out.append
    w("# Candidate filters replay (T-303) - REPLAY, descriptive only\n")
    w("> **Status: REPLAY data. Not live recommendations. UNPROVEN family, UNCALIBRATED thresholds, underlying only, no costs. "
      "Nothing was tuned or enabled by this report; it describes what each optional filter would have removed on the same data.**\n")
    w("## 1. Method\n")
    w("- One replay (same bars, indicators, rules, state machine and outcome measurement as `08-signal-engine-replay.md`) per variant; "
      "variants differ ONLY in `candidate_filters.*.enabled`:")
    for name, label, _on in FILTER_VARIANTS:
        w(f"  - `{name}`: {label}")
    w(f"- Thresholds (file values, UNCALIBRATED): PDH/PDL proximity {cf.pdh_pdl.proximity_atr:g} ATR, relative volume >= "
      f"{cf.rvol.min_ratio:g}x ({cfg.scanner.rvol_sessions}-session time-of-day profile). Each filter is one more fail-closed trigger "
      "condition (unknown input = not satisfied); arming is unchanged.")
    w("```")
    w(args_line)
    w("```")
    w(f"- Data `{data_dir}` ({n_files} files), fingerprint `{data_fingerprint}`; sessions "
      f"{all_sessions[0] if all_sessions else 'n/a'} to {all_sessions[-1] if all_sessions else 'n/a'} ({len(all_sessions)}).\n")
    w("## 2. Results by variant\n")
    w(_table(["Variant", *STAT_HEAD], [[n, *_stat_cells(sigs[n])] for n, *_ in FILTER_VARIANTS]) + "\n")
    ids_off = {s["signal_id"] for s in sigs["off"]}
    rows = []
    for n, *_ in FILTER_VARIANTS[1:]:
        ids_n = {s["signal_id"] for s in sigs[n]}
        rows.append([f"{n}: removed (only in off)", *_stat_cells([s for s in sigs["off"] if s["signal_id"] not in ids_n])])
        rows.append([f"{n}: added (only in this variant)", *_stat_cells([s for s in sigs[n] if s["signal_id"] not in ids_off])])
    w("### Difference to the unfiltered replay\n")
    w(_table(["Set", *STAT_HEAD], rows) + "\n")
    w("**The family stays UNPROVEN and held by the backtest gate; every filter stays OFF. Samples are small and correlated: no "
      "conclusion about any filter follows from this table.**")
    return "\n".join(out).rstrip() + "\n"


def filter_compare_main(args) -> int:
    t0 = _time.monotonic()
    cfg = load_config(args.config)
    cfgs = filter_variant_configs(cfg)
    data_dir = find_data_dir(args.data_dir)
    files = sorted(data_dir.glob("*.json"))
    if args.symbols:
        want = {s.upper() for s in args.symbols}
        files = [f for f in files if f.stem.upper() in want]
    if not files:
        raise SystemExit("no symbol files selected")
    variants: dict = {name: [] for name in cfgs}
    for f in files:
        bars = load_minute_history(f, date(2100, 1, 1))
        if not bars:
            continue
        eval_sessions: Optional[set] = None
        if args.sessions:
            days_f = sorted({to_ist(b.ts_open).date() for b in bars})
            eval_sessions = {d.isoformat() for d in days_f[-args.sessions:]}
        for name, res in run_symbol_variants(f.stem, bars, cfgs, eval_sessions).items():
            variants[name].append(res)
    all_sessions = sorted({d for r in variants["off"] for d in r.sessions})
    out_arg = args.out or DEFAULT_FILTER_OUT
    cmd = ("python -m signal_engine.replay_report --filter-compare --out " + out_arg
           + (f" --sessions {args.sessions}" if args.sessions else "") + (" --symbols " + " ".join(args.symbols) if args.symbols else ""))
    text = build_filter_report(variants=variants, cfg=cfg, args_line="cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/" + cmd,
                               data_dir=str(data_dir).replace("\\", "/"), data_fingerprint=fingerprint(files), n_files=len(files),
                               all_sessions=all_sessions)
    out = Path(out_arg)
    if not out.is_absolute():
        out = MIA_ROOT.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {out} ({', '.join(f'{n}: {sum(len(r.signals) for r in rs)}' for n, rs in variants.items())} signals, "
          f"{_time.monotonic() - t0:.0f}s)")
    return 0


def _stat_cells(rows: Sequence[dict]) -> list:
    meas = [s for s in rows if s["outcome"]["status"] == "OK"]
    m1, m15 = summarize_outcomes(meas, 1.0), summarize_outcomes(meas, 1.5)
    return [len(rows), sum(1 for s in rows if s["side"] == "CE"), sum(1 for s in rows if s["side"] == "PE"), len(meas),
            f"{_pct(m1['hit_rate'])} ({m1['wins']}/{m1['n']}) [{_pct(m1['wilson_lo'])} - {_pct(m1['wilson_hi'])}]",
            f"{_pct(m15['hit_rate'])} ({m15['wins']}/{m15['n']}) [{_pct(m15['wilson_lo'])} - {_pct(m15['wilson_hi'])}]",
            _num(m1["mean_r"], 3), _num(m15["mean_r"], 3)]


STAT_HEAD = ["Signals", "CE", "PE", "Measurable", "Hit rate to 1R (k/n) [Wilson 95%]", "Hit rate to 1.5R (k/n) [Wilson 95%]",
             "Mean R at 1R", "Mean R at 1.5R"]


def scan_activity(results: Sequence[SymbolResult], sessions: Sequence[str], min_move: float) -> tuple[list, dict]:
    """Per session: how many stocks the scanner would list at 10:15 and 14:30 (Rising / Falling / breakout tags) -> (table rows, totals)."""
    rows = []
    tot = Counter()
    for d in sessions:
        c = Counter()
        for r in results:
            snap = r.scan.get(d)
            if not snap:
                continue
            c["stocks"] += 1
            for tm in SCAN_SNAPSHOTS:
                s = snap.get(tm)
                if not s or s["chg"] is None:
                    continue
                if s["chg"] >= min_move:
                    c[f"rising@{tm}"] += 1
                elif s["chg"] <= -min_move:
                    c[f"falling@{tm}"] += 1
                for tag in ("BREAKOUT_PDH", "BREAKDOWN_PDL", "ORB_UP", "ORB_DOWN"):
                    if tag in s["tags"]:
                        c[f"{tag}@{tm}"] += 1
        if not c["stocks"]:
            continue
        rows.append([d, c["stocks"], c["rising@10:15"], c["falling@10:15"], c["rising@14:30"], c["falling@14:30"],
                     c["BREAKOUT_PDH@14:30"], c["BREAKDOWN_PDL@14:30"], c["ORB_UP@14:30"], c["ORB_DOWN@14:30"]])
        tot.update(c)
        tot["sessions"] += 1
        for key in ("rising@10:15", "falling@10:15", "rising@14:30", "falling@14:30"):
            tot[f"days_{key}"] += 1 if c[key] else 0
    return rows, dict(tot)


def build_prefilter_report(*, variants: dict, cfg, args_line: str, data_dir: str, data_fingerprint: str, yaml_sha: str,
                           n_files: int, all_sessions: Sequence[str], eval_sessions: Sequence[str], symbols_note: str,
                           elapsed_s: float, scan_sessions: Optional[Sequence[str]] = None) -> str:
    """``variants``: {name: [SymbolResult]} (same symbols, same data). Pure formatting + descriptive statistics."""
    sc = cfg.scanner
    sigs = {n: sorted((s for r in rs for s in r.signals), key=lambda s: (s["session"], s["close_ts"], s["symbol"], s["side"]))
            for n, rs in variants.items()}
    out: list[str] = []
    w = out.append
    w("# Price-action pre-filter replay (R-088 / T-312) - REPLAY, descriptive only\n")
    w("> **Status: REPLAY data. Not live recommendations. UNPROVEN family, UNCALIBRATED thresholds. No option P&L, no costs, no "
      "slippage; a few weeks of one market regime. Nothing was tuned: the pre-filter values are the committed defaults. This "
      "report describes what happened; it does not show that the pre-filter improves anything.**\n")
    w("## 1. Method\n")
    w("- The SAME replay (`signal_engine.replay_report`: same bars, `IndicatorSeries`, `rules.evaluate`, `state.step`, outcome "
      "measurement as `08-signal-engine-replay.md`) is run for three configs that differ ONLY in `scanner.prefilter`:")
    for name, label, _e, _t in VARIANTS:
        w(f"  - `{name}`: {label}")
    w(f"- Pre-filter (design `docs/designs/T-310-scanner.md` section 2) on the CLOSED 5m bar: change = (5m close - PDC) / PDC; CE needs "
      f"change >= {scanner_mod.prefilter_min_move(sc):g}%, PE needs <= -{scanner_mod.prefilter_min_move(sc):g}% (`scanner.min_move_pct`, "
      f"UNCALIBRATED). With `require_tag` a CE also needs BREAKOUT_PDH or ORB_UP and a PE BREAKDOWN_PDL or ORB_DOWN, confirmed on CLOSED 5m "
      f"bars (`scanner.confirm_on_close={str(sc.confirm_on_close).lower()}`, opening range = first {sc.orb_minutes} min). Unknown inputs "
      "(no PDC / PDH) = condition not satisfied (fail closed). PDH/PDL/PDC come from the previous session in the file.")
    w("- Outcome measurement unchanged: underlying only, entry = trigger 5m close, stop = engine invalidation, R = |entry - stop|, targets "
      "1R / 1.5R, ambiguous 1m bar = stop, time exit 14:30. Hit rates carry Wilson 95% intervals (signals within a day/symbol are "
      "correlated, so they are optimistic).")
    w("- Each variant has its own state machine (cooldown / arming), so a signal blocked by the pre-filter can change what is armed later "
      "(and the pullback-low stop of a signal with the same id); 'kept' / 'removed' / 'added' below compare signal ids across "
      "variants and use each variant's own outcome rows.")
    w(f"- Evaluated sessions: {len(eval_sessions)}; {symbols_note}. Determinism was NOT re-checked here "
      "(the default replay does that; the tracker is incremental and covered by unit tests).\n")
    w("## 2. Reproducibility\n")
    w("```")
    w(args_line)
    w("```")
    w(f"- Config file sha256 `{yaml_sha}`; data `{data_dir}` ({n_files} files selected), fingerprint `{data_fingerprint}`; sessions in "
      f"files {all_sessions[0] if all_sessions else 'n/a'} to {all_sessions[-1] if all_sessions else 'n/a'} ({len(all_sessions)}).\n")
    w("## 3. Results by variant\n")
    w(_table(["Variant", *STAT_HEAD], [[n, *_stat_cells(sigs[n])] for n, *_ in VARIANTS]) + "\n")
    off, on, tag = sigs["off"], sigs["on"], sigs["on_tag"]
    ids = {n: {s["signal_id"] for s in v} for n, v in sigs.items()}
    w("### Difference to the unfiltered replay\n")
    rows = []
    for n, label in (("on", "pre-filter on"), ("on_tag", "pre-filter on + require_tag")):
        removed = [s for s in off if s["signal_id"] not in ids[n]]
        kept = [s for s in sigs[n] if s["signal_id"] in ids["off"]]     # this variant's own rows (its stop may differ: arming path)
        added = [s for s in sigs[n] if s["signal_id"] not in ids["off"]]
        rows.append([f"{label}: kept (same signal id also in off)", *_stat_cells(kept)])
        rows.append([f"{label}: removed (only in off)", *_stat_cells(removed)])
        rows.append([f"{label}: added (only in this variant)", *_stat_cells(added)])
    w(_table(["Set", *STAT_HEAD], rows) + "\n")
    meas = {n: [s for s in v if s["outcome"]["status"] == "OK"] for n, v in sigs.items()}
    lo_on, hi_on = summarize_outcomes(meas["on"], 1.0)["wilson_lo"], summarize_outcomes(meas["on"], 1.0)["wilson_hi"]
    lo_off, hi_off = summarize_outcomes(meas["off"], 1.0)["wilson_lo"], summarize_outcomes(meas["off"], 1.0)["wilson_hi"]
    if None not in (lo_on, hi_on, lo_off, hi_off):
        overlap = lo_on <= hi_off and lo_off <= hi_on
        w(f"The Wilson 95% intervals of the 1R hit rate for `off` and `on` {'OVERLAP' if overlap else 'do NOT overlap'}; with samples this "
          "small and correlated that cannot support a claim either way.\n")
    # pre-filter evidence of the unfiltered signals: how many would have passed
    pf_off = [s for s in off if s.get("prefilter")]
    if pf_off:
        passed = sum(1 for s in pf_off if s["prefilter"].get("passed"))
        w(f"Of the {len(pf_off)} signals of the unfiltered replay, {passed} would have passed the pre-filter on their trigger bar and "
          f"{len(pf_off) - passed} would not (their PDC condition already requires price on the right side of PDC; the pre-filter adds the "
          f"minimum-move threshold).\n")
    # scanner activity
    scan_rows, tot = scan_activity(variants["off"], list(scan_sessions if scan_sessions is not None else eval_sessions),
                                     float(sc.min_move_pct))
    w("## 4. Scanner list activity (descriptive)\n")
    w(f"At the 10:15 and 14:30 5m closes of each evaluated session, per stock: Rising = change vs PDC >= +{sc.min_move_pct:g}%, Falling = "
      f"<= -{sc.min_move_pct:g}%, plus the breakout / breakdown / ORB tags (closed-bar confirmation). Counts are stocks (not capped at "
      f"top_n={sc.top_n}).\n")
    if scan_rows:
        w(_table(["Session", "Stocks with PDC", "Rising 10:15", "Falling 10:15", "Rising 14:30", "Falling 14:30", "BREAKOUT_PDH 14:30",
                  "BREAKDOWN_PDL 14:30", "ORB_UP 14:30", "ORB_DOWN 14:30"], scan_rows) + "\n")
        n_days = tot.get("sessions", 0)
        w(f"Sessions with at least one stock: {n_days}. Sessions where the Rising list was non-empty at 10:15: {tot.get('days_rising@10:15', 0)}, "
          f"Falling: {tot.get('days_falling@10:15', 0)}; at 14:30: Rising {tot.get('days_rising@14:30', 0)}, Falling {tot.get('days_falling@14:30', 0)}. "
          f"Stock-days Rising at 10:15: {tot.get('rising@10:15', 0)}, Falling: {tot.get('falling@10:15', 0)} (of {tot.get('stocks', 0)} stock-days).\n")
    else:
        w("No evaluated session had a stock with a known PDC.\n")
    w("## 5. Limitations\n")
    for line in ("Underlying movement only, no option premium or costs; the intervals assume independent signals and are too narrow.",
                 "A few weeks of one regime: whether Rising/Falling stocks continue is regime-dependent. No conclusion about the "
                 "pre-filter is drawn here.",
                 "The pre-filter threshold (0.5%) is a common default, not calibrated; any later tuning needs a holdout.",
                 "PDC here is the stored previous 1m close; live prefers the tick's previous close (small differences on corporate-action days).",
                 "Relative volume is not part of the pre-filter and is not replayed (it needs a time-of-day profile; it stays an attribute).",
                 "`require_tag` removes most candidates by construction (a tag needs a breakout beyond PDH/PDL or the opening range)."):
        w(f"- {line}")
    w("\n**The signal family stays UNPROVEN and held by the backtest gate (`backtest_gate.mode: shadow`). This replay changes nothing "
      "about that, and the pre-filter stays observe-only.**")
    return "\n".join(out).rstrip() + "\n"


def compare_main(args) -> int:
    t0 = _time.monotonic()
    cfg = load_config(args.config)
    cfgs = variant_configs(cfg)
    data_dir = find_data_dir(args.data_dir)
    files = sorted(data_dir.glob("*.json"))
    if args.symbols:
        want = {s.upper() for s in args.symbols}
        files = [f for f in files if f.stem.upper() in want]
    if not files:
        raise SystemExit("no symbol files selected")
    variants: dict = {name: [] for name in cfgs}
    for f in files:
        bars = load_minute_history(f, date(2100, 1, 1))
        if not bars:
            continue
        eval_sessions: Optional[set] = None
        if args.sessions:
            days_f = sorted({to_ist(b.ts_open).date() for b in bars})
            eval_sessions = {d.isoformat() for d in days_f[-args.sessions:]}
        for name, res in run_symbol_variants(f.stem, bars, cfgs, eval_sessions).items():
            variants[name].append(res)
    first = variants["off"]
    all_sessions = sorted({d for r in first for d in r.sessions})
    ev_list = all_sessions[-args.sessions:] if args.sessions else all_sessions
    warm_any = {d for r in first for d in r.warm_sessions}
    yaml_path = Path(args.config or os.environ.get("MIA_SIGNAL_ENGINE_CONFIG") or DEFAULT_CONFIG)
    out_arg = args.out or DEFAULT_COMPARE_OUT
    cmd = ("python -m signal_engine.replay_report --prefilter-compare --out " + out_arg
           + (f" --data-dir \"{args.data_dir}\"" if args.data_dir else "")
           + (f" --sessions {args.sessions}" if args.sessions else "")
           + (" --symbols " + " ".join(args.symbols) if args.symbols else ""))
    note = (f"{len(first)} symbols replayed" + (f" (subset: {' '.join(args.symbols)})" if args.symbols else " (all selected files)")
            + (f"; newest {args.sessions} sessions evaluated, earlier ones warm the indicators" if args.sessions else ""))
    text = build_prefilter_report(
        variants=variants, cfg=cfg, args_line="cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/" + cmd,
        data_dir=str(data_dir).replace("\\", "/"), data_fingerprint=fingerprint(files),
        yaml_sha=hashlib.sha256(yaml_path.read_bytes()).hexdigest()[:16], n_files=len(files), all_sessions=all_sessions,
        eval_sessions=[d for d in ev_list if d in warm_any], symbols_note=note, elapsed_s=_time.monotonic() - t0, scan_sessions=ev_list)
    out = Path(out_arg)
    if not out.is_absolute():
        out = MIA_ROOT.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {out} ({', '.join(f'{n}: {sum(len(r.signals) for r in rs)}' for n, rs in variants.items())} signals, "
          f"{_time.monotonic() - t0:.0f}s)")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", help="markdown report path (required unless --prefilter-compare)")
    ap.add_argument("--data-dir", help="directory holding <SYMBOL>.json minute files (read-only)")
    ap.add_argument("--config", help="signal_engine.yaml (default: mia/config/signal_engine.yaml)")
    ap.add_argument("--sessions", type=int, help="evaluate only the newest N sessions (earlier ones still warm up)")
    ap.add_argument("--symbols", nargs="*", help="restrict to these symbols")
    ap.add_argument("--signals-csv", help="optional path for the full per-signal rows (not part of the committed report)")
    ap.add_argument("--no-determinism-check", action="store_true", help="skip the second replay of each symbol")
    ap.add_argument("--prefilter-compare", action="store_true",
                    help="T-312: replay the SAME data with the pre-filter off / on / on + require_tag and write the comparison "
                         "report to --out (default docs/reviews/2026-10/10-prefilter-replay.md)")
    ap.add_argument("--filter-compare", action="store_true",
                    help="T-303: replay the SAME data with each optional candidate filter off / on and write the comparison "
                         "report to --out (default docs/reviews/2026-10/14-candidate-filters-replay.md). Does not tune or enable anything.")
    args = ap.parse_args(argv)
    if args.filter_compare:
        return filter_compare_main(args)
    if args.prefilter_compare:
        return compare_main(args)
    if not args.out:
        ap.error("--out is required")

    t0 = _time.monotonic()
    cfg = load_config(args.config)
    data_dir = find_data_dir(args.data_dir)
    files = sorted(data_dir.glob("*.json"))
    if args.symbols:
        want = {s.upper() for s in args.symbols}
        files = [f for f in files if f.stem.upper() in want]
    if not files:
        raise SystemExit("no symbol files selected")

    skipped: list[str] = []
    results: list[SymbolResult] = []
    deterministic: Optional[bool] = None if args.no_determinism_check else True
    for f in files:                                    # one file in memory at a time
        bars = load_minute_history(f, date(2100, 1, 1))
        if not bars:
            skipped.append(f.stem)
            continue
        eval_sessions: Optional[set] = None
        if args.sessions:                              # newest N sessions of this file; earlier ones only warm up
            days_f = sorted({to_ist(b.ts_open).date() for b in bars})
            eval_sessions = {d.isoformat() for d in days_f[-args.sessions:]}
        res = run_symbol(f.stem, bars, cfg, eval_sessions)
        if not args.no_determinism_check:
            if _digest(res) != _digest(run_symbol(f.stem, bars, cfg, eval_sessions)):
                deterministic = False
        results.append(res)
    all_sessions = sorted({d for r in results for d in r.sessions})
    ev_list = all_sessions[-args.sessions:] if args.sessions else None

    yaml_path = Path(args.config or os.environ.get("MIA_SIGNAL_ENGINE_CONFIG") or DEFAULT_CONFIG)
    yaml_sha = hashlib.sha256(yaml_path.read_bytes()).hexdigest()[:16]
    rules_json = json.dumps(cfg.as_dict()["rules"], indent=2, sort_keys=True, default=str)
    cmd = ("python -m signal_engine.replay_report --out " + args.out
           + (f" --data-dir \"{args.data_dir}\"" if args.data_dir else "")
           + (f" --sessions {args.sessions}" if args.sessions else "")
           + (" --symbols " + " ".join(args.symbols) if args.symbols else ""))
    text = build_report(results=results, cfg=cfg, args_line="cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/" + cmd,
                        data_dirs=[str(data_dir).replace("\\", "/")],
                        data_fingerprint=fingerprint(files), yaml_sha=yaml_sha, rules_json=rules_json,
                        eval_sessions=ev_list, deterministic=deterministic, skipped=skipped,
                        elapsed_s=_time.monotonic() - t0)
    out = Path(args.out)
    if not out.is_absolute():                          # relative paths are repository-root relative (docs/reviews/...)
        out = MIA_ROOT.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    if args.signals_csv:
        import csv
        with open(args.signals_csv, "w", encoding="utf-8", newline="") as fh:
            wtr = csv.writer(fh)
            wtr.writerow(["session", "symbol", "side", "close_ist", "entry", "invalidation", "signal_id"]
                         + [f"{c}:{f}" for c in CONDITION_ORDER for f in ("ok", "value")] + ["status", "r_1.0", "r_1.5", "mae_r", "mfe_r"])
            for r in results:
                for s in r.signals:
                    o = s["outcome"]
                    wtr.writerow([s["session"], s["symbol"], s["side"], s["close_ist"], s["entry"], s["invalidation"], s["signal_id"]]
                                 + [x for c in CONDITION_ORDER for x in (s["conditions"][c]["ok"], s["conditions"][c]["value"])]
                                 + [o["status"], o["targets"].get("1.0", {}).get("r"), o["targets"].get("1.5", {}).get("r"),
                                    o.get("mae_r"), o.get("mfe_r")])
    print(f"wrote {out} ({sum(len(r.signals) for r in results)} signals, {len(results)} symbols, "
          f"{_time.monotonic() - t0:.0f}s, deterministic={deterministic})")
    return 0 if deterministic is not False else 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
