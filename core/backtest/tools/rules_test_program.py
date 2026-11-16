"""Rules test program (owner 16 Nov 2026: "all ideas, rules and strategies ... must be tested and verified"; committee
17 Nov 2026). RESEARCH ONLY, SIMULATED: no Kite call, no idea, no alert, no order; nothing live reads this.

One runner for the INDEX option-buying rules of the options lane over the stored index history, development sessions
only (``index_study_common.development_windows``: config/backtest.yaml research_split, 2018-01-01 .. 2024-04-25; the
research holdout from 2024-04-30 and its embargo are dropped before any bar is grouped; the lane holdout 16-27 Nov 2026
is not in the store's index history at all, which ends 13 Nov 2026, and is never read).

Triggers are the live rules re-stated on closed 5-minute candles of the index (the live pieces are imported where
they are pure: the scenario judge ``option_lane.scenarios.evaluate.judge`` and its registry from config/ideas.yaml, the
index-expansion ``hits`` / ``legs`` / ``baseline`` / ``own_trend``, the regime classifier ``regime_report.RegimeAt`` on
260 closed NIFTY 5-minute bars, the scenario environment ``regime_state.environment`` rule). Option leg = the backtest's
MODELLED premium (Black-Scholes, engine VIX_PATH IV, dated lot, modelled expiry calendar and strike grid): the
underlying's 1-minute bars mapped bar by bar to premium bars, then ``research.execution.simulate`` (the corrected cost
model: entry pays the measured half-spread, base = mean half-spread + 1 tick, stress = p90 + 2 ticks + late entry, T1
fills only on a trade-through, stop first on an ambiguous bar, dated charges). It is an UNDERLYING-BASED
APPROXIMATION of the option: no real option prices (none exist intraday before Oct 2026), IV from the VIX path model.

    python -m backtest.tools.rules_test_program run --out <dir> [--roots NIFTY,BANKNIFTY] [--rules L1_ROUTER,...]
    python -m backtest.tools.rules_test_program summary --out <dir> [--capital 200000]
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
import sys
import time as _time
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

LABEL = ("SIMULATED research: index option buying after a 5-minute trigger, MODELLED premium (Black-Scholes, VIX_PATH "
         "IV) on the index's 1-minute bars, corrected cost model (measured half-spread, ticks, dated charges), 1 lot, "
         "development sessions 2018-01-01..2024-04-25 only")
ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")
STEP = timedelta(minutes=5)
FIRST_CLOSE = timedelta(minutes=5)          # the first 5-minute close after the open
LAST_TRIGGER = timedelta(minutes=15)        # option_lane.min_minutes_left before the F&O close
TICK = 0.05
MIN_RISK_PCT = 17.5                         # ideas.yaml options.min_risk_pct (read in settings(); default for tests)
MIN_SESSIONS = 3                            # ideas.yaml options.min_sessions_to_expiry
TARGET_R = 1.0                              # T1 of options.targets_r
MIN_PREMIUM = 20.0                          # option_lane.quality.min_premium
REGIME_BARS = 260
WORDS = {"TREND_UP": "uptrend", "TREND_DOWN": "downtrend", "RANGE": "sideways"}


# -- data --
@dataclass(frozen=True)
class Candle:
    at: datetime      # open
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass
class Day:
    day: date
    opened: datetime
    m1: list                 # 1-minute bars (engine Bar), oldest first
    c5: list                 # whole 5-minute candles (Candle), oldest first
    prev: tuple | None       # (high, low, close) of the previous session
    bar_minutes: int = 1     # the interval of ``m1`` (stocks: 5-minute bars; the premium path is priced on them)
    close: datetime | None = None   # the F&O close of the day (shared.session); None = unknown, the day is skipped


_SCHEDULE: dict = {}
UNKNOWN_DAYS: list = []      # sessions skipped because the session owner does not know their F&O close (fail closed)


def fo_open(day: date) -> datetime | None:
    """The F&O open of ``day`` from the one session owner (None: no known session)."""
    import shared.session
    if "s" not in _SCHEDULE:
        _SCHEDULE["s"] = shared.session.load()
    sched = _SCHEDULE["s"]
    return sched.at(day, sched.open_time(day, "FO"))


def fo_close(day: date) -> datetime | None:
    """The F&O close of ``day`` from the one session owner (shared.session: era, special sessions, holidays); None when
    the day has no known session."""
    import shared.session
    if "s" not in _SCHEDULE:
        _SCHEDULE["s"] = shared.session.load()
    sched = _SCHEDULE["s"]
    return sched.at(day, sched.close_time(day, "FO"))


def build_days(m1: list, keep: set[str]) -> list[Day]:
    from shared.contracts.engine_bars import resample
    by: dict[str, list] = defaultdict(list)
    for b in m1:
        s = b.ts.date().isoformat()
        if s in keep:
            by[s].append(b)
    out, prev = [], None
    for s in sorted(by):
        rows = sorted(by[s], key=lambda b: b.ts)
        if len(rows) < 300:
            prev = None if len(rows) < 60 else (max(b.high for b in rows), min(b.low for b in rows), rows[-1].close)
            continue
        opened, close = fo_open(date.fromisoformat(s)), fo_close(date.fromisoformat(s))
        if opened is None or close is None:
            UNKNOWN_DAYS.append(s)
            prev = (max(b.high for b in rows), min(b.low for b in rows), rows[-1].close)
            continue
        opened = opened.astimezone(rows[0].ts.tzinfo)
        # whole 5-minute candles on the session grid from the open: THE resampler (engine_bars.resample) anchored at the
        # open, every minute of a bucket required (a bucket missing a minute is no candle, as live), pre-open bars in none
        c5 = [Candle(k.at, k.open, k.high, k.low, k.close, float(k.volume)) for k in
              resample(rows, 5, opened, open_of=lambda b: b.ts, row_step=timedelta(minutes=1)) if k.at >= opened]
        out.append(Day(date.fromisoformat(s), opened, rows, c5, prev, 1, close))
        prev = (max(b.high for b in rows), min(b.low for b in rows), rows[-1].close)
    return out


class Trend15:
    """ADX, +DI, -DI and EMA fast-slow gap on closed 15-minute candles (session grid), read at any instant."""

    def __init__(self, days: list[Day], adx_period: int = 14, fast: int = 9, slow: int = 20) -> None:
        from shared.contracts import indicators as ind
        rows = []
        for d in days:
            c = d.c5
            for k in range(0, len(c) - 2, 3):
                g = c[k:k + 3]
                if len(g) == 3 and g[0].at == d.opened + (k // 3) * 3 * STEP and g[2].at == g[0].at + 2 * STEP:
                    rows.append((g[2].at + STEP, max(x.high for x in g), min(x.low for x in g), g[2].close))
        self.closed = [r[0] for r in rows]
        h, lo, cl = [r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows]
        self.adx = ind.adx(h, lo, cl, adx_period)
        self.plus, self.minus = ind.dmi(h, lo, cl, adx_period) if rows else ([], [])
        ef, es = ind.ema(cl, fast), ind.ema(cl, slow)
        self.gap = [None if a is None or b is None else a - b for a, b in zip(ef, es)]

    def at(self, t: datetime) -> dict:
        i = bisect.bisect_right(self.closed, t) - 1
        if i < 0:
            return {"adx": None, "plus_di": None, "minus_di": None, "ema_gap": None}
        return {"adx": self.adx[i], "plus_di": self.plus[i], "minus_di": self.minus[i], "ema_gap": self.gap[i],
                "adx_before": self.adx[i - 1] if i else None}


class Regime:
    """The lane's classifier (regime_report.RegimeAt, 260 closed 5-minute bars) on one index's 5-minute bars, its label
    in the owner's words, and the scenario environment (regime_state rule: the label now and 6 closes back)."""

    def __init__(self, bars5: list) -> None:
        from backtest.core.regime_report import RegimeAt
        self.r = RegimeAt(bars5)

    def word(self, at: datetime) -> str:
        return WORDS.get(self.r(at, REGIME_BARS), "unknown")

    def state(self, at: datetime, lookback: int = 6, max_changes: int = 2) -> str:
        rank = {"downtrend": -1, "sideways": 0, "uptrend": 1}
        labels = [self.word(at - k * STEP) for k in range(lookback + 1)]
        cur = labels[0]
        if cur not in rank:
            return "unknown"
        changes = sum(1 for a, b in zip(labels, labels[1:]) if a != b)
        if changes == 0:
            return cur
        if any(x not in rank for x in labels) or changes > max_changes or rank[cur] == rank[labels[-1]]:
            return "uncertain"
        return "bullish_transition" if rank[cur] > rank[labels[-1]] else "bearish_transition"


# -- signals --
@dataclass(frozen=True)
class Signal:
    rule: str
    root: str
    day: date
    close_at: datetime        # the trigger candle's close (the decision instant)
    side: str                 # CE / PE
    spot: float               # the trigger close
    invalidation: float       # the underlying level whose break ends the setup (mapped to the premium stop)
    exit: str = "close"       # "close" = held to the F&O close; "m60" = 60 minutes; "t1330" = clock
    strike: str = "first_otm"
    target: str = "r"         # "r" = TARGET_R x premium risk; "em" = underlying + 1 expected move over the hold
    risk_cap: float | None = None     # premium stop at most this % below entry (variant)
    risk_skip: float | None = None    # skip when the stop is more than this % below entry (variant)
    tags: tuple = ()
    min_sessions: int = MIN_SESSIONS  # the contract's NSE sessions left at entry (H1: more than 10)


def in_window(d: Day, close_at: datetime) -> bool:
    return d.close is not None and d.opened + FIRST_CLOSE <= close_at <= d.close - LAST_TRIGGER


def votes(side: str, t: dict, market_move: float | None, adx_min: float, gap_min: float) -> dict:
    """The router's independent votes on a level row (breakout is the trigger itself, T-3513): adx, ema, market."""
    dsign = 1 if side == "CE" else -1
    out = {}
    if None in (t.get("adx"), t.get("plus_di"), t.get("minus_di")):
        out["adx"] = False
    else:
        out["adx"] = t["adx"] >= adx_min and dsign * (t["plus_di"] - t["minus_di"]) > gap_min
    out["ema"] = t.get("ema_gap") is not None and dsign * t["ema_gap"] > 0
    out["market"] = market_move is not None and dsign * market_move > 0
    return out


ROUTER = {"uptrend": (20, 10), "sideways": (20, 0), "downtrend": (20, 10)}   # ideas.yaml by_regime: (adx_min, min_di_gap)


def market_move(nifty_day: Day | None, close_at: datetime) -> float | None:
    if nifty_day is None:
        return None
    rows = [b for b in nifty_day.m1 if b.ts + timedelta(minutes=1) <= close_at]
    return (rows[-1].close - rows[0].open) / rows[0].open * 100 if rows else None


def level_signals(days: list[Day], root: str, trend: Trend15, regime: Regime, nifty: dict, own_regime: Regime | None,
                  rule: str, router: bool = True, retry: bool = True, need: int = 2, **kw) -> list[Signal]:
    """L1: the first 5-minute close beyond the previous day's high (CE) / low (PE), one alert per side per session;
    with ``router`` the regime router (NIFTY's regime, or ``own_regime``) and 2 of the 3 independent votes (= the live
    3 of 4 with the breakout vote given); ``retry``: a refused trigger is tried again on a later close still beyond the
    level (owner 16 Nov 2026)."""
    out = []
    ranges: list[float] = []
    for d in days:
        atr = statistics.mean(ranges[-14:]) if len(ranges) >= 14 else None
        if d.c5:
            ranges.append(max(x.high for x in d.c5) - min(x.low for x in d.c5))
        if d.prev is None:
            continue
        for side, level, sg in (("CE", d.prev[0], 1), ("PE", d.prev[1], -1)):
            near = None          # the first close within 0.25 x the 14-session mean range of the level (the "watch")
            for c in d.c5:
                close_at = c.at + STEP
                if near is None and atr and abs(c.close - level) <= 0.25 * atr:
                    near = close_at
                if not in_window(d, close_at) or sg * (c.close - level) <= 0:
                    continue
                lag = None if near is None else int((close_at - near).total_seconds() // 60)
                lag_tag = ("lag=cold" if lag is None or lag <= 5 else "lag=<15" if lag < 15 else "lag=15-40" if lag <= 40
                           else "lag=>40")
                if router:
                    word = (own_regime or regime).word(close_at)
                    if word not in ROUTER:
                        if retry:
                            continue
                        break
                    adx_min, gap = ROUTER[word]
                    v = votes(side, trend.at(close_at), market_move(nifty.get(d.day), close_at), adx_min, gap)
                    if sum(v.values()) < need:
                        if retry:
                            continue
                        break
                    tags = (f"regime={word}", lag_tag)
                else:
                    tags = (lag_tag,)
                out.append(Signal(rule, root, d.day, close_at, side, c.close, level, tags=tags, **kw))
                break
    return out


def scenario_book():
    from ideas.ideas.option_lane.scenarios import registry
    from shared.contracts.ideas_params import load_params
    return registry.load(load_params())


class View:
    """The scenario View's reads on one session's closed 5-minute candles (as backtest.tools.bearish_lane_scenarios)."""

    def __init__(self, root, d: Day, upto: int, trend: dict, mm: float | None) -> None:
        self.root, self.day, self.opened, self._c = root, d.day, d.opened, d.c5[:upto + 1]
        self._prev, self._trend, self.at = ((d.prev[0], d.prev[1]) if d.prev else None), trend, d.c5[upto].at + STEP
        self._trend = {**trend, "market_move": mm}

    def candles(self, minutes):
        if int(minutes) != 5:
            raise ValueError("5-minute candles only")
        return self._c

    def session_vwap_now(self):
        return None                          # an index has no volume: VWAP unavailable, skipped as live

    def candle_ema(self, minutes, period):
        from shared.contracts import indicators as ind
        closes = [b.close for b in self.candles(minutes)]
        line = ind.ema(closes, period) if len(closes) >= period else []
        return line[-1] if line else None

    def previous_day(self):
        return self._prev

    def opening_range(self, minutes):
        cut = self.opened + timedelta(minutes=minutes)
        rows = [b for b in self._c if b.at < cut]
        return None if self.at < cut or not rows else (max(b.high for b in rows), min(b.low for b in rows))

    def opening_range_note(self):
        return ""

    def trend(self, s):
        return dict(self._trend)


def scenario_signals(days: list[Day], root: str, trend: Trend15, regime: Regime, nifty: dict, ids: list[str],
                     overrides: dict | None = None, allow_transitions: dict | None = None, own_regime: Regime | None = None,
                     prefix: str = "") -> dict[str, list[Signal]]:
    """Each scenario's SETUPs, gated by the environment state as live (uncertain / unknown / transition = muted unless
    ``allow_transitions`` = the T1 policy's allow table), at most 2 a session per side, one at a time per scenario."""
    from ideas.ideas.option_lane.scenarios.evaluate import SETUP, judge
    book = scenario_book()
    scen = {}
    for sid in ids:
        s = book.scenarios[sid]
        if overrides and sid in overrides:
            s = replace(s, settings={**s.settings, "qualification": {**s.settings["qualification"], **overrides[sid]}})
        scen[sid] = s
    out: dict[str, list[Signal]] = {prefix + sid: [] for sid in ids}
    reg = own_regime or regime
    for d in days:
        count: dict = defaultdict(int)
        busy: dict = {}
        for i in range(len(d.c5)):
            close_at = d.c5[i].at + STEP
            if not in_window(d, close_at):
                continue
            state = reg.state(close_at)
            t = None
            for sid, s in scen.items():
                allowed = state in s.settings["regimes"]
                if not allowed and allow_transitions and sid in allow_transitions.get(state, ()):
                    allowed = True
                if not allowed:
                    continue
                if busy.get(sid) and busy[sid] > close_at:
                    continue
                if t is None:
                    t = trend.at(close_at)
                    view = View(root, d, i, t, market_move(nifty.get(d.day), close_at))
                for side in s.settings["sides"]:
                    if count[(sid, side)] >= 2:
                        continue
                    o = judge(s, view, side)
                    if o.kind != SETUP:
                        continue
                    minutes = int((s.settings.get("exits") or {}).get("time_exit_minutes", 60))
                    count[(sid, side)] += 1
                    busy[sid] = close_at + timedelta(minutes=minutes)
                    out[prefix + sid].append(Signal(prefix + sid, root, d.day, close_at, side, d.c5[i].close,
                                                    float(o.invalidation), exit=f"m{minutes}", strike="first_otm",
                                                    tags=(f"state={state}", f"variant={o.variant}")))
    return out


def expansion_cfg(**over) -> dict:
    from ideas.ideas.option_lane import expansion
    from shared.contracts.ideas_params import load_params
    cfg = expansion.settings(load_params())
    return {**cfg, **over}


def expansion_signals(days: list[Day], root: str, rule: str, cfg: dict, whole_day_baseline: bool = False,
                      **kw) -> list[Signal]:
    """index_expansion: the live hits / legs on the index's own trend and time-of-day baseline; one alert per leg (its
    first hit), at most max_per_side_session per side; held to the close, ATM (its contract rule)."""
    from ideas.ideas.option_lane import expansion as ex
    out = []
    flat5 = []
    for d in days:
        flat5.extend(Candle(c.at, c.open, c.high, c.low, c.close) for c in d.c5)
    starts = [c.at for c in flat5]

    class _B:
        __slots__ = ("ts", "high", "low", "open", "close")

        def __init__(self, c):
            self.ts, self.high, self.low, self.open, self.close = c.at, c.high, c.low, c.open, c.close

    trend_days = Trend15(days, int(cfg["trend_adx_period"]), int(cfg["trend_ema_fast"]), int(cfg["trend_ema_slow"]))
    # own_trend reads the closed 15-minute candles: rebuilt here from Trend15's arrays as a light state function
    for k, d in enumerate(days):
        lo = bisect.bisect_left(starts, d.opened - timedelta(days=12))
        hi = bisect.bisect_left(starts, d.opened)
        prior = [_B(c) for c in flat5[lo:hi]]
        base = ex.baseline(prior, d.day, cfg)
        if whole_day_baseline and base:
            whole = statistics.median([v[0] for v in base.values()])
            base = {slot: (whole, n) for slot, (_, n) in base.items()}

        def trend_at(close_at, _t=trend_days, _c=cfg):
            t = _t.at(close_at)
            state = "NO_STRONG"
            if None not in (t["adx"], t["plus_di"], t["minus_di"], t["ema_gap"]) and t["adx"] >= _c["trend_adx_min"]:
                rising = t.get("adx_before") is not None and t["adx"] >= t["adx_before"]
                if not _c["trend_needs_rising_adx"] or rising:
                    if t["plus_di"] - t["minus_di"] >= _c["trend_di_gap"] and t["ema_gap"] > 0:
                        state = "STRONG_UP"
                    elif t["minus_di"] - t["plus_di"] >= _c["trend_di_gap"] and t["ema_gap"] < 0:
                        state = "STRONG_DOWN"
            return {"state": state}

        candles = [Candle(c.at, c.open, c.high, c.low, c.close) for c in d.c5]
        found = ex.hits(root, 0, candles, base, trend_at, d.opened, cfg)
        for side in ("CE", "PE"):
            n = 0
            for leg in ex.legs(found, candles, side, cfg):
                h = leg[0]
                if n >= int(cfg["max_per_side_session"]) or not in_window(d, h.close_at):
                    continue
                n += 1
                out.append(Signal(rule, root, d.day, h.close_at, side, h.close, h.level, strike="atm",
                                  tags=(f"level={h.level_kind}", f"range_x={h.range_x:.1f}"), **kw))
    return out


# -- new candidate rules (pre-stated here, before any run) --
def orb_retest(days, root, rule, minutes=15, window=6, tol=0.0005):
    """N1: a close beyond the opening range, then within ``window`` candles a candle that trades back to the level
    (within ``tol``) and closes beyond it again: enter on that close; invalidation = the retest candle's extreme."""
    out = []
    for d in days:
        n = minutes // 5
        if len(d.c5) <= n:
            continue
        hi, lo = max(c.high for c in d.c5[:n]), min(c.low for c in d.c5[:n])
        for side, lvl, sg in (("CE", hi, 1), ("PE", lo, -1)):
            brk = next((i for i in range(n, len(d.c5)) if sg * (d.c5[i].close - lvl) > 0), None)
            if brk is None:
                continue
            for j in range(brk + 1, min(brk + 1 + window, len(d.c5))):
                c = d.c5[j]
                touched = (c.low <= lvl * (1 + tol)) if sg > 0 else (c.high >= lvl * (1 - tol))
                if touched and sg * (c.close - lvl) > 0 and in_window(d, c.at + STEP):
                    out.append(Signal(rule, root, d.day, c.at + STEP, side, c.close, c.low if sg > 0 else c.high))
                    break
    return out


def twap_reclaim(days, root, rule, trend: Trend15, below=3):
    """N2: VWAP reclaim / loss with the 15-minute trend. An index has no volume, so the session's running TWAP of the
    5-minute closes stands in for VWAP (a labelled proxy). CE: >= ``below`` closes under the TWAP, then a close above it
    with the 15-minute EMA 9 over 20; PE the mirror. One per side a session; invalidation = the lowest low of the run."""
    out = []
    for d in days:
        closes, run = [], {1: 0, -1: 0}
        done = set()
        for i, c in enumerate(d.c5):
            closes.append(c.close)
            tw = sum(closes) / len(closes)
            for sg, side in ((1, "CE"), (-1, "PE")):
                if sg * (c.close - tw) < 0:
                    run[sg] += 1
                    continue
                if run[sg] >= below and side not in done and in_window(d, c.at + STEP):
                    g = trend.at(c.at + STEP).get("ema_gap")
                    if g is not None and sg * g > 0:
                        seg = d.c5[i - run[sg]:i + 1]
                        inv = min(x.low for x in seg) if sg > 0 else max(x.high for x in seg)
                        out.append(Signal(rule, root, d.day, c.at + STEP, side, c.close, inv))
                        done.add(side)
                run[sg] = 0
    return out


def shock_pullback(days, root, rule, mult=2.5, window=12):
    """N3: first pullback after a shock candle: a 5-minute candle with range >= ``mult`` x the median 5-minute range
    of the previous 5 sessions and close in its top (bottom) 30 %; then at least one candle against it, then within
    ``window`` candles the first close beyond the shock candle's extreme: enter; invalidation = the pullback's extreme."""
    out = []
    hist: list[float] = []
    for d in days:
        med = statistics.median(hist[-5 * 75:]) if len(hist) >= 150 else None
        done = set()
        if med:
            for i, c in enumerate(d.c5):
                rng = c.high - c.low
                if rng < mult * med or rng <= 0:
                    continue
                sg = 1 if (c.close - c.low) / rng >= 0.7 else -1 if (c.high - c.close) / rng >= 0.7 else 0
                side = "CE" if sg > 0 else "PE"
                if not sg or side in done:
                    continue
                pulled = False
                ext = c.high if sg > 0 else c.low
                for j in range(i + 1, min(i + 1 + window, len(d.c5))):
                    x = d.c5[j]
                    if sg * (x.close - x.open) < 0:
                        pulled = True
                    if pulled and sg * (x.close - ext) > 0:
                        if in_window(d, x.at + STEP):
                            seg = d.c5[i + 1:j + 1]
                            inv = min(y.low for y in seg) if sg > 0 else max(y.high for y in seg)
                            out.append(Signal(rule, root, d.day, x.at + STEP, side, x.close, inv))
                            done.add(side)
                        break
        hist.extend(c.high - c.low for c in d.c5 if c.high > c.low)
    return out


def failed_break(days, root, rule, window=3):
    """N4: failed breakout at the previous day's level: a candle pierces the previous high (low) and closes back inside;
    within ``window`` candles a close under (over) the pierce candle's low (high): PE (CE); invalidation = the pierce's
    extreme. One per side a session."""
    out = []
    for d in days:
        if d.prev is None:
            continue
        done = set()
        for i, c in enumerate(d.c5):
            for lvl, sg, side in ((d.prev[0], -1, "PE"), (d.prev[1], 1, "CE")):
                if side in done:
                    continue
                pierced = (c.high > lvl and c.close < lvl) if sg < 0 else (c.low < lvl and c.close > lvl)
                if not pierced:
                    continue
                trig = c.low if sg < 0 else c.high
                for j in range(i + 1, min(i + 1 + window, len(d.c5))):
                    x = d.c5[j]
                    if sg * (x.close - trig) > 0:
                        if in_window(d, x.at + STEP):
                            out.append(Signal(rule, root, d.day, x.at + STEP, side, x.close, c.high if sg < 0 else c.low))
                            done.add(side)
                        break
    return out


def expiry_momentum(days, root, rule, expiry_days: set, after_open_min: int = 255, min_move=0.3):
    """N5: on the root's own expiry day, at the 13:30 close, a move since the open of >= ``min_move`` % with the close
    beyond the session TWAP: CE (PE the mirror), held to the close; invalidation = the session TWAP. The contract obeys
    the live >= 3 sessions floor (the next weekly), so this tests what the lane could alert."""
    out = []
    for d in days:
        if d.day not in expiry_days:
            continue
        at = d.opened + timedelta(minutes=after_open_min)       # 13:30 on a 09:15 open
        rows = [c for c in d.c5 if c.at + STEP <= at]
        if not rows or rows[-1].at + STEP != at:
            continue
        move = (rows[-1].close - rows[0].open) / rows[0].open * 100
        tw = sum(c.close for c in rows) / len(rows)
        for sg, side in ((1, "CE"), (-1, "PE")):
            if sg * move >= min_move and sg * (rows[-1].close - tw) > 0:
                out.append(Signal(rule, root, d.day, rows[-1].at + STEP, side, rows[-1].close, tw))
    return out


def day_hl_sustain(days, root, rule, after_open_min: int = 15):
    """N8 (evidence images, tips channel: a hypothesis): a 5-minute close after ``after`` beyond the session's running
    high (low) of the earlier candles, and the NEXT close also beyond that level: CE (PE) on the second close;
    invalidation = the broken level; one per side a session; first OTM, held to the close."""
    out = []
    for d in days:
        done = set()
        for i in range(1, len(d.c5) - 1):
            c, nxt = d.c5[i], d.c5[i + 1]
            if c.at + STEP <= d.opened + timedelta(minutes=after_open_min):     # 09:30 on a 09:15 open
                continue
            hi, lo = max(x.high for x in d.c5[:i]), min(x.low for x in d.c5[:i])
            for side, lvl, sg in (("CE", hi, 1), ("PE", lo, -1)):
                if side in done or sg * (c.close - lvl) <= 0 or sg * (nxt.close - lvl) <= 0:
                    continue
                if in_window(d, nxt.at + STEP):
                    out.append(Signal(rule, root, d.day, nxt.at + STEP, side, nxt.close, lvl))
                    done.add(side)
    return out


def late_day_calls(days, root, rule, after_open_min: int = 225):
    """H1 (owner's own trades): an index call from the first 5-minute close at or after 13:00 with the price above the
    previous day's high and up since the open; a contract with more than 10 sessions left, held overnight (exits priced
    by ``OptionModel.price_overnight``); invalidation = the previous day's high."""
    out = []
    for k, d in enumerate(days[:-1]):
        if d.prev is None:
            continue
        for c in d.c5:
            ca = c.at + STEP
            if ca < d.opened + timedelta(minutes=after_open_min) or not in_window(d, ca):   # 13:00 on a 09:15 open
                continue
            if c.close > d.prev[0] and c.close > d.c5[0].open:
                out.append(Signal(rule, root, d.day, ca, "CE", c.close, d.prev[0], exit="overnight", min_sessions=11))
            break
    return out


def gap_rules(days, root, go: bool, rule, min_gap=0.3, minutes=15):
    """N6: gap >= ``min_gap`` % from the previous close. GO: the first close beyond the opening range IN the gap's
    direction; FADE: the first close beyond it AGAINST the gap. Tagged by gap size (<0.5, 0.5-1, >=1 %); invalidation =
    the other side of the opening range."""
    out = []
    n = minutes // 5
    for d in days:
        if d.prev is None or len(d.c5) <= n:
            continue
        gap = (d.c5[0].open - d.prev[2]) / d.prev[2] * 100
        if abs(gap) < min_gap:
            continue
        g = 1 if gap > 0 else -1
        sg = g if go else -g
        hi, lo = max(c.high for c in d.c5[:n]), min(c.low for c in d.c5[:n])
        lvl, inv = (hi, lo) if sg > 0 else (lo, hi)
        size = "<0.5%" if abs(gap) < 0.5 else "0.5-1%" if abs(gap) < 1 else ">=1%"
        for c in d.c5[n:]:
            if sg * (c.close - lvl) > 0:
                if in_window(d, c.at + STEP):
                    out.append(Signal(rule, root, d.day, c.at + STEP, "CE" if sg > 0 else "PE", c.close, inv,
                                      tags=(f"gap={size}",)))
                break
    return out


# -- pricing --
@dataclass
class PBar:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float


class OptionModel:
    """The MODELLED contract and premium path of one signal (engine pieces), priced by research.execution.simulate."""

    def __init__(self, ctx, root: str, spot_name: str, sessions: list[date]) -> None:
        from backtest.tools.strategy_matrix_study import Pricer
        self.ctx, self.root, self.pricer = ctx, root, Pricer(ctx, root, spot_name)
        self.sessions = sessions

    def sessions_left(self, day: date, expiry: date) -> int:
        return bisect.bisect_right(self.sessions, expiry) - bisect.bisect_left(self.sessions, day)

    def contract(self, sig: Signal):
        from backtest.core import engine as e
        found, ref = self.pricer.vol(sig.day)
        if found is None:
            return None, "no modelled IV"
        exps = [x for x in e.modelled_expiries(self.root, sig.day, self.ctx.model) if x >= sig.day]
        expiry = next((x for x in sorted(exps) if self.sessions_left(sig.day, x) >= sig.min_sessions), None)
        if expiry is None:
            return None, "no expiry with 3 sessions"
        known = e.lot_reader(self.root, sig.day, self.ctx.model, self.pricer.current_lot)(expiry)
        if known is None:
            return None, "no dated lot"
        step = e.strike_step(self.root, sig.day, ref, sig.spot, self.ctx.model)[0]
        if sig.strike == "atm":
            from shared.contracts.strikes import atm_strike
            strike = atm_strike(sig.spot, step)
        elif sig.side == "CE":
            strike = (math.floor(sig.spot / step) + 1) * step
        else:
            strike = (math.ceil(sig.spot / step) - 1) * step
        c = e.Contract(f"{e.modelled_name(self.root, expiry, strike, sig.side)}~MODEL", 1, self.root, expiry, strike,
                       sig.side, known[0])
        return (c, found[0], expiry), None

    def price_overnight(self, sig: Signal, d: Day, nxt: Day) -> dict:
        """H1: the late-day call held into the next session, exits compared on the same premium path (base friction):
        next open, next open + 60 min, next 12:00, next close; T1 1 R / stop across both sessions; thirds ladder."""
        from backtest.core import engine as e
        from backtest.research import execution as ex
        import option_charges
        got, why = self.contract(sig)
        if got is None:
            return {"state": "UNPRICED", "why": why}
        c, vol, expiry = got
        b0 = e.Bar(sig.close_at - timedelta(minutes=1), sig.spot, sig.spot, sig.spot, sig.spot, 0)
        p0 = e.premium_bars([b0], c, vol, self.ctx.rate, 1)[0].close
        bi = e.Bar(sig.close_at - timedelta(minutes=1), sig.invalidation, sig.invalidation, sig.invalidation, sig.invalidation, 0)
        stop = math.floor(min(e.premium_bars([bi], c, vol, self.ctx.rate, 1)[0].close, p0 * (1 - MIN_RISK_PCT / 100)) / TICK) * TICK
        base = {"session": sig.day.isoformat(), "rule": sig.rule, "root": sig.root, "side": sig.side,
                "close_at": sig.close_at.isoformat(), "expiry": expiry.isoformat(), "lot": c.lot_size, "premium": round(p0, 2),
                "stop": round(stop, 2), "risk_pct": round((p0 - stop) / p0 * 100, 1) if p0 > 0 else None,
                "sessions_left": self.sessions_left(sig.day, expiry), "tags": []}
        if p0 < MIN_PREMIUM or not 0 < stop < p0:
            return {**base, "state": "REFUSED", "why": "premium under the floor or no stop"}
        und = [b for b in d.m1 if b.ts >= sig.close_at] + list(nxt.m1)
        prem = e.premium_bars(und, c, vol, self.ctx.rate, d.bar_minutes)
        bars = [PBar(b.ts, b.open, b.high, b.low, b.close) for b in prem]
        cell = option_charges.friction_for(self.root, p0, sig.close_at)
        h = ex.half_spread(cell, ex.MODELS["base"])
        costs, _ = option_charges.schedule_for(self.ctx.costs, sig.day)
        if h is None or not bars:
            return {**base, "state": "UNPRICED", "why": "no measured spread or no bars"}
        first_next = next(i for i, b in enumerate(bars) if b.open_time.date() == nxt.day)
        today = bars[:first_next]

        def exits_at(hh: float, entry_ticks: int) -> dict:
            """Every overnight exit with half-spread ``hh`` (base: the cell's mean, 1 tick; stress: its p90, 2 ticks on
            entry; exits keep 1 tick, so stress is mildly understated on the exit side)."""
            entry = p0 * (1 + hh) + entry_ticks * TICK
            out = {}
            st = walk_legs(today, entry, p0, stop, hh, [(1, None)], "none")   # the stop on the entry day applies to all
            st = st if st and st[0][2] == "STOP" else None
            for name, minutes in (("next_open", 0), ("next_open_plus_60m", 60), ("next_1200", 165), ("next_close", None)):
                if st:
                    f = st
                elif minutes == 0:
                    f = [(1, max(bars[first_next].open * (1 - hh) - TICK, 0.0), "OPEN")]
                else:
                    upto = len(bars) - 1 if minutes is None else min(first_next + max(minutes // nxt.bar_minutes, 1) - 1, len(bars) - 1)
                    f = walk_legs(bars[first_next:upto + 1], entry, p0, stop, hh, [(1, None)], "none")
                out[name] = {"net_per_lot": _net(f, entry, c.lot_size, costs, self.root), "first": f[0][2]}
            f = walk_legs(bars, entry, p0, stop, hh, [(1, 1.0)], "none")
            out["T1_or_stop_to_next_close"] = {"net_per_lot": _net(f, entry, c.lot_size, costs, self.root), "first": f[0][2]}
            f = walk_legs(bars, entry, p0, stop, hh, [(1, 1.0), (1, 1.5), (1, 2.33)], "ladder")
            n = _net(f, entry, c.lot_size, costs, self.root)
            out["thirds_ladder_to_next_close"] = {"net_per_lot": None if n is None else round(n / 3, 2), "first": f[0][2]}
            return out

        exits = exits_at(h, 1)
        hs = ex.half_spread(cell, ex.MODELS["stress"])
        stress = exits_at(hs, 2) if hs is not None else {}
        for name in exits:
            exits[name]["stress_net_per_lot"] = (stress.get(name) or {}).get("net_per_lot")
        main = exits["next_open"]
        return {**base, "state": "PRICED", "half_spread_pct": cell.get("pct"),
                "base": {"result": main["first"], "net": main["net_per_lot"], "exit_at": None},
                "stress": {"net": main.get("stress_net_per_lot")}, "overnight_exits": exits}

    def price(self, sig: Signal, d: Day, models=("base", "stress")) -> dict:
        from backtest.core import engine as e
        from backtest.research import execution as ex
        import option_charges
        got, why = self.contract(sig)
        if got is None:
            return {"state": "UNPRICED", "why": why}
        c, vol, expiry = got
        rate = self.ctx.rate
        entry_bar = e.Bar(sig.close_at - timedelta(minutes=1), sig.spot, sig.spot, sig.spot, sig.spot, 0)
        p0 = e.premium_bars([entry_bar], c, vol, rate, 1)[0].close
        inv_bar = e.Bar(sig.close_at - timedelta(minutes=1), sig.invalidation, sig.invalidation, sig.invalidation,
                        sig.invalidation, 0)
        mapped = e.premium_bars([inv_bar], c, vol, rate, 1)[0].close
        floor = p0 * (1 - MIN_RISK_PCT / 100)
        stop = math.floor(min(mapped, floor) / TICK) * TICK
        if sig.risk_cap is not None:
            stop = max(stop, math.floor(p0 * (1 - sig.risk_cap / 100) / TICK) * TICK)
        risk_pct = (p0 - stop) / p0 * 100 if p0 > 0 else None
        base = {"session": sig.day.isoformat(), "rule": sig.rule, "root": sig.root, "side": sig.side,
                "close_at": sig.close_at.isoformat(), "spot": round(sig.spot, 2), "strike": c.strike,
                "expiry": expiry.isoformat(), "sessions_left": self.sessions_left(sig.day, expiry), "lot": c.lot_size,
                "premium": round(p0, 2), "stop": round(stop, 2), "risk_pct": None if risk_pct is None else round(risk_pct, 1),
                "tags": list(sig.tags)}
        if p0 < MIN_PREMIUM:
            return {**base, "state": "REFUSED", "why": f"premium under Rs {MIN_PREMIUM:g} (quality filter)"}
        if stop <= 0 or stop >= p0:
            return {**base, "state": "REFUSED", "why": "no premium stop below the entry"}
        if sig.risk_skip is not None and risk_pct > sig.risk_skip:
            return {**base, "state": "REFUSED", "why": f"premium risk {risk_pct:.0f} % over the cap"}
        close_dt = d.close
        if sig.exit.startswith("m"):
            exit_at = min(sig.close_at + timedelta(minutes=int(sig.exit[1:])), close_dt)
        elif sig.exit.startswith("t"):
            hh = sig.exit[1:]
            exit_at = max(min(d.opened.replace(hour=int(hh[:2]), minute=int(hh[2:])), close_dt), sig.close_at + timedelta(minutes=1))
        else:
            exit_at = close_dt
        und = [b for b in d.m1 if sig.close_at <= b.ts < exit_at]
        prem = e.premium_bars(und, c, vol, rate, d.bar_minutes)
        bars = [PBar(b.ts, b.open, b.high, b.low, b.close) for b in prem]
        sigma = vol(sig.spot) if callable(vol) else vol
        if sig.target == "em":
            hold_y = max((exit_at - sig.close_at).total_seconds(), 60) / (252 * 6.25 * 3600)
            move = sig.spot * sigma * math.sqrt(hold_y)
            lvl = sig.spot + (move if sig.side == "CE" else -move)
            tb = e.Bar(sig.close_at - timedelta(minutes=1), lvl, lvl, lvl, lvl, 0)
            target = e.premium_bars([tb], c, vol, rate, 1)[0].close
            if target <= p0:
                target = p0 + TARGET_R * (p0 - stop)
        elif sig.target == "none":
            target = None                         # held with the stop only, to the rule's exit
        else:
            target = p0 + TARGET_R * (p0 - stop)
        costs, info = option_charges.schedule_for(self.ctx.costs, sig.day)
        cell = option_charges.friction_for(self.root, p0, sig.close_at)
        out = {**base, "state": "PRICED", "t1": None if target is None else round(target, 2), "fee_basis": info.get("basis"),
               "half_spread_pct": None if not cell else cell.get("pct"), "iv": round(float(sigma), 4)}
        for name in models:
            r = ex.simulate(ask=p0, stop=stop, target=target, bars=bars, start=sig.close_at, exit_at=exit_at,
                            lot=c.lot_size, model=ex.MODELS[name], cell=cell, tick=TICK, costs=costs, symbol=self.root,
                            bar_close=p0)
            out[name] = {"result": r["result"], "net": r["net"], "r": r["r"], "loss_per_lot": r["loss_per_lot"],
                         "why": r.get("reason"), "exit_at": r.get("exit_at")}
        h = ex.half_spread(cell, ex.MODELS["base"])
        if h is not None and bars:
            out["exits"] = exit_policies(bars, p0, stop, h, c.lot_size, costs, self.root, d.bar_minutes)
            out["limit_retrace"] = limit_retrace(bars, p0, stop, h, c.lot_size, costs, self.root, max(1, 15 // d.bar_minutes))
        return out


LADDER = (1.0, 1.5, 2.33)        # options.targets_r (the lane's T1 / T2 / T3)


def walk_legs(bars: list, entry_fill: float, p0: float, stop: float, h: float, legs: list, manage: str,
              near_miss: bool = False, min_hold: int = 0, max_bars: int | None = None,
              adverse: tuple | None = None) -> list:
    """Units held from ``entry_fill`` on premium bars (the base model: a sale at the bar's mid x (1 - h) - 1 tick; a target
    limit fills at its level when the bid trades 1 tick through it; a stop-market at min(stop, open) x (1 - h) - 1 tick;
    stop first on a bar touching both; a stop change applies from the next bar). ``legs`` = [(units, target R or None)];
    ``manage``: "none", "cost" (stop to entry after the first target) or "ladder" (after the k-th target the stop moves to
    the (k-1)-th, after the first to entry). ``near_miss``: the stop moves to entry once a bar's high reached 95 % of T1's
    distance and it closed back under that. ``min_hold``: no target before this many bars (the stop still applies);
    ``max_bars``: a time stop, sold at that bar's close; ``adverse`` = (bars, fraction of R): sold at the close of the
    first of those bars whose low is that far under the entry. -> [(units, fill, outcome)]."""
    R = p0 - stop
    open_legs = [(u, None if k is None else p0 + k * R) for u, k in legs]
    cur, filled, done, armed = stop, [], 0, False
    for n, b in enumerate(bars):
        if max_bars is not None and n >= max_bars:
            px = max(bars[n - 1].close * (1 - h) - TICK, 0.0)
            return filled + [(u, px, "TIME_STOP") for u, _ in open_legs]
        if b.low <= cur:
            px = max(min(cur, b.open) * (1 - h) - TICK, 0.0)
            filled += [(u, px, "STOP" if cur < p0 else "STOP_AT_COST") for u, _ in open_legs]
            return filled
        if adverse and n < adverse[0] and b.low <= p0 - adverse[1] * R:
            return filled + [(u, max(b.close * (1 - h) - TICK, 0.0), "EARLY_EXIT") for u, _ in open_legs]
        new_cur = cur
        for u, t in list(open_legs):
            if t is not None and n >= min_hold and b.high * (1 - h) >= t + TICK:
                filled.append((u, t, "TARGET"))
                open_legs.remove((u, t))
                done += 1
                if manage == "cost":
                    new_cur = max(new_cur, p0)
                elif manage == "ladder":
                    new_cur = max(new_cur, p0 if done == 1 else p0 + LADDER[done - 2] * R)
        if not open_legs:
            return filled
        if near_miss and not armed and b.high >= p0 + 0.95 * R and b.close < p0 + 0.95 * R:
            armed, new_cur = True, max(new_cur, p0)
        cur = new_cur
    last = bars[-1]
    filled += [(u, max(last.close * (1 - h) - TICK, 0.0), "TIME") for u, _ in open_legs]
    return filled


def _net(filled: list, entry_fill: float, lot: int, costs, symbol) -> float | None:
    import option_charges
    total = 0.0
    for u, px, _ in filled:
        fee = option_charges.round_trip(entry_fill, px, u * lot, costs, None, symbol)
        if fee is None:
            return None
        total += (px - entry_fill) * u * lot - fee
    return round(total, 2)


POLICIES = {"single_T0.85": ([(1, 0.85)], "none", False), "single_T1.0": ([(1, 1.0)], "none", False),
            "single_T1.5": ([(1, 1.5)], "none", False), "single_hold": ([(1, None)], "none", False),
            "single_T1_nearmiss": ([(1, 1.0)], "none", True),
            "half_T1_2T1": ([(1, 1.0), (1, 2.0)], "cost", False),
            "thirds_ladder": ([(1, 1.0), (1, 1.5), (1, 2.33)], "ladder", False),
            "thirds_ladder_nearmiss": ([(1, 1.0), (1, 1.5), (1, 2.33)], "ladder", True),
            "thirds_T0.85": ([(1, 0.85), (1, 1.5), (1, 2.33)], "ladder", False)}
TIMED = {"minhold30_T1": {"min_hold": 30}, "timestop45_T1": {"max_bars": 45},
         "early_exit_0.3R_10min": {"adverse": (10, 0.3)}, "early_exit_0.5R_10min": {"adverse": (10, 0.5)}}
DELAYS = (2, 5, 10, 15)                 # minutes after the alert (H6: late or chased entry)


def add_winner(bars: list, p0: float, stop: float, h: float, add_r: float, target_r: float = 1.5) -> tuple:
    """H2 (owner's own trades): one lot at the alert; once a bar's high reaches ``add_r`` R a second lot is bought at
    that level (or the open, the ask side), the whole position's stop moves to the first entry from the next bar, both
    lots aim at ``target_r`` R. -> ([(entry, fill, outcome)], added)."""
    R = p0 - stop
    e1 = p0 * (1 + h) + TICK
    legs, cur, added, target = [e1], stop, False, p0 + target_r * R
    for b in bars:
        if b.low <= cur:
            px = max(min(cur, b.open) * (1 - h) - TICK, 0.0)
            return [(e, px, "STOP") for e in legs], added
        if b.high * (1 - h) >= target + TICK:
            return [(e, target, "TARGET") for e in legs], added
        if not added and b.high >= p0 + add_r * R:
            legs.append(max(p0 + add_r * R, b.open) * (1 + h) + TICK)
            added, cur = True, max(cur, p0)
    px = max(bars[-1].close * (1 - h) - TICK, 0.0)
    return [(e, px, "TIME") for e in legs], added


def exit_policies(bars: list, p0: float, stop: float, h: float, lot: int, costs, symbol, bar_minutes: int = 1) -> dict:
    """The same alert under each exit policy (evidence-image items 1, 7, 9): net per lot (a 2- or 3-lot policy is
    divided by its lots; one brokerage per order) and the first leg's outcome."""
    entry = p0 * (1 + h) + TICK
    out = {}
    for name, (legs, manage, nm) in POLICIES.items():
        f = walk_legs(bars, entry, p0, stop, h, legs, manage, nm)
        net = _net(f, entry, lot, costs, symbol)
        lots = sum(u for u, _ in legs)
        out[name] = {"net_per_lot": None if net is None else round(net / lots, 2), "lots": lots,
                     "first": f[0][2] if f else None}
    for name, kw in TIMED.items():
        kw = {k: (max(1, v[0] // bar_minutes), v[1]) if k == "adverse" else max(1, v // bar_minutes) for k, v in kw.items()}
        f = walk_legs(bars, entry, p0, stop, h, [(1, 1.0)], "none", **kw)
        out[name] = {"net_per_lot": _net(f, entry, lot, costs, symbol), "lots": 1, "first": f[0][2] if f else None}
    adverse = any(b.low <= p0 - 0.3 * (p0 - stop) for b in bars[:max(1, 10 // bar_minutes)])
    out["_early_adverse_0.3R"] = adverse
    for x in (0.5, 1.0):
        f, added = add_winner(bars, p0, stop, h, x)
        import option_charges
        total = 0.0
        for e, px, _ in f:
            fee = option_charges.round_trip(e, px, lot, costs, None, symbol)
            total = None if fee is None or total is None else total + (px - e) * lot - fee
        out[f"add_at_{x}R"] = {"net_total": None if total is None else round(total, 2), "added": added,
                               "first": f[0][2] if f else None}
    for k in DELAYS:
        n = max(1, k // bar_minutes)
        if n >= len(bars):
            continue
        if any(b.low <= stop for b in bars[:n]):
            out[f"delay_{k}m"] = {"net_per_lot": 0.0, "state": "STOP_BEFORE_ENTRY", "chase_pct": None}
            continue
        e = bars[n].open * (1 + h) + TICK
        f = walk_legs(bars[n:], e, p0, stop, h, [(1, 1.0)], "none")
        out[f"delay_{k}m"] = {"net_per_lot": _net(f, e, lot, costs, symbol), "state": f[0][2] if f else None,
                              "chase_pct": round((e / entry - 1) * 100, 2)}
    return out


def limit_retrace(bars: list, p0: float, stop: float, h: float, lot: int, costs, symbol, minutes: int = 15) -> dict:
    """Evidence-image item 6: instead of paying the ask now, rest a buy limit at the trigger's mid premium ``p0`` for
    ``minutes`` bars: it fills when the ask (mid x (1 + h)) trades at or under it; then the single T1 exit from the next
    bar. -> {state: FILLED_WON / FILLED_LOST / FILLED_TIME / NEVER_FILLED, net}."""
    for i, b in enumerate(bars[:minutes]):
        if b.low * (1 + h) <= p0:
            rest = bars[i + 1:]
            if not rest:
                break
            f = walk_legs(rest, p0, p0, stop, h, [(1, 1.0)], "none")
            net = _net(f, p0, lot, costs, symbol)
            word = {"TARGET": "FILLED_WON", "STOP": "FILLED_LOST"}.get(f[0][2], "FILLED_TIME")
            return {"state": word, "net": net, "minute": i}
    return {"state": "NEVER_FILLED", "net": 0.0}


# -- conditions (labels for the coverage matrix and the per-cell results) --
def day_conditions(days: list[Day], expiry_days: set) -> dict[date, dict]:
    """Per session: trend (close vs open, |move| >= 0.5 % = trend, else sideways), volatility (the day's range against
    the 60 sessions before: top 30 % high, bottom 30 % low), gap (open vs previous close, +-0.3 %), expiry day."""
    out, ranges = {}, []
    for d in days:
        o, c = d.m1[0].open, d.m1[-1].close
        move = (c - o) / o * 100
        rng = (max(b.high for b in d.m1) - min(b.low for b in d.m1)) / o * 100
        prior = ranges[-60:]
        vol = None
        if len(prior) >= 30:
            rank = sum(1 for x in prior if x <= rng) / len(prior)
            vol = "high_vol" if rank >= 0.7 else "low_vol" if rank <= 0.3 else "mid_vol"
        gap = None if d.prev is None else (o - d.prev[2]) / d.prev[2] * 100
        out[d.day] = {"trend": "uptrend_day" if move >= 0.5 else "downtrend_day" if move <= -0.5 else "sideways_day",
                      "vol": vol, "gap": None if gap is None else ("gap_up" if gap >= 0.3 else "gap_down" if gap <= -0.3 else "flat_open"),
                      "expiry": d.day in expiry_days}
        ranges.append(rng)
    return out


def hour_bucket(at: datetime, d: Day) -> str:
    """The time-of-day cell of a trigger close, from the day's own session anchors (a 09:15-15:30 day: opening hour to
    10:15, midday 11:30-13:30, last hour from 14:30)."""
    after = (at - d.opened).total_seconds() / 60
    if after <= 60:
        return "opening_hour"
    if 135 <= after <= 255:
        return "midday"
    if d.close is not None and (d.close - at).total_seconds() / 60 <= 60:
        return "last_hour"
    return "other_hours"


# -- run --
RULES = ("L1_ALONE", "L1_ROUTER", "L1_ROUTER_NORETRY", "L1_ROUTER_OWNREGIME", "L1_ROUTER_ALL3", "L1_ROUTER_RISKCAP40",
         "L1_ROUTER_RISKSKIP40", "L1_ROUTER_EMTARGET", "L1_ROUTER_ATM", "L1_ROUTER_EXIT60", "L1_ROUTER_EXIT120",
         "EXPANSION", "EXPANSION_WHOLEDAY", "EXPANSION_RISKCAP40", "EXPANSION_EMTARGET",
         "SCEN", "SCEN_T1POLICY", "SCEN_OWNREGIME", "S2A_V", "N1_ORB_RETEST", "N2_TWAP_RECLAIM", "N3_SHOCK_PULLBACK",
         "N4_FAILED_BREAK", "N5_EXPIRY_MOMENTUM", "N6_GAP_GO", "N6_GAP_FADE", "N8_DAYHL_SUSTAIN",
         "H1_LATE_DAY_CALLS_OVERNIGHT", "CUSTOM", "CUSTOM_CARRY", "LIT")
SCENARIOS = ("S1", "S2A", "S3", "B2", "B3", "S2B", "R1", "R2", "R3")
HOLD_BASE = ("L1_ROUTER", "L1_ROUTER_ALL3", "EXPANSION", "N1_ORB_RETEST", "N3_SHOCK_PULLBACK", "N4_FAILED_BREAK",
             "N5_EXPIRY_MOMENTUM", "N6_GAP_GO", "N6_GAP_FADE", "N8_DAYHL_SUSTAIN", "SCEN")


def signals_for(root: str, days: list[Day], trend: Trend15, nifty_regime: Regime, own: Regime | None, nifty: dict,
                expiry_days: set, wanted: set[str]) -> dict[str, list[Signal]]:
    out: dict[str, list[Signal]] = {}
    w = lambda name: name in wanted
    if w("L1_ALONE"):
        out["L1_ALONE"] = level_signals(days, root, trend, nifty_regime, nifty, None, "L1_ALONE", router=False)
    lv = dict(L1_ROUTER={}, L1_ROUTER_RISKCAP40={"risk_cap": 40.0}, L1_ROUTER_RISKSKIP40={"risk_skip": 40.0},
              L1_ROUTER_EMTARGET={"target": "em"}, L1_ROUTER_ATM={"strike": "atm"}, L1_ROUTER_EXIT60={"exit": "m60"},
              L1_ROUTER_EXIT120={"exit": "m120"})
    for name, kw in lv.items():
        if w(name):
            out[name] = level_signals(days, root, trend, nifty_regime, nifty, None, name, **kw)
    if w("L1_ROUTER_NORETRY"):
        out["L1_ROUTER_NORETRY"] = level_signals(days, root, trend, nifty_regime, nifty, None, "L1_ROUTER_NORETRY", retry=False)
    if w("L1_ROUTER_OWNREGIME"):
        out["L1_ROUTER_OWNREGIME"] = level_signals(days, root, trend, nifty_regime, nifty, own, "L1_ROUTER_OWNREGIME")
    if w("L1_ROUTER_ALL3"):
        out["L1_ROUTER_ALL3"] = level_signals(days, root, trend, nifty_regime, nifty, None, "L1_ROUTER_ALL3", need=3)
    if any(w(x) for x in ("EXPANSION", "EXPANSION_WHOLEDAY", "EXPANSION_RISKCAP40", "EXPANSION_EMTARGET")):
        cfg = expansion_cfg()
        for name, kw, whole in (("EXPANSION", {}, False), ("EXPANSION_WHOLEDAY", {}, True),
                                ("EXPANSION_RISKCAP40", {"risk_cap": 40.0}, False), ("EXPANSION_EMTARGET", {"target": "em"}, False)):
            if w(name):
                out[name] = expansion_signals(days, root, name, cfg, whole_day_baseline=whole, **kw)
    if w("SCEN"):
        out.update(scenario_signals(days, root, trend, nifty_regime, nifty, list(SCENARIOS)))
    if w("SCEN_T1POLICY"):
        allow = {"bullish_transition": ("B3", "R3"), "bearish_transition": ("S3", "R3")}
        got = scenario_signals(days, root, trend, nifty_regime, nifty, ["B3", "R3", "S3"], allow_transitions=allow,
                               prefix="T1POLICY_")
        out.update(got)
    if w("SCEN_OWNREGIME"):
        out.update(scenario_signals(days, root, trend, nifty_regime, nifty, ["S1", "S2A", "S3"], own_regime=own,
                                    prefix="OWNREGIME_"))
    if w("S2A_V"):
        for tag, ov in (("SW6", {"swing_candles": 6}), ("SW8", {"swing_candles": 8}), ("DROP02", {"min_drop_pct": 0.2})):
            got = scenario_signals(days, root, trend, nifty_regime, nifty, ["S2A"], overrides={"S2A": ov},
                                   prefix=f"S2A_{tag}_")
            out.update(got)
    if w("N1_ORB_RETEST"):
        out["N1_ORB_RETEST"] = orb_retest(days, root, "N1_ORB_RETEST")
    if w("N2_TWAP_RECLAIM"):
        out["N2_TWAP_RECLAIM"] = twap_reclaim(days, root, "N2_TWAP_RECLAIM", trend)
    if w("N3_SHOCK_PULLBACK"):
        out["N3_SHOCK_PULLBACK"] = shock_pullback(days, root, "N3_SHOCK_PULLBACK")
    if w("N4_FAILED_BREAK"):
        out["N4_FAILED_BREAK"] = failed_break(days, root, "N4_FAILED_BREAK")
    if w("N5_EXPIRY_MOMENTUM"):
        out["N5_EXPIRY_MOMENTUM"] = expiry_momentum(days, root, "N5_EXPIRY_MOMENTUM", expiry_days)
    if w("N6_GAP_GO"):
        out["N6_GAP_GO"] = gap_rules(days, root, True, "N6_GAP_GO")
    if w("H1_LATE_DAY_CALLS_OVERNIGHT"):
        out["H1_LATE_DAY_CALLS_OVERNIGHT"] = late_day_calls(days, root, "H1_LATE_DAY_CALLS_OVERNIGHT")
    if w("N8_DAYHL_SUSTAIN"):
        out["N8_DAYHL_SUSTAIN"] = day_hl_sustain(days, root, "N8_DAYHL_SUSTAIN")
    if w("N6_GAP_FADE"):
        out["N6_GAP_FADE"] = gap_rules(days, root, False, "N6_GAP_FADE")
    if w("HOLD_VARIANTS"):
        # the same alerts held with the stop only (no premium target) to the rule's own exit: the exit-policy study
        # showed the 1 R target as the main drag on every index rule
        base = signals_for(root, days, trend, nifty_regime, own, nifty, expiry_days, set(HOLD_BASE))
        for name, items in base.items():
            if name in HOLD_BASE or name in ("S1", "S3"):
                out[name + "_HOLD"] = [replace(x, rule=name + "_HOLD", target="none") for x in items]
    from backtest.tools import custom_family     # CUSTOM v1 grid, CUSTOM_CARRY, LIT (literature rules), each + mirror
    out.update(custom_family.index_signals(root, days, trend, wanted))
    return out


def run(out: Path, roots: list[str], wanted: set[str], span: tuple[str, str] | None = None) -> dict:
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools.index_study_common import development_windows
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    out.mkdir(parents=True, exist_ok=True)
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    t0 = _time.time()
    nifty_m1 = cache.bars("minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = development_windows(sorted({b.ts.date().isoformat() for b in nifty_m1}))
    dev = windows["development"]
    if span:
        dev = {s for s in dev if span[0] <= s <= span[1]}
    nifty_days = build_days(nifty_m1, dev)
    nifty = {d.day: d for d in nifty_days}
    nifty5 = [b for b in cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"]) if b.ts.date().isoformat() < windows["holdout_from"]]
    nifty_regime = Regime(nifty5)
    calendar = sorted({b.ts.date() for b in nifty_m1})   # exchange session dates only (no prices): the expiry floor's count
    facts = {"label": LABEL, "windows": {"development": [min(dev), max(dev), len(dev)], "holdout_from": windows["holdout_from"]},
             "roots": {}}
    with (out / "signals_priced.jsonl").open("a", encoding="utf-8") as sink:
        for root in roots:
            spot = INDEX_SPOT_NAMES[root]
            m1 = nifty_m1 if root == "NIFTY" else cache.bars("minute", spot)
            days = nifty_days if root == "NIFTY" else build_days(m1, dev)
            if not days:
                facts["roots"][root] = "no development 1-minute bars"
                continue
            own5 = [b for b in cache.bars("5minute", spot) if b.ts.date().isoformat() < windows["holdout_from"]]
            own = Regime(own5) if root != "NIFTY" else nifty_regime
            trend = Trend15(days)
            sessions = [d.day for d in days]
            expiry_days = set()
            for d in sessions:
                for x in engine.modelled_expiries(root, d, ctx.model):
                    if x == d:
                        expiry_days.add(d)
            conds = day_conditions(days, expiry_days)
            (out / f"conditions_{root}.json").write_text(json.dumps({k.isoformat(): v for k, v in conds.items()}), encoding="utf-8")
            model = OptionModel(ctx, root, spot, calendar)
            sigs = signals_for(root, days, trend, nifty_regime, own, nifty, expiry_days, wanted)
            by_day = {d.day: d for d in days}
            next_of = {a.day: b for a, b in zip(days, days[1:])}
            n = 0
            for rule, items in sigs.items():
                for s in items:
                    if s.exit == "overnight":
                        if s.day not in next_of:
                            continue
                        row = model.price_overnight(s, by_day[s.day], next_of[s.day])
                    else:
                        row = model.price(s, by_day[s.day])
                    row.update({"rule": rule, "conditions": conds.get(s.day), "hour": hour_bucket(s.close_at, by_day[s.day]),
                                "regime_at": nifty_regime.word(s.close_at), "own_regime_at": own.word(s.close_at),
                                "root": root, "session": s.day.isoformat(), "side": s.side})
                    sink.write(json.dumps(row, default=str) + "\n")
                    n += 1
            sink.flush()
            facts["roots"][root] = {"sessions": len(days), "signals": n, "expiry_days": len(expiry_days),
                                    "unknown_session_days": len(UNKNOWN_DAYS),
                                    "seconds": round(_time.time() - t0)}
            print(root, facts["roots"][root], flush=True)
    (out / f"run_facts_{'_'.join(roots)}.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    return facts


# -- stocks: the shock source (L5), relative-strength leaders (N7) and the equity families (O3-O6) --
def stock_days(bars5: list, keep: set[str]) -> list[Day]:
    """A stock's development sessions on its 5-minute bars (``m1`` holds the 5-minute bars, ``bar_minutes`` 5)."""
    by: dict[str, list] = defaultdict(list)
    for b in bars5:
        s = b.ts.date().isoformat()
        if s in keep:
            by[s].append(b)
    out, prev = [], None
    for s in sorted(by):
        rows = sorted(by[s], key=lambda b: b.ts)
        if len(rows) < 60:
            prev = None
            continue
        opened, close = fo_open(date.fromisoformat(s)), fo_close(date.fromisoformat(s))
        if opened is None or close is None:
            UNKNOWN_DAYS.append(s)
            prev = None
            continue
        opened = opened.astimezone(rows[0].ts.tzinfo)
        c5 = [Candle(b.ts, b.open, b.high, b.low, b.close, float(b.volume or 0)) for b in rows if b.ts >= opened]
        out.append(Day(date.fromisoformat(s), opened, rows, c5, prev, 5, close))
        prev = (max(b.high for b in rows), min(b.low for b in rows), rows[-1].close)
    return out


SHOCK = {"start_after_minutes": 15, "opening_range_minutes": 15, "n_day": 20, "min_range_x": 3, "min_volume_x": 3,
         "baseline_sessions": 5, "min_baseline_candles": 12, "max_close_pct_of_range": 30, "min_rs_pct": 1.5,
         "market_wide_names": 15, "market_wide_keep": 3, "max_per_close": 3, "max_per_session": 8}


def shock_settings() -> dict:
    """option_lane.shock as configured (config/ideas.yaml), the keys this runner reads."""
    from shared.contracts.ideas_params import load_params
    cfg = (load_params().get("option_lane") or {}).get("shock") or {}
    return {k: cfg.get(k, v) for k, v in SHOCK.items()}


def stock_candidates(sym: str, days: list[Day], nifty: dict, cfg: dict, rs_rule: dict | None = None) -> list[dict]:
    """Every candle of ``sym`` meeting the shock trigger (both sides) and, with ``rs_rule``, the RS-leader trigger.
    Market-wide ranking is applied later across stocks."""
    out = []
    hist_r: list[list[float]] = []
    hist_v: list[list[float]] = []
    lows20: list[float] = []
    highs20: list[float] = []
    for d in days:
        base_r = [x for day in hist_r[-cfg["baseline_sessions"]:] for x in day]
        base_v = [x for day in hist_v[-cfg["baseline_sessions"]:] for x in day]
        nd = nifty.get(d.day)
        today_r, today_v = [], []
        n_low = min(lows20[-cfg["n_day"]:]) if len(lows20) >= cfg["n_day"] else None
        n_high = max(highs20[-cfg["n_day"]:]) if len(highs20) >= cfg["n_day"] else None
        o = d.c5[0].open if d.c5 else None
        rs_seen = set()
        pool_r, pool_v = sorted(base_r), sorted(base_v)      # the baseline plus today's earlier candles, kept sorted
        for i, c in enumerate(d.c5):
            close_at = c.at + STEP
            rng, vol = c.high - c.low, c.volume
            mr = pool_r[len(pool_r) // 2] if pool_r else 0.0
            mv = pool_v[len(pool_v) // 2] if pool_v else 0.0
            enough = len(pool_r) >= cfg["min_baseline_candles"]
            bisect.insort(pool_r, rng)
            bisect.insort(pool_v, vol)
            today_r.append(rng)
            today_v.append(vol)
            if not in_window(d, close_at) or rng <= 0 or o is None or nd is None or i == 0:
                continue
            mm = market_move(nd, close_at)
            if mm is None:
                continue
            rel = (c.close - o) / o * 100 - mm
            earlier = d.c5[:i]
            if enough and close_at > d.opened + timedelta(minutes=cfg["start_after_minutes"]):
                if mr > 0 and mv > 0 and rng >= cfg["min_range_x"] * mr and vol >= cfg["min_volume_x"] * mv:
                    or_n = cfg["opening_range_minutes"] // 5
                    for side, sg in (("PE", -1), ("CE", 1)):
                        pick = min if sg < 0 else max
                        lv = {"previous_day": None if d.prev is None else (d.prev[1] if sg < 0 else d.prev[0]),
                              "session": pick(x.low if sg < 0 else x.high for x in earlier),
                              "opening_range": pick((x.low if sg < 0 else x.high) for x in d.c5[:or_n]) if i >= or_n else None,
                              "n_day": n_low if sg < 0 else n_high}
                        broken = [v for v in lv.values() if v is not None and sg * (c.close - v) > 0]
                        if not broken:
                            continue
                        close_pct = ((c.close - c.low) if sg < 0 else (c.high - c.close)) / rng * 100
                        if close_pct > cfg["max_close_pct_of_range"] or sg * rel < cfg["min_rs_pct"]:
                            continue
                        out.append({"rule": "L5_SHOCK", "sym": sym, "day": d.day, "close_at": close_at, "side": side,
                                    "spot": c.close, "inv": (min if sg < 0 else max)(broken),
                                    "score": (rng / mr) * (vol / mv) * abs(rel), "rel": rel})
            if rs_rule and close_at >= d.opened + timedelta(minutes=rs_rule["after_minutes"]) and enough:
                for side, sg in (("CE", 1), ("PE", -1)):
                    if side in rs_seen or sg * mm < rs_rule["nifty_move"] or sg * rel < rs_rule["rs"]:
                        continue
                    lvl = (max if sg > 0 else min)((x.high if sg > 0 else x.low) for x in earlier)
                    if sg * (c.close - lvl) > 0 and vol >= rs_rule["vol_x"] * mv:
                        rs_seen.add(side)
                        out.append({"rule": "N7_RS_LEADER", "sym": sym, "day": d.day, "close_at": close_at, "side": side,
                                    "spot": c.close, "inv": lvl, "score": abs(rel), "rel": rel})
        hist_r.append(today_r)
        hist_v.append(today_v)
        if d.c5:
            lows20.append(min(x.low for x in d.c5))
            highs20.append(max(x.high for x in d.c5))
    return out


def select_shock(cands: list[dict], cfg: dict) -> list[dict]:
    """The live selection: one per stock and side a session; more than market_wide_names on one side in a close ->
    only the market_wide_keep largest relative moves; at most max_per_close a close (best score), max_per_session."""
    by_close: dict = defaultdict(list)
    for c in cands:
        by_close[(c["day"], c["close_at"])].append(c)
    kept, per_session, seen = [], defaultdict(int), set()
    for key in sorted(by_close):
        group = [c for c in by_close[key] if (c["day"], c["sym"], c["side"]) not in seen]
        for side in ("CE", "PE"):
            one = [c for c in group if c["side"] == side]
            if len(one) > cfg["market_wide_names"]:
                keep = sorted(one, key=lambda c: -abs(c["rel"]))[:cfg["market_wide_keep"]]
                group = [c for c in group if c["side"] != side] + keep
        for c in sorted(group, key=lambda c: -c["score"])[:cfg["max_per_close"]]:
            if per_session[c["day"]] >= cfg["max_per_session"]:
                break
            per_session[c["day"]] += 1
            seen.add((c["day"], c["sym"], c["side"]))
            kept.append(c)
    return kept


def select_rs(cands: list[dict], per_session: int = 3) -> list[dict]:
    by: dict = defaultdict(list)
    for c in cands:
        by[(c["day"], c["side"])].append(c)
    out = []
    for key in sorted(by):
        out += sorted(by[key], key=lambda c: (c["close_at"], -c["score"]))[:per_session]
    return out


def equity_rows(sym: str, daily: list, dev_last: str, params: dict, costs: dict) -> list[dict]:
    """O3 / O4 with O5 (flash) and O6 (short term) exits on daily bars: a BUY setup on a close triggers the next session
    when its high reaches the trigger (entry at the trigger, or the open when it opened above); stop first on a bar
    touching both; time exit at the last close of the plan (10 / 63 sessions) or the last development close. Net % of
    entry after the dated delivery charges on Rs 1,00,000."""
    import option_charges
    from ideas.ideas import equity as eqm
    bars = [b for b in daily if b.session.isoformat() <= dev_last]
    if len(bars) < 260:
        return []
    ctxs = eqm.daily_contexts(sym, bars, tick_size=0.05)
    out = []
    eq = params["equity"]
    busy: dict = {}                  # (family, exit) -> the bar index its open trade ends on (one idea per symbol at a time)
    for k in range(len(bars) - 1):
        if bars[k].session.isoformat() < "2018-01-01":
            continue
        for st in eqm.find_setups(ctxs[k], params):
            if st.side != "BUY":
                continue
            nxt = bars[k + 1]
            if nxt.high < st.trigger:
                continue
            entry = max(nxt.open, st.trigger)
            for exit_name, levels, horizon in (("FLASH", eqm.flash_levels("BUY", entry, ctxs[k], params), eq["flash"]["max_sessions"]),
                                               ("SHORTTERM", eqm.short_term_levels("BUY", entry, ctxs[k], params), eq["short_term"]["max_sessions"])):
                if levels is None or busy.get((st.family, exit_name), -1) > k:
                    continue
                target, stop = levels
                if not stop < entry < target:
                    continue
                res, px = "TIME", None
                last = min(k + horizon, len(bars) - 1)
                for j in range(k + 1, last + 1):
                    b = bars[j]
                    if j > k + 1 and b.open <= stop:
                        res, px = "STOP", b.open
                        break
                    if b.low <= stop:
                        res, px = "STOP", stop
                        break
                    if b.high >= target and (j > k + 1 or b.high >= target):
                        res, px = "TARGET", max(target, b.open) if j > k + 1 else target
                        break
                if px is None:
                    px, j = bars[last].close, last
                busy[(st.family, exit_name)] = j
                qty = 100000.0 / entry
                block = (option_charges.schedule_for(costs, nxt.session)[0] or {}).get("equity_delivery")
                fee = option_charges.tariff_round_trip(entry, px, qty, "BUY", block, "equity_delivery")
                if fee is None:
                    continue
                net = (px - entry) * qty - fee["total"]
                out.append({"rule": f"EQ_{st.family}_{exit_name}", "root": "STOCK", "session": nxt.session.isoformat(),
                            "side": "BUY", "state": "PRICED", "risk_pct": round((entry - stop) / entry * 100, 1),
                            "base": {"result": res, "net": round(net, 2)}, "stress": {"net": round(net - 0.001 * 2 * 100000, 2)},
                            "symbol": sym, "conditions": None, "hour": None})
    return out


def ema_reclaim_rows(sym: str, daily: list, days: list[Day], costs, min_below: int = 5, hold_sessions: int = 5) -> list[dict]:
    """N9 (evidence images, tips channel: a hypothesis): after >= ``min_below`` sessions closing under both the daily
    EMA100 and EMA200 (as of the previous close), the first hourly candle (12 five-minute bars from the open) closing above
    both, with the daily RSI(14) rising: buy at the next 5-minute open; stop = the lowest low of the last 3 hourly candles;
    target 2 R; held at most ``hold_sessions`` sessions (time exit at the last close). On the UNDERLYING (cash, Rs 1,00,000,
    dated delivery charges), one trade at a time: the option leg is not modelled for multi-session holds here."""
    import option_charges
    from shared.contracts import indicators as ind
    closes = [b.close for b in daily]
    sess = [b.session for b in daily]
    e100, e200, rsi = ind.ema(closes, 100), ind.ema(closes, 200), ind.rsi(closes, 14)
    pos = {d: i for i, d in enumerate(sess)}
    flat = [(k, b) for k, d in enumerate(days) for b in d.m1]
    start_of = {}
    for n, (k, _) in enumerate(flat):
        start_of.setdefault(k, n)
    out, busy = [], -1
    for k, d in enumerate(days):
        i = pos.get(d.day)
        if i is None or i < 3 or None in (e100[i - 1], e200[i - 1], rsi[i - 1], rsi[i - 2]) or start_of.get(k, -1) <= busy:
            continue
        below = 0
        for j in range(i - 1, max(i - 40, 0), -1):
            if e100[j] is not None and e200[j] is not None and closes[j] < min(e100[j], e200[j]):
                below += 1
            else:
                break
        if below < min_below or not rsi[i - 1] > rsi[i - 2]:
            continue
        level = max(e100[i - 1], e200[i - 1])
        rows = d.m1
        hours = [rows[x:x + 12] for x in range(0, len(rows), 12) if len(rows[x:x + 12]) == 12]
        for hidx, hcandle in enumerate(hours):
            if hcandle[-1].close <= level:
                continue
            n = start_of[k] + (hidx + 1) * 12
            if n >= len(flat):
                break
            entry = flat[n][1].open
            stop = min(b.low for hc in hours[max(0, hidx - 2):hidx + 1] for b in hc)
            if not stop < entry:
                break
            target = entry + 2 * (entry - stop)
            px, res, m = None, "TIME", n
            for m in range(n, len(flat)):
                kk, b = flat[m]
                if kk - k >= hold_sessions:
                    m -= 1
                    break
                if b.low <= stop:
                    px, res = min(stop, b.open), "STOP"
                    break
                if b.high >= target:
                    px, res = max(target, b.open), "TARGET"
                    break
            if px is None:
                px = flat[m][1].close
            busy = m
            qty = 100000.0 / entry
            block = (option_charges.schedule_for(costs, d.day)[0] or {}).get("equity_delivery")
            fee = option_charges.tariff_round_trip(entry, px, qty, "BUY", block, "equity_delivery")
            if fee is not None:
                net = (px - entry) * qty - fee["total"]
                out.append({"rule": "N9_EMA100_200_RECLAIM", "root": "STOCK", "symbol": sym, "session": d.day.isoformat(),
                            "side": "BUY", "state": "PRICED", "risk_pct": round((entry - stop) / entry * 100, 2),
                            "base": {"result": res, "net": round(net, 2)}, "stress": {"net": round(net - 200.0, 2)},
                            "conditions": None, "hour": None})
            break
    return out


def run_stocks(out: Path, limit: int | None = None, span: tuple[str, str] | None = None, parts: set[str] | None = None) -> dict:
    """The stock rules over the development sessions: L5 shock and N7 RS leaders (MODELLED ATM option on the stock's
    5-minute bars, the corrected cost model) on today's F&O stocks (survivorship: said on every figure), and the equity
    families on daily bars."""
    import option_charges
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools.index_study_common import development_windows
    from shared.contracts.ideas_params import load_params
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    parts = parts or {"options", "equity", "reclaim"}
    out.mkdir(parents=True, exist_ok=True)
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    nifty_m1 = cache.bars("minute", INDEX_SPOT_NAMES["NIFTY"])
    windows = development_windows(sorted({b.ts.date().isoformat() for b in nifty_m1}))
    dev = windows["development"]
    if span:
        dev = {s for s in dev if span[0] <= s <= span[1]}
    calendar = sorted({b.ts.date() for b in nifty_m1})
    nifty = {d.day: d for d in build_days(nifty_m1, dev)}
    del nifty_m1
    indices = set(INDEX_SPOT_NAMES) | set(INDEX_SPOT_NAMES.values())
    fo = sorted(u for u in cache.contracts() if u not in indices)
    folder = Path(data_root(config)) / "backtest" / "5minute"
    have5 = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
    from backtest.core import file_name
    fo = [u for u in fo if file_name(u) in have5][:limit]
    facts = {"label": LABEL + "; stocks: today's F&O list (survivorship), 5-minute premium path", "fo_stocks": len(fo)}
    sink = (out / "signals_priced.jsonl").open("a", encoding="utf-8")
    if "options" in parts:
        cfg = shock_settings()
        rs_rule = {"after_minutes": 60, "nifty_move": 0.4, "rs": 1.0, "vol_x": 1.5}
        cands = []
        for k, sym in enumerate(fo):
            days = stock_days(cache.bars("5minute", sym), dev)
            cands += stock_candidates(sym, days, nifty, cfg, rs_rule)
            if k % 25 == 0:
                print("candidates", k, sym, len(cands), flush=True)
        chosen = select_shock([c for c in cands if c["rule"] == "L5_SHOCK"], cfg) + select_rs([c for c in cands if c["rule"] == "N7_RS_LEADER"])
        facts.update({"shock_candidates": sum(1 for c in cands if c["rule"] == "L5_SHOCK"), "chosen": len(chosen)})
        by_sym: dict = defaultdict(list)
        for c in chosen:
            by_sym[c["sym"]].append(c)
        for sym, items in sorted(by_sym.items()):
            days = {d.day: d for d in stock_days(cache.bars("5minute", sym), dev)}
            try:
                model = OptionModel(ctx, sym, sym, calendar)
            except Exception as exc:  # noqa: BLE001 - recorded, never silent
                for c in items:
                    sink.write(json.dumps({"rule": c["rule"], "root": "STOCK", "symbol": sym, "session": c["day"].isoformat(),
                                           "side": c["side"], "state": "UNPRICED", "why": f"{type(exc).__name__}: {exc}"[:200]}) + "\n")
                continue
            for c in items:
                sig = Signal(c["rule"], sym, c["day"], c["close_at"], c["side"], c["spot"], c["inv"], strike="atm")
                row = model.price(sig, days[c["day"]])
                row.update({"rule": c["rule"], "root": "STOCK", "symbol": sym, "session": c["day"].isoformat(),
                            "side": c["side"], "hour": hour_bucket(c["close_at"], days[c["day"]]), "rel_pct": round(c["rel"], 2)})
                sink.write(json.dumps(row, default=str) + "\n")
        sink.flush()
    if "reclaim" in parts:
        costs = option_charges.load_costs()
        n = 0
        for sym in fo:
            daily = [b for b in cache.daily(sym) if b.session.isoformat() <= max(dev)]
            if len(daily) < 260:
                continue
            rows = ema_reclaim_rows(sym, daily, stock_days(cache.bars("5minute", sym), dev), costs)
            for r in rows:
                sink.write(json.dumps(r) + "\n")
            n += len(rows)
        facts["reclaim_rows"] = n
    if "equity" in parts:
        params = load_params()
        costs = option_charges.load_costs()
        n = 0
        for sym in fo:
            rows = equity_rows(sym, cache.daily(sym), max(dev), params, costs)
            for r in rows:
                sink.write(json.dumps(r) + "\n")
            n += len(rows)
        facts["equity_rows"] = n
    sink.close()
    (out / "run_facts_stocks.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    return facts


# -- summary --
def grade(n: int, sessions: int, mean: float | None, t: float | None, halves_pos: bool, stress_mean: float | None) -> str:
    """PROVEN / SMALL EDGE / NO EDGE / NOT ENOUGH DATA on the development net per lot (research_rules' bars: n >= 30,
    t >= 3 PROVEN with both halves positive and the stress mean positive; t >= 2 and both halves positive SMALL EDGE)."""
    if n < 30 or sessions < 20 or mean is None:
        return "NOT ENOUGH DATA"
    if mean > 0 and t is not None and t >= 3 and halves_pos and (stress_mean or 0) > 0:
        return "PROVEN"
    if mean > 0 and t is not None and t >= 2 and halves_pos:
        return "SMALL EDGE"
    return "NO EDGE"


def clustered_t(values: list[float], sessions: list[str]) -> float | None:
    by: dict = defaultdict(float)
    for v, s in zip(values, sessions):
        by[s] += v
    x = list(by.values())
    if len(x) < 3:
        return None
    m, sd = statistics.mean(x), statistics.stdev(x)
    return None if sd == 0 else m / (sd / math.sqrt(len(x)))


def stats_of(rows: list[dict], capital: float, mc: bool = True) -> dict:
    priced = [r for r in rows if r.get("state") == "PRICED" and (r.get("base") or {}).get("net") is not None]
    n = len(priced)
    out = {"signals": len(rows), "priced": n, "refused": sum(1 for r in rows if r.get("state") == "REFUSED"),
           "unpriced": sum(1 for r in rows if r.get("state") == "UNPRICED")}
    if not n:
        return {**out, "grade": "NOT ENOUGH DATA"}
    base = [r["base"]["net"] for r in priced]
    stress = [r["stress"]["net"] for r in priced if (r.get("stress") or {}).get("net") is not None]
    sess = [r["session"] for r in priced]
    wins = sum(1 for r in priced if r["base"]["result"] == "TARGET")
    daily: dict = defaultdict(float)
    for r in priced:
        daily[r["session"]] += r["base"]["net"]
    cum = peak = dd = 0.0
    for s in sorted(daily):
        cum += daily[s]
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    half = sorted(set(sess))[len(set(sess)) // 2]
    h1 = [v for v, s in zip(base, sess) if s < half]
    h2 = [v for v, s in zip(base, sess) if s >= half]
    t = clustered_t(base, sess)
    years: dict = defaultdict(list)
    for v, s in zip(base, sess):
        years[s[:4]].append(v)
    out.update({"sessions": len(set(sess)), "win_rate_t1": round(wins / n * 100, 1),
                "net_base_mean": round(statistics.mean(base), 1), "net_stress_mean": round(statistics.mean(stress), 1) if stress else None,
                "net_base_total": round(sum(base)), "net_stress_total": round(sum(stress)) if stress else None,
                "worst_day": round(min(daily.values())), "max_drawdown": round(dd), "t_clustered": None if t is None else round(t, 2),
                "half1_mean": round(statistics.mean(h1), 1) if h1 else None, "half2_mean": round(statistics.mean(h2), 1) if h2 else None,
                "years_positive": f"{sum(1 for v in years.values() if sum(v) > 0)}/{len(years)}",
                "median_risk_pct": round(statistics.median([r["risk_pct"] for r in priced]), 1),
                "p90_risk_pct": round(sorted(r["risk_pct"] for r in priced)[int(0.9 * (n - 1))], 1)})
    out["grade"] = grade(n, out["sessions"], out["net_base_mean"], t, bool(h1 and h2 and statistics.mean(h1) > 0 and statistics.mean(h2) > 0),
                         out["net_stress_mean"])
    if mc and out["sessions"] >= 30:
        from backtest.quant.entry import analyse_outcomes
        got = analyse_outcomes([{"net": r["base"]["net"], "session": r["session"]} for r in priced], capital=capital,
                               seed=7, n_paths=4000, horizon=250)
        if got.get("state") == "OK":
            rk = got["risk"]
            out["mc"] = {"horizon_sessions": rk["horizon_steps"], "p_profit": rk["p_profit"]["p"],
                         "dd_q50": round(rk["max_drawdown"]["quantiles"]["q50"]), "dd_q95": round(rk["max_drawdown"]["quantiles"]["q95"]),
                         "streak_q50": rk["losing_streak"]["quantiles"]["q50"], "streak_q95": rk["losing_streak"]["quantiles"]["q95"],
                         "sign_flip_p": got["permutation"].get("p")}
    return out


def summary(out: Path, capital: float) -> dict:
    rows_by: dict = defaultdict(list)
    with (out / "signals_priced.jsonl").open(encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            rows_by[r["rule"]].append(r)
    res = {"label": LABEL, "capital_for_mc": capital, "rules": {}}
    for rule in sorted(rows_by):
        rows = rows_by[rule]
        res["rules"][rule] = {"all": stats_of(rows, capital),
                              "by_root": {k: stats_of([r for r in rows if r["root"] == k], capital, mc=False)
                                          for k in sorted({r["root"] for r in rows})},
                              "by_side": {k: stats_of([r for r in rows if r["side"] == k], capital, mc=False) for k in ("CE", "PE")}}
    (out / "summary.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backtest.tools.rules_test_program")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", required=True)
    r.add_argument("--roots", default=",".join(ROOTS))
    r.add_argument("--rules", default=",".join(RULES))
    r.add_argument("--span", default=None, help="FROM,TO inside the development sessions (smoke runs)")
    st = sub.add_parser("stocks")
    st.add_argument("--out", required=True)
    st.add_argument("--limit", type=int, default=None)
    st.add_argument("--span", default=None)
    st.add_argument("--parts", default="options,equity,reclaim")
    s = sub.add_parser("summary")
    s.add_argument("--out", required=True)
    s.add_argument("--capital", type=float, default=200000.0)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        run(Path(a.out), [x for x in a.roots.split(",") if x], {x for x in a.rules.split(",") if x},
            tuple(a.span.split(",")) if a.span else None)
    elif a.cmd == "stocks":
        run_stocks(Path(a.out), a.limit, tuple(a.span.split(",")) if a.span else None, set(a.parts.split(",")))
    else:
        summary(Path(a.out), a.capital)
    return 0


if __name__ == "__main__":
    sys.exit(main())
