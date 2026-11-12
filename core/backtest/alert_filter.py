"""T-3103: the alert filter lab's evaluator. RESEARCH ONLY: nothing here changes a live rule, a card or a setting.

One recorded idea plus the underlying's bars go in; one verdict per condition comes out: pass, fail or no data, with the
value. Pure: no file, no clock, no network, so the Backtest page's job, the command line tool
(``backtest.tools.alert_filter_lab``) and the tests all run this same code.

No future bar is read. ``evaluate_idea`` first cuts the bars to those opened before the idea's time, and of the candles
built from them keeps only those that had CLOSED by that time. A test poisons every later bar and gets the same answer.

The owner's sentence (6 Nov 2026) and how each part is read here. Every reading is a setting:

* "9/20 EMA crossover on 15 min candle": EMA fast crossed EMA slow on a closed 15-minute candle within the last
  ``ema.cross_within_bars`` candles and is still on that side. Default 1, the last closed candle before the idea: the
  owner names one candle carrying both the crossover and the volume, so the strict reading is the starting point; 2 and 3
  are the "recently" reading.
* The average (owner, 6 Nov 2026, T-3121): ``ema.average`` EMA or DEMA, with ``ema.fast`` and ``ema.slow`` as its periods; the
  cross rule (``crossed``) is the same for both. DEMA(n) = 2 x EMA(n) - EMA(EMA(n), n).
* "with large volume": the crossing candle's volume (the last closed candle when no cross is in range) is at least
  ``volume.min_ratio`` times that symbol's usual volume at that time of day (``ideas.ideas.rvol``: the same slot over
  earlier sessions, never the session mean). Default 1.5, the house ``min_rvol`` of config/research_strategies.yaml; no
  source calibrates it. An index has no traded volume (owner, 6 Nov 2026, T-3121): ``volume.index_volume`` "off", the
  default, leaves the rule out for an index idea, neither a fail nor no data. "future" reads the near-month future's
  recorded volume, which the caller passes on the index bars, labelled as such; there a bar with none is "no data", never
  a pass.
* ``timeframe_minutes`` (T-3121): 5, 10, 15, 30, 45 or 60. ``backtest.core.data.resample`` anchors every candle on the
  session open of ``shared.session`` (open + k x minutes), restarting each session. A 45-minute candle opens at 09:15,
  10:00, 10:45, 11:30, 12:15, 13:00, 13:45, 14:30 and 15:15; the last is a 15-minute stub, as 15:25 is on 10 minutes,
  15:15 on 30 and 15:15 on 60. A candle counts as closed at open + minutes, so a stub is first read the next session.
* "crossing Super trend on (7,3), (10,3) is green" reads two ways, each switchable: ``require_green`` (price is above the
  band, the "is green" reading, default) and ``require_flip`` (it turned green within ``flip_within_bars`` candles, the
  "crossing" reading; ``flip_scope`` all = every listed Supertrend flipped, any = at least one did). Flip also needs green.
* "supertrend only on 15 min or higher timeframe" (owner, 6 Nov 2026, T-3121): Supertrend is read on the longer of
  ``timeframe_minutes`` and ``supertrend.min_timeframe_minutes`` (default and lowest 15): a 5 or 10 minute cross checks closed
  15-minute candles, closed before the idea like every other candle; 15, 30, 45 and 60 use their own.
* Direction: a bullish idea (CE bought, stock bought) needs all of it bullish; a bearish idea (PE bought) needs the
  mirror: fast EMA crossing under, Supertrend red. The owner named green only, so reports show bearish ideas apart.

Every default below is the owner's starting value or a house value: UNCALIBRATED, not validated. Each ``extras`` filter
is off by default and switches on alone; the line by each says why it may help.

T-3125 (owner, 6 Nov 2026): the filters the search's candidates lean on, read as ``backtest.tools.setup_search`` read them, so a
preset runs as tested: ADX rising (higher than ``rising_over_bars`` candles ago, 3 in the search), days to expiry (calendar days
from the session to the contract's expiry), gap at the open (signed with the idea, at least ``min_pct``), NIFTY since the open
with or against the idea, strength against NIFTY, the idea's direction and who it is on.

T-3154 (owner, 7 Nov 2026), additive, the defaults change nothing: the owner buys a trend already running and holds it.
``ema.mode`` "running": the fast average on the idea's side of the slow on the last closed candle, for at least
``ema.min_age_bars`` candles before it, with no upper limit and no cross search limit; "cross" is the rule above. ``hold`` is the
plan after entry, read by ``held_exit``: same day, next session's open or close, up to N sessions, or stop and target only; add on
strength is a switch. ``hold`` decides nothing about whether an idea qualifies, and Test a setup still scores recorded same-day
outcomes.

T-3165 (owner, 7 Nov 2026), additive: ``extras.day_week_trend``, the closed day's and the closed week's trend both on the idea's side
(``closed_day_week_trend``); ``ema.mode`` "off": no intraday average at all, the candle's close is only the moment the day's decision is taken.

T-3236 (owner 8 Nov 2026: small edges go live, labelled), additive: ``extras.orb_reversal``, the opening-range reversal of the research library
(ORB_GROWW_NIFTY REVERSAL, the study's own ``opening_range`` and ``reversal_entry``): the range is the session's first ``range_minutes`` from its
open (shared.session.fetch_start, the candle anchor), on the signal's candles; it passes on the one candle whose close is the reversal entry on the
idea's side, and names the side first broken as its stop (``stop_level``). A range not fully held is no data, never a pass.
"""
from __future__ import annotations

import copy
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, Mapping, Sequence

import shared.session
from backtest.core.data import resample
from ideas.ideas.rvol import build_slot_profile, slot_of
from ideas.ideas.series import Bar
from shared.contracts import indicators as ind
from shared.contracts.nifty_day import LOOKBACK_MINUTES, with_day

PASS, FAIL, NO_DATA = "pass", "fail", "no data"
QUALIFIES, FAILS, UNKNOWN = "QUALIFIES", "FAILS", "NO_DATA"
CALIBRATION = "UNCALIBRATED"
EMA_MODES = ("cross", "running", "off")   # T-3154: a fresh cross, or a trend already running with no age limit; T-3165: no intraday average
HOLD_HORIZONS = ("same_day", "next_open", "next_close", "sessions", "stop_target")   # T-3154
EVALUATE_AT = ("entry", "card")   # the idea's time: the entry alert (else the first card), or always the first card
FLIP_SCOPES = ("all", "any")
AVERAGES = ("EMA", "DEMA")
INDEX_VOLUMES = ("off", "future")
TIMEFRAMES = (5, 10, 15, 30, 45, 60)   # T-3121: 45 added; every candle is anchored on the session open (see below)
SUPERTREND_FLOOR = 15             # owner, 6 Nov 2026: Supertrend only on 15 minutes or higher
SUPERTREND_TIMEFRAMES = tuple(m for m in TIMEFRAMES if m >= SUPERTREND_FLOOR)
NIFTY_BAR_MINUTES = 5             # the T-2952 rule's bars (T-2737 H4 pre-registration: 12 five-minute bars)
CROSS_SEARCH_BARS = 30            # how far back a report names the last cross; the pass itself uses cross_within_bars

DEFAULT_CONFIG: dict = {
    "calibration": CALIBRATION,
    "evaluate_at": "entry",
    "timeframe_minutes": 15,
    # T-3146 only_that_candle: pass only on candle N after the cross (the setup search's reading of "within N"), not on any of the N
    "ema": {"fast": 9, "slow": 20, "cross_within_bars": 1, "average": "EMA", "only_that_candle": False, "mode": "cross", "min_age_bars": 0},
    "volume": {"enabled": True, "min_ratio": 1.5, "profile_sessions": 10, "profile_min_sessions": 5, "index_volume": "off"},
    "supertrend": {"settings": [[7, 3], [10, 3]], "require_green": True, "require_flip": False, "flip_within_bars": 1,
                   "flip_scope": "all", "min_timeframe_minutes": 15},
    # T-3154: the plan after entry (``held_exit``). Every value UNCALIBRATED; never an order. ATR = of the signal's candle at entry;
    # 0 leaves that level out. stop_target needs at least one level.
    "hold": {"horizon": "same_day", "sessions": 1, "stop_atr": 0.0, "target_atr": 0.0,
             "add_on_strength": {"enabled": False, "after_atr": 1.0, "max_adds": 1}},
    "extras": {
        # trend strength: a crossover in a flat, choppy market is usually noise
        "adx": {"enabled": False, "period": 14, "min": 20.0, "rising": False, "rising_over_bars": 3},
        # today's average traded price: buyers are ahead of the day's average, a common intraday bias check
        "vwap": {"enabled": False},
        # momentum band: strong enough to move, not already stretched (mirrored for a bearish idea)
        "rsi": {"enabled": False, "period": 14, "min": 50.0, "max": 70.0},
        # the review found entries from 14:30 worst and the first minutes noisy; minutes after the session open
        "time_window": {"enabled": False, "from_minutes_after_open": 30, "to_minutes_after_open": 315},
        # a 15-minute cross with the 1-hour trend behind it has the larger timeframe's flow with it
        "higher_timeframe": {"enabled": False, "minutes": 60, "ema": 20},
        # a wide option spread takes a large share of the plan's risk at entry
        "spread": {"enabled": False, "max_pct": 2.0},
        # a dear lot risks more per idea and needs a larger move to pay its costs
        "premium": {"enabled": False, "max_rupees_per_lot": 50000.0},
        # the card's own check (T-2952): the idea is on the side NIFTY has moved today
        "nifty_day": {"enabled": False, "since_open_pct": 0.2, "m60_against_max_pct": 0.1, "side": "with"},
        # T-3125: how near the contract's expiry; the search's stock candidates lean on it, with no clear reason behind it
        # T-3163 unit: calendar days, or NSE trading sessions (shared.session.trading_sessions_to_expiry: the idea's day not
        # counted, the expiry day counted; expiry day = 0), the count every screen shows
        "days_to_expiry": {"enabled": False, "min": 0, "max": 3, "unit": "calendar"},
        # T-3125: the gap at the open, signed with the idea; opposite ways for breakout and breakdown in the search
        "gap": {"enabled": False, "side": "with", "min_pct": 0.5},
        # T-3125: moved further than NIFTY since the open, the idea's way
        # T-3163 min_pct: by how much more than NIFTY, in percent points (0: any amount more, the rule as tested before)
        "strength": {"enabled": False, "min_pct": 0.0},
        # T-3125: only breakouts or only breakdowns: a candidate was tested on one direction
        "direction": {"enabled": False, "side": "breakout"},
        # T-3125: only stocks, or only these indexes: a candidate was tested on one group
        "who": {"enabled": False, "kind": "stock"},
        # T-3165: the owner's index rule: the closed day's and the closed week's trend both on the idea's side
        "day_week_trend": {"enabled": False, "average": "EMA", "fast": 9, "slow": 20},
        # T-3236: the opening-range reversal (Groww's ORB REVERSAL, backtest.tools.groww_orb_replication): the research library's one SMALL EDGE line
        "orb_reversal": {"enabled": False, "range_minutes": 60},
    },
}

# path -> (kind, lowest, highest): the validated ranges, the same list the Backtest page will read
RANGES: dict[str, tuple[type, float, float]] = {
    "ema.fast": (int, 2, 100), "ema.slow": (int, 3, 300), "ema.cross_within_bars": (int, 1, 20), "ema.min_age_bars": (int, 0, 5000),
    "hold.sessions": (int, 1, 20), "hold.stop_atr": (float, 0, 50), "hold.target_atr": (float, 0, 100),
    "hold.add_on_strength.after_atr": (float, 0.1, 50), "hold.add_on_strength.max_adds": (int, 1, 5),
    "volume.min_ratio": (float, 0.1, 20), "volume.profile_sessions": (int, 2, 60),
    "volume.profile_min_sessions": (int, 1, 60),
    "supertrend.flip_within_bars": (int, 1, 20), "supertrend.min_timeframe_minutes": (int, 15, 60),
    "extras.adx.period": (int, 2, 100), "extras.adx.min": (float, 0, 100), "extras.adx.rising_over_bars": (int, 1, 20),
    "extras.days_to_expiry.min": (int, 0, 400), "extras.days_to_expiry.max": (int, 0, 400), "extras.gap.min_pct": (float, 0, 20),
    "extras.strength.min_pct": (float, 0, 20),
    "extras.rsi.period": (int, 2, 100), "extras.rsi.min": (float, 0, 100), "extras.rsi.max": (float, 0, 100),
    "extras.time_window.from_minutes_after_open": (int, 0, 400),
    "extras.time_window.to_minutes_after_open": (int, 0, 400),
    "extras.higher_timeframe.minutes": (int, 30, 240), "extras.higher_timeframe.ema": (int, 2, 200),
    "extras.day_week_trend.fast": (int, 2, 200), "extras.day_week_trend.slow": (int, 2, 200),
    "extras.orb_reversal.range_minutes": (int, 5, 120),
    "extras.spread.max_pct": (float, 0, 100), "extras.premium.max_rupees_per_lot": (float, 1, 10_000_000),
    "extras.nifty_day.since_open_pct": (float, 0, 20), "extras.nifty_day.m60_against_max_pct": (float, 0, 20),
}
SWITCHES = ("ema.only_that_candle", "volume.enabled", "supertrend.require_green", "supertrend.require_flip", "extras.adx.rising", "hold.add_on_strength.enabled",
            *(f"extras.{name}.enabled" for name in DEFAULT_CONFIG["extras"]))
NIFTY_SIDES, GAP_SIDES = ("with", "against"), ("with", "against", "none")
DIRECTIONS = {"breakout": 1, "breakdown": -1}
WHO = ("stock", "index", "NIFTY", "BANKNIFTY", "NIFTY_BANKNIFTY", "other_index")   # T-3163: NIFTY and BANKNIFTY together
EXPIRY_UNITS = ("calendar", "sessions")
CHOICE_LISTS = {"extras.days_to_expiry.unit": EXPIRY_UNITS, "ema.mode": EMA_MODES, "extras.day_week_trend.average": AVERAGES, "hold.horizon": HOLD_HORIZONS, "extras.nifty_day.side": NIFTY_SIDES, "extras.gap.side": GAP_SIDES, "extras.direction.side": tuple(DIRECTIONS), "extras.who.kind": WHO}


class ConfigError(ValueError):
    """Every problem of a config at once, so a form can mark all its fields: ``.problems`` is a list of texts."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def _merge(base: dict, raw: Mapping, path: str, problems: list[str]) -> dict:
    out = copy.deepcopy(base)
    for key, value in raw.items():
        where = f"{path}{key}"
        if key not in base:
            problems.append(f"{where}: unknown setting")
        elif isinstance(base[key], dict):
            if isinstance(value, Mapping):
                out[key] = _merge(base[key], value, where + ".", problems)
            else:
                problems.append(f"{where}: must be a group of settings")
        else:
            out[key] = value
    return out


def _get(cfg: dict, path: str):
    node = cfg
    for part in path.split("."):
        node = node[part]
    return node


def _check_supertrends(settings, problems: list[str]) -> None:
    ok = isinstance(settings, (list, tuple)) and len(settings) > 0
    if ok:
        for pair in settings:
            good = (isinstance(pair, (list, tuple)) and len(pair) == 2 and type(pair[0]) is int and 2 <= pair[0] <= 100
                    and isinstance(pair[1], (int, float)) and not isinstance(pair[1], bool) and 0.5 <= pair[1] <= 10)
            ok = ok and good
    if not ok:
        problems.append("supertrend.settings: a non-empty list of [period 2-100, multiplier 0.5-10]")


def validate_config(raw: Mapping | None = None) -> dict:
    """The full config: ``raw`` over the defaults, every value checked. Raises ConfigError naming every problem."""
    problems: list[str] = []
    cfg = _merge(DEFAULT_CONFIG, raw or {}, "", problems)
    for path, (kind, low, high) in RANGES.items():
        value = _get(cfg, path) if not any(p.startswith(path + ":") for p in problems) else None
        good = isinstance(value, (int, float)) and not isinstance(value, bool) and (kind is float or type(value) is int)
        if not good or not low <= value <= high:
            problems.append(f"{path}: {'a whole number' if kind is int else 'a number'} from {low:g} to {high:g}")
    for path in SWITCHES:
        if not isinstance(_get(cfg, path), bool):
            problems.append(f"{path}: true or false")
    if cfg["timeframe_minutes"] not in TIMEFRAMES:
        problems.append(f"timeframe_minutes: one of {list(TIMEFRAMES)}")
    if cfg["supertrend"]["min_timeframe_minutes"] not in SUPERTREND_TIMEFRAMES:
        problems.append(f"supertrend.min_timeframe_minutes: one of {list(SUPERTREND_TIMEFRAMES)}")
    if cfg["volume"]["index_volume"] not in INDEX_VOLUMES:
        problems.append(f"volume.index_volume: one of {list(INDEX_VOLUMES)}")
    if cfg["ema"]["average"] not in AVERAGES:
        problems.append(f"ema.average: one of {list(AVERAGES)}")
    if cfg["evaluate_at"] not in EVALUATE_AT:
        problems.append(f"evaluate_at: one of {list(EVALUATE_AT)}")
    if cfg["calibration"] != CALIBRATION:
        problems.append(f"calibration: stays {CALIBRATION} until a validated study says otherwise")
    if cfg["supertrend"]["flip_scope"] not in FLIP_SCOPES:
        problems.append(f"supertrend.flip_scope: one of {list(FLIP_SCOPES)}")
    for path, allowed in CHOICE_LISTS.items():
        if _get(cfg, path) not in allowed:
            problems.append(f"{path}: one of {list(allowed)}")
    _check_supertrends(cfg["supertrend"]["settings"], problems)
    if not problems:
        for bad, text in (
                (cfg["ema"]["fast"] >= cfg["ema"]["slow"], "ema.fast: must be below ema.slow"),
                (cfg["hold"]["horizon"] == "stop_target" and not cfg["hold"]["stop_atr"] and not cfg["hold"]["target_atr"],
                 "hold.horizon: stop and target only needs hold.stop_atr or hold.target_atr"),
                (cfg["volume"]["profile_min_sessions"] > cfg["volume"]["profile_sessions"],
                 "volume.profile_min_sessions: cannot exceed volume.profile_sessions"),
                (cfg["extras"]["rsi"]["min"] >= cfg["extras"]["rsi"]["max"], "extras.rsi.min: must be below extras.rsi.max"),
                (cfg["extras"]["days_to_expiry"]["min"] > cfg["extras"]["days_to_expiry"]["max"],
                 "extras.days_to_expiry.min: cannot be above extras.days_to_expiry.max"),
                (cfg["extras"]["time_window"]["from_minutes_after_open"]
                 >= cfg["extras"]["time_window"]["to_minutes_after_open"],
                 "extras.time_window: from must be before to"),
                # T-3121: only when switched on: the default 60 made every timeframe_minutes 60 config invalid
                (cfg["extras"]["higher_timeframe"]["enabled"]
                 and cfg["extras"]["higher_timeframe"]["minutes"] <= cfg["timeframe_minutes"],
                 "extras.higher_timeframe.minutes: must be above timeframe_minutes")):
            if bad:
                problems.append(text)
    if problems:
        raise ConfigError(problems)
    return cfg


@dataclass(frozen=True)
class IdeaFacts:
    """What the evaluator may know of one idea, all as known at ``at``."""
    idea_id: str
    symbol: str
    direction: int                      # +1 bullish (CE bought, stock bought), -1 bearish
    at: datetime                        # aware
    is_index: bool = False
    spread_pct: float | None = None     # option spread at entry, % of mid
    premium_per_lot: float | None = None
    expiry: str | None = None           # the contract's expiry, ISO date; a cash idea has none
    closed_days: Sequence[tuple[date, float]] | None = None   # T-3165: (session, close) of the day candles; None: from ``bars``


def _condition(key: str, state: str, value=None, why: str = "") -> dict:
    return {"key": key, "state": state, "value": value, "why": why}


class _Known:
    """One idea's view of a series: candles closed by ``at``, indicators on them. ``memo`` shares work between ideas and
    configs of ONE run (key: symbol, candle length, count of closed candles), so a grid costs dictionary reads. Two calls
    with the same key see the same candles: a closed candle holds only bars opened before its close."""

    def __init__(self, symbol: str, bars: Sequence[Bar], at: datetime, memo: dict) -> None:
        self.symbol, self.at, self.memo = symbol, at, memo
        stamps = memo.get(("ts", symbol))
        if stamps is None or len(stamps) != len(bars):
            stamps = [b.ts for b in bars]
            memo[("ts", symbol)] = stamps
        self.cut = bisect_left(stamps, at)
        self.bars = bars[:self.cut]

    def candles(self, minutes: int) -> list[Bar]:
        key = ("candles", self.symbol, minutes, self.cut)
        hit = self.memo.get(key)
        if hit is None:
            step = timedelta(minutes=minutes)
            hit = [c for c in resample(list(self.bars), minutes) if c.ts + step <= self.at]
            self.memo[key] = hit
        return hit

    def values(self, minutes: int, name: str, compute: Callable[[list[Bar]], object]):
        rows = self.candles(minutes)
        key = ("values", self.symbol, minutes, len(rows), rows[-1].ts if rows else None, name)
        if key not in self.memo:
            self.memo[key] = compute(rows)
        return self.memo[key]


def _hlc(rows: Sequence[Bar]) -> tuple[list[float], list[float], list[float]]:
    return [b.high for b in rows], [b.low for b in rows], [b.close for b in rows]


def supertrend_timeframe(signal_minutes: int, floor_minutes: int = SUPERTREND_FLOOR) -> int:
    """The candle Supertrend is read on: the signal's, never below the floor (the owner's rule, the one place it lives)."""
    return max(signal_minutes, floor_minutes)


def dema(values: Sequence[float], period: int) -> list[float | None]:
    """DEMA(period) = 2 x EMA(period) - EMA(EMA(period), period), None until the inner average has warmed up (2 x period - 1
    values). Built on the one EMA. It lives here, not in shared.contracts.indicators, because that file is part of the
    backtest's version: any new code there throws away every backtest result and rebuilds them (T-2641)."""
    once = ind.ema(values, period)
    out: list[float | None] = [None] * len(values)
    first = next((i for i, v in enumerate(once) if v is not None), None)
    if first is None:
        return out
    for i, twice in enumerate(ind.ema(once[first:], period), start=first):
        if twice is not None:
            out[i] = 2 * once[i] - twice
    return out


def average_line(kind: str, values: Sequence[float], period: int) -> list[float | None]:
    return dema(values, period) if kind == "DEMA" else ind.ema(values, period)


def crossed(direction, prev_gap, gap):
    """The owner's rule (6 Nov 2026), the one definition: gap = EMA fast - EMA slow on closed candles. Bullish (+1): the
    previous candle's fast at or below slow, this candle's fast above slow (crossed from below). Bearish (-1): the mirror.
    Floats or arrays; an unknown (NaN) is no cross. T-3121: ``backtest.ema_cross_cuts`` calls this too."""
    return (direction * prev_gap <= 0) & (direction * gap > 0)


def _lines(view: _Known, tf: int, cfg: dict) -> tuple[list, list]:
    """(fast, slow): the averages over the closed candles of ``tf``, the condition's and the chart's one reading."""
    closes = view.values(tf, "closes", lambda r: [b.close for b in r])
    kind, fast_n, slow_n = cfg["average"], cfg["fast"], cfg["slow"]
    return (view.values(tf, f"{kind}{fast_n}", lambda r: average_line(kind, closes, fast_n)),
            view.values(tf, f"{kind}{slow_n}", lambda r: average_line(kind, closes, slow_n)))


def last_cross(fast: Sequence, slow: Sequence, direction: int, search: int) -> int | None:
    """The index of the last candle where ``crossed`` holds for ``direction``, looking back at most ``search`` candles."""
    last = len(fast) - 1
    for i in range(last, max(last - search, 0), -1):
        if slow[i - 1] is None or fast[i - 1] is None:
            break
        if crossed(direction, fast[i - 1] - slow[i - 1], fast[i] - slow[i]):
            return i
    return None


def closed_day_week_trend(closes: Sequence[tuple[date, float]], day: date, trend: Mapping) -> int | None:
    """T-3165: on ``day``, +1 when the average lines of the closed day candles and of the closed week candles are both up, -1 both down, 0 not
    agreed; None when too few candles are held (never a pass). ``closes``: (session, close) in time order. Only sessions before ``day`` count, and a
    week counts once a later calendar week has begun, whatever a holiday or a special session did to it. Research and live read this one rule."""
    days = [(session, close) for session, close in closes if session < day]
    this_week = day.isocalendar()[:2]
    weeks: dict[tuple[int, int], float] = {}
    for session, close in days:
        if session.isocalendar()[:2] != this_week:
            weeks[session.isocalendar()[:2]] = close
    signs = []
    for values in ([close for _, close in days], list(weeks.values())):
        if not values:
            return None
        fast = average_line(trend["average"], values, trend["fast"])
        slow = average_line(trend["average"], values, trend["slow"])
        if fast[-1] is None or slow[-1] is None:
            return None
        signs.append(1 if fast[-1] > slow[-1] else -1 if fast[-1] < slow[-1] else 0)
    return signs[0] if signs[0] == signs[1] else 0


def trend_age(fast: Sequence, slow: Sequence, direction: int) -> int | None:
    """T-3154: how many closed candles before the last the fast average has stayed on ``direction``'s side of the slow, with no
    limit: 0 = it got there on the last candle. None when the last candle is not on that side or the averages are not warm."""
    last = len(fast) - 1
    if last < 0 or fast[last] is None or slow[last] is None or not direction * (fast[last] - slow[last]) > 0:
        return None
    i = last
    while i > 0 and fast[i - 1] is not None and slow[i - 1] is not None and direction * (fast[i - 1] - slow[i - 1]) > 0:
        i -= 1
    return last - i


def _trend_condition(view: _Known, tf: int, direction: int, cfg: dict) -> dict:
    rows = view.candles(tf)
    fast, slow = _lines(view, tf, cfg)
    if not rows or fast[-1] is None or slow[-1] is None:
        return _condition("ema_trend", NO_DATA, None, f"fewer than {cfg['slow']} closed candles")
    age, least = trend_age(fast, slow, direction), cfg["min_age_bars"]
    ok = age is not None and age >= least
    value = {"fast": round(fast[-1], 2), "slow": round(slow[-1], 2), "age_candles": age, "last_closed": rows[-1].ts.isoformat()}
    why = "" if ok else ("fast average on the other side" if age is None else f"running {age} candles, needs {least}")
    return _condition("ema_trend", PASS if ok else FAIL, value, why)


def held_exit(entry: float, direction: int, atr: float | None, at: datetime, bars: Sequence[Bar], hold: Mapping,
              last_day: date | None = None) -> dict:
    """T-3154: where the ``hold`` plan leaves a trade entered at ``entry`` at ``at``, on the underlying. Reads the prices of ``bars`` opened
    at or after ``at``, in order, up to the exit; of the bar after a session's last it uses only the date, to see the session ended.
    {exit_at, price, reason, complete, adds: [{at, price}]}; ``complete`` False: the bars ran out before the plan did (NO_MORE_BARS),
    so the result is unknown, not a loss or a win.
    A stop or target is checked at each bar's open first, so a gap through it fills at the open, not at the level; both inside one
    bar counts as the stop. An add is known at a bar's close and fills at the next bar's open. ``last_day``: the contract's last day."""
    horizon, wanted = hold["horizon"], hold["sessions"]
    stop_atr, target_atr = (hold["stop_atr"], hold["target_atr"]) if atr else (0.0, 0.0)
    stop = entry - direction * stop_atr * atr if stop_atr else None
    target = entry + direction * target_atr * atr if target_atr else None
    add = hold["add_on_strength"]
    adds: list[dict] = []
    add_next = False
    seen, last = 0, None      # sessions after the entry's; the last bar read

    def done(when, price, reason, complete=True) -> dict:
        return {"exit_at": when, "price": price, "reason": reason, "complete": complete, "adds": adds}

    for k in range(bisect_left(bars, at, key=lambda b: b.ts), len(bars)):
        bar = bars[k]
        if last is not None and bar.session != last.session:
            seen += 1
            if horizon == "same_day" or (horizon == "next_close" and seen > 1) or (horizon == "sessions" and seen > wanted):
                return done(last.ts, last.close, "HORIZON")
            if last_day is not None and last.session >= last_day:
                return done(last.ts, last.close, "CONTRACT_LAST_DAY")
            if horizon == "next_open":
                return done(bar.ts, bar.open, "HORIZON")
        if add_next:
            adds.append({"at": bar.ts, "price": bar.open})
            add_next = False
        if stop is not None and direction * (bar.open - stop) <= 0:
            return done(bar.ts, bar.open, "STOP_GAP")
        if target is not None and direction * (bar.open - target) >= 0:
            return done(bar.ts, bar.open, "TARGET_GAP")
        worst, best = (bar.low, bar.high) if direction > 0 else (bar.high, bar.low)
        if stop is not None and direction * (worst - stop) <= 0:
            return done(bar.ts, stop, "STOP")
        if target is not None and direction * (best - target) >= 0:
            return done(bar.ts, target, "TARGET")
        if add["enabled"] and atr and len(adds) < add["max_adds"] and direction * (bar.close - entry) >= add["after_atr"] * atr * (len(adds) + 1):
            add_next = True
        last = bar
    return done(last.ts if last else None, last.close if last else None, "NO_MORE_BARS", False)


def _ema_condition(view: _Known, tf: int, direction: int, cfg: dict) -> tuple[dict, int | None]:
    """(the crossover condition, index of the crossing candle or None). T-3154: mode running reads ``_trend_condition`` instead.
    T-3165: mode off has no average to read: this candle's close is the moment, so it passes as its own start."""
    if cfg["mode"] == "off":
        return _condition("ema_cross", PASS, {"candles_since_cross": 0}), None
    if cfg["mode"] == "running":
        return _trend_condition(view, tf, direction, cfg), None
    slow_n, within = cfg["slow"], cfg["cross_within_bars"]
    rows = view.candles(tf)
    fast, slow = _lines(view, tf, cfg)
    if not rows or fast[-1] is None or slow[-1] is None or len(rows) < 2 or fast[-2] is None or slow[-2] is None:
        return _condition("ema_cross", NO_DATA, None, f"fewer than {slow_n + 1} closed candles"), None
    last = len(rows) - 1
    found = last_cross(fast, slow, direction, CROSS_SEARCH_BARS)
    since = None if found is None else last - found
    aligned = direction * (fast[-1] - slow[-1]) > 0
    ok = aligned and since is not None and (since == within - 1 if cfg["only_that_candle"] else since < within)
    value = {"fast": round(fast[-1], 2), "slow": round(slow[-1], 2), "aligned": aligned, "candles_since_cross": since,
             "last_closed": rows[-1].ts.isoformat()}
    side = "above" if direction > 0 else "below"
    why = ("" if ok else f"fast EMA not {side} slow" if not aligned else
           f"no cross in {CROSS_SEARCH_BARS} candles" if since is None else f"crossed {since} candles before the last")
    return _condition("ema_cross", PASS if ok else FAIL, value, why), (last - since) if ok else None


def _profile_of(view: _Known, idea: IdeaFacts, tf: int, bar: Bar, cfg: dict):
    """The usual volume per time of day of ``bar``'s session, from earlier sessions only; None when too few are held."""
    rows = view.candles(tf)
    sessions, least = cfg["profile_sessions"], cfg["profile_min_sessions"]
    key = ("profile", idea.symbol, tf, bar.session, sessions, least)
    if key not in view.memo:
        view.memo[key] = build_slot_profile([b for b in rows if b.session < bar.session], bar.session, tf, sessions, least)
    return view.memo[key]


def _volume_condition(view: _Known, idea: IdeaFacts, tf: int, cross_at: int | None, cfg: dict) -> dict:
    rows = view.candles(tf)
    if not rows:
        return _condition("volume", NO_DATA, None, "no closed candle")
    bar = rows[cross_at if cross_at is not None else -1]
    if idea.is_index and not bar.volume:
        return _condition("volume", NO_DATA, None, "no volume: no near-month future volume recorded for this candle")
    least = cfg["profile_min_sessions"]
    profile = _profile_of(view, idea, tf, bar, cfg)
    usual = profile.avg.get(slot_of(bar.ts, tf)) if profile is not None else None
    if not usual:
        return _condition("volume", NO_DATA, None, f"fewer than {least} earlier sessions traded at this time of day")
    ratio = bar.volume / usual
    return _condition("volume", PASS if ratio >= cfg["min_ratio"] else FAIL,
                      {"ratio": round(ratio, 2), "candle": bar.ts.isoformat(), "volume": bar.volume, "usual": round(usual, 2)},
                      "" if ratio >= cfg["min_ratio"] else f"{ratio:.2f} x usual, needs {cfg['min_ratio']:g}")


def _supertrend_conditions(view: _Known, tf: int, direction: int, cfg: dict) -> list[dict]:
    out: list[dict] = []
    within, flips = cfg["flip_within_bars"], []
    for period, mult in cfg["settings"]:
        name = f"{period}_{mult:g}"
        line, trend, cross = view.values(
            tf, f"st{name}", lambda r, p=period, m=float(mult): ind.supertrend(*_hlc(r), p, m))
        if not trend or trend[-1] is None:
            if cfg["require_green"]:
                out.append(_condition(f"supertrend_{name}_green", NO_DATA, None, f"fewer than {2 * period + 1} closed candles"))
            flips.append((name, None))
            continue
        with_idea = trend[-1] == direction
        value = {"band": round(line[-1], 2), "close": round(view.candles(tf)[-1].close, 2)}
        if cfg["require_green"]:
            out.append(_condition(f"supertrend_{name}_green", PASS if with_idea else FAIL, value,
                                  "" if with_idea else "against the idea"))
        recent = [i for i in range(len(trend) - 1, max(len(trend) - 1 - within, -1), -1)
                  if cross[i] and trend[i] == direction]
        flips.append((name, bool(with_idea and recent)))
    if not cfg["require_flip"]:
        return out
    if cfg["flip_scope"] == "any":
        known = [ok for _, ok in flips if ok is not None]
        state = PASS if any(known) else FAIL if len(known) == len(flips) else NO_DATA
        out.append(_condition("supertrend_flip_any", state, {n: ok for n, ok in flips},
                              "" if state == PASS else f"none turned within {within} candles"))
    else:
        for name, ok in flips:
            state = NO_DATA if ok is None else PASS if ok else FAIL
            out.append(_condition(f"supertrend_{name}_flip", state, None,
                                  "" if ok else f"did not turn within {within} candles"))
    return out


def _nifty_today(idea: IdeaFacts, nifty_bars: Sequence[Bar], memo: dict) -> list[Bar]:
    """NIFTY's candles of the idea's session, closed by its time."""
    rows = _Known("__NIFTY__", nifty_bars, idea.at, memo).candles(NIFTY_BAR_MINUTES)
    day = idea.at.astimezone(shared.session.IST).date()
    return [b for b in rows if b.session == day]


def _nifty_condition(idea: IdeaFacts, nifty_bars: Sequence[Bar] | None, memo: dict, cfg: dict) -> dict:
    if not nifty_bars:
        return _condition("nifty_day", NO_DATA, None, "no NIFTY bars")
    today = _nifty_today(idea, nifty_bars, memo)
    if not today:
        return _condition("nifty_day", NO_DATA, None, "no NIFTY bar closed yet today")
    step = timedelta(minutes=NIFTY_BAR_MINUTES)
    limit = today[-1].ts + step - timedelta(minutes=LOOKBACK_MINUTES)
    back = [b for b in today if b.ts + step <= limit]
    verdict = with_day(idea.direction, today[0].open, today[-1].close, back[-1].close if back else None,
                       cfg["since_open_pct"], cfg["m60_against_max_pct"])
    ok = verdict["ok"] if cfg["side"] == "with" else verdict["since_open_pct"] <= -cfg["since_open_pct"]
    return _condition("nifty_day", PASS if ok else FAIL,
                      {"since_open_pct": verdict["since_open_pct"], "m60_pct": verdict["m60_pct"]},
                      "" if ok else f"not {cfg['side']} the NIFTY day")


def _expiry_condition(idea: IdeaFacts, cfg: dict) -> dict:
    if not idea.expiry:
        return _condition("days_to_expiry", NO_DATA, None, "no contract expiry recorded")
    day, expiry = idea.at.astimezone(shared.session.IST).date(), date.fromisoformat(str(idea.expiry)[:10])
    sessions = cfg.get("unit") == "sessions"
    days = shared.session.trading_sessions_to_expiry(day, expiry) if sessions else (expiry - day).days
    ok = cfg["min"] <= days <= cfg["max"]
    word = "sessions" if sessions else "days"
    return _condition("days_to_expiry", PASS if ok else FAIL, days, "" if ok else f"{days} {word}, needs {cfg['min']} to {cfg['max']}")


def _gap_condition(view: _Known, idea: IdeaFacts, cfg: dict) -> dict:
    """The session's first open against the last close before it, signed with the idea, from bars opened before its time."""
    day = idea.at.astimezone(shared.session.IST).date()
    first = None
    for i in range(len(view.bars) - 1, -1, -1):
        bar = view.bars[i]
        if bar.session != day:
            if first is None or not bar.close:
                break
            signed = idea.direction * (first.open / bar.close - 1) * 100
            least = cfg["min_pct"]
            ok = {"with": signed >= least, "against": signed <= -least, "none": abs(signed) < least}[cfg["side"]]
            return _condition("gap", PASS if ok else FAIL, round(signed, 2), "" if ok else f"gap {signed:+.2f} % with the idea, needs {cfg['side']}")
        first = bar
    return _condition("gap", NO_DATA, None, "no earlier close, or no bar yet today")


def _strength_condition(view: _Known, idea: IdeaFacts, tf: int, nifty_bars: Sequence[Bar] | None, memo: dict,
                        least: float = 0.0) -> dict:
    """Moved further than NIFTY since the open, the idea's way (the last closed candle against NIFTY's at the same moment)."""
    day = idea.at.astimezone(shared.session.IST).date()
    rows = [b for b in view.candles(tf) if b.session == day]
    today = _nifty_today(idea, nifty_bars, memo) if nifty_bars else []
    if not rows or not today:
        return _condition("strength", NO_DATA, None, "no closed candle yet today, or no NIFTY bars")
    gap = idea.direction * ((rows[-1].close / rows[0].open - 1) - (today[-1].close / today[0].open - 1)) * 100
    ok = gap > least
    return _condition("strength", PASS if ok else FAIL, round(gap, 2), "" if ok else
                      "not stronger than NIFTY the idea's way" if not least else f"not {least:g} points stronger than NIFTY the idea's way")


def _who_matches(kind: str, idea: IdeaFacts) -> bool:
    if kind == "stock":
        return not idea.is_index
    if kind == "index":
        return idea.is_index
    if kind == "other_index":
        return idea.is_index and idea.symbol not in ("NIFTY", "BANKNIFTY")
    if kind == "NIFTY_BANKNIFTY":
        return idea.symbol in ("NIFTY", "BANKNIFTY")
    return idea.symbol == kind


def _day_week_condition(view: _Known, idea: IdeaFacts, cfg: dict) -> dict:
    """T-3165: the session owner names the day; a day it cannot verify, or a last closed day candle not held yet, is no data, never a pass."""
    day = shared.session.session_of(idea.at)
    if day is None:
        return _condition("day_week_trend", NO_DATA, None, "this day is not a verified session")
    key = ("day_week_trend", idea.symbol, day, cfg["average"], cfg["fast"], cfg["slow"], idea.closed_days is None)
    if key not in view.memo:
        closes = idea.closed_days
        if closes is None:
            last_of = {b.session: float(b.close) for b in view.bars if b.session < day}
            closes = sorted(last_of.items())
        closes = [c for c in closes if c[0] < day]
        fresh = bool(closes) and closes[-1][0] == shared.session.previous_session(day)
        view.memo[key] = closed_day_week_trend(closes, day, cfg) if fresh else None
    trend = view.memo[key]
    if trend is None:
        return _condition("day_week_trend", NO_DATA, None, f"too few closed day and week candles, or the last session's day candle is not held ({cfg['average']} {cfg['fast']}/{cfg['slow']})")
    ok = trend == idea.direction
    return _condition("day_week_trend", PASS if ok else FAIL, trend, "" if ok else "the day and week trends do not both agree with this side")


def _orb_reversal_condition(view: _Known, idea: IdeaFacts, tf: int, cfg: dict) -> dict:
    """T-3236: the study's REVERSAL on the session's closed candles of ``tf``: passes only on the candle whose close is the entry, on the idea's
    side. Value: the range, the side first broken and ``stop_level`` (that side's boundary, the study's stop)."""
    from backtest.tools.groww_orb_replication import opening_range, reversal_entry
    minutes = cfg["range_minutes"]
    if minutes % tf:
        return _condition("orb_reversal", NO_DATA, None, f"a {minutes}-minute range is not a whole number of {tf}-minute candles")
    day = idea.at.astimezone(shared.session.IST).date()
    opened = shared.session.fetch_start(day)
    end = opened + timedelta(minutes=minutes)
    today = [b for b in view.candles(tf) if b.session == day]
    rng = [b for b in today if b.ts < end]
    if len(rng) != minutes // tf or rng[0].ts != opened:
        return _condition("orb_reversal", NO_DATA, None, f"the first {minutes} minutes of the session are not all held")
    hi, lo = opening_range(rng)
    after = [b for b in today if b.ts >= end]
    found = reversal_entry([b.close for b in after], hi, lo) if after else None
    side = {"LONG": 1, "SHORT": -1}
    ok = found is not None and found[0] == len(after) - 1 and side[found[1]] == idea.direction
    value = {"range_high": round(hi, 2), "range_low": round(lo, 2), "first_break": None if found is None else found[2].lower(),
             **({"stop_level": round(hi if idea.direction < 0 else lo, 2)} if ok else {})}
    why = ("" if ok else "no reversal yet" if found is None else "the reversal was an earlier candle" if found[0] != len(after) - 1
           else "a reversal the other way")
    return _condition("orb_reversal", PASS if ok else FAIL, value, why)


def _extra_conditions(view: _Known, idea: IdeaFacts, tf: int, extras: dict, nifty_bars, memo: dict) -> list[dict]:
    out: list[dict] = []
    rows = view.candles(tf)
    direction = idea.direction
    if extras["adx"]["enabled"]:
        n, least = extras["adx"]["period"], extras["adx"]["min"]
        series = view.values(tf, f"adx{n}", lambda r: ind.adx(*_hlc(r), n))
        v = series[-1] if series else None
        back = extras["adx"]["rising_over_bars"]
        before = series[-1 - back] if extras["adx"]["rising"] and series and len(series) > back else None
        if v is None or (extras["adx"]["rising"] and before is None):
            out.append(_condition("adx", NO_DATA, None, f"fewer than {2 * n + back} closed candles"))
        else:
            rising = not extras["adx"]["rising"] or v > before
            ok = v >= least and rising
            out.append(_condition("adx", PASS if ok else FAIL, round(v, 1), "" if ok else f"below {least:g}" if v < least else "not rising"))
    if extras["vwap"]["enabled"]:
        day = idea.at.astimezone(shared.session.IST).date()
        if not rows or rows[-1].session != day:
            out.append(_condition("vwap", NO_DATA, None, "no closed candle yet today"))
        else:
            series = view.values(tf, "vwap", lambda r: ind.session_vwap(*_hlc(r), [b.volume for b in r], [b.session for b in r]))
            v = series[-1]
            if v is None:
                out.append(_condition("vwap", NO_DATA, None, "no volume today"))
            else:
                ok = direction * (rows[-1].close - v) > 0
                out.append(_condition("vwap", PASS if ok else FAIL, round(v, 2), "" if ok else "on the wrong side of VWAP"))
    if extras["rsi"]["enabled"]:
        n = extras["rsi"]["period"]
        low, high = extras["rsi"]["min"], extras["rsi"]["max"]
        if direction < 0:
            low, high = 100 - high, 100 - low
        series = view.values(tf, f"rsi{n}", lambda r: ind.rsi([b.close for b in r], n))
        v = series[-1] if series else None
        out.append(_condition("rsi", NO_DATA, None, f"fewer than {n + 1} closed candles") if v is None else
                   _condition("rsi", PASS if low <= v <= high else FAIL, round(v, 1),
                              "" if low <= v <= high else f"outside {low:g}-{high:g}"))
    if extras["time_window"]["enabled"]:
        day = idea.at.astimezone(shared.session.IST).date()
        minutes = (idea.at - shared.session.fetch_start(day)).total_seconds() / 60
        low, high = extras["time_window"]["from_minutes_after_open"], extras["time_window"]["to_minutes_after_open"]
        ok = low <= minutes <= high
        out.append(_condition("time_window", PASS if ok else FAIL, round(minutes), "" if ok else f"outside {low}-{high} min after the open"))
    if extras["higher_timeframe"]["enabled"]:
        minutes, n = extras["higher_timeframe"]["minutes"], extras["higher_timeframe"]["ema"]
        upper = view.candles(minutes)
        series = view.values(minutes, f"ema{n}", lambda r: ind.ema([b.close for b in r], n))
        v = series[-1] if series else None
        if v is None:
            out.append(_condition("higher_timeframe", NO_DATA, None, f"fewer than {n} closed {minutes}-minute candles"))
        else:
            ok = direction * (upper[-1].close - v) > 0
            out.append(_condition("higher_timeframe", PASS if ok else FAIL, round(v, 2), "" if ok else "against the larger trend"))
    if extras["spread"]["enabled"]:
        v, most = idea.spread_pct, extras["spread"]["max_pct"]
        out.append(_condition("spread", NO_DATA, None, "no quote recorded at entry") if v is None else
                   _condition("spread", PASS if v <= most else FAIL, round(v, 2), "" if v <= most else f"above {most:g} %"))
    if extras["premium"]["enabled"]:
        v, most = idea.premium_per_lot, extras["premium"]["max_rupees_per_lot"]
        out.append(_condition("premium", NO_DATA, None, "no premium or lot recorded") if v is None else
                   _condition("premium", PASS if v <= most else FAIL, round(v), "" if v <= most else f"above {most:g} a lot"))
    if extras["nifty_day"]["enabled"]:
        out.append(_nifty_condition(idea, nifty_bars, memo, extras["nifty_day"]))
    if extras["day_week_trend"]["enabled"]:
        out.append(_day_week_condition(view, idea, extras["day_week_trend"]))
    if extras["orb_reversal"]["enabled"]:
        out.append(_orb_reversal_condition(view, idea, tf, extras["orb_reversal"]))
    if extras["days_to_expiry"]["enabled"]:
        out.append(_expiry_condition(idea, extras["days_to_expiry"]))
    if extras["gap"]["enabled"]:
        out.append(_gap_condition(view, idea, extras["gap"]))
    if extras["strength"]["enabled"]:
        out.append(_strength_condition(view, idea, tf, nifty_bars, memo, extras["strength"]["min_pct"]))
    if extras["direction"]["enabled"]:
        ok = idea.direction == DIRECTIONS[extras["direction"]["side"]]
        out.append(_condition("direction", PASS if ok else FAIL, idea.direction, "" if ok else f"not a {extras['direction']['side']}"))
    if extras["who"]["enabled"]:
        ok = _who_matches(extras["who"]["kind"], idea)
        out.append(_condition("who", PASS if ok else FAIL, idea.symbol, "" if ok else "another kind of symbol"))
    return out


def _todays_candles_missing(view: _Known, at: datetime, tf: int) -> bool:
    """A candle of the session should have closed by ``at`` and none is held: yesterday's values would be read as today's."""
    day = at.astimezone(shared.session.IST).date()
    if at - shared.session.fetch_start(day) < timedelta(minutes=tf):
        return False
    rows = view.candles(tf)
    return not rows or rows[-1].session != day


def evaluate_idea(idea: IdeaFacts, bars: Sequence[Bar], config: dict, nifty_bars: Sequence[Bar] | None = None,
                  memo: dict | None = None) -> dict:
    """{idea_id, verdict, conditions, failed, no_data} for one idea. ``bars``: the underlying's bars in time order, any
    candle length up to the timeframe, index bars carrying the near-month future's volume; ``config``: from
    ``validate_config``. QUALIFIES needs every enabled condition to pass; a fail is FAILS; otherwise NO_DATA, never a pass."""
    memo = {} if memo is None else memo
    tf = config["timeframe_minutes"]
    view = _Known(idea.symbol, bars, idea.at, memo)
    if _todays_candles_missing(view, idea.at, tf):
        missing = _condition("bars", NO_DATA, None, "no candle of this session held for this symbol")
        return {"idea_id": idea.idea_id, "verdict": UNKNOWN, "conditions": [missing], "failed": [], "no_data": ["bars"]}
    cross, cross_at = _ema_condition(view, tf, idea.direction, config["ema"])
    conditions = [cross]
    if config["volume"]["enabled"] and not (idea.is_index and config["volume"]["index_volume"] == "off"):
        conditions.append(_volume_condition(view, idea, tf, cross_at, config["volume"]))
    st_tf = supertrend_timeframe(tf, config["supertrend"]["min_timeframe_minutes"])
    conditions += _supertrend_conditions(view, st_tf, idea.direction, config["supertrend"])
    conditions += _extra_conditions(view, idea, tf, config["extras"], nifty_bars, memo)
    failed = [c["key"] for c in conditions if c["state"] == FAIL]
    unknown = [c["key"] for c in conditions if c["state"] == NO_DATA]
    return {"idea_id": idea.idea_id, "verdict": FAILS if failed else UNKNOWN if unknown else QUALIFIES,
            "conditions": conditions, "failed": failed, "no_data": unknown}


def evaluate_all(ideas: Iterable[IdeaFacts], bars_of: Callable[[str], Sequence[Bar]], config: Mapping | None = None,
                 nifty_bars: Sequence[Bar] | None = None, memo: dict | None = None) -> list[dict]:
    """``evaluate_idea`` over many ideas (``bars_of(symbol)`` -> that symbol's bars): the call a job or a test makes."""
    cfg = validate_config(config)
    memo = {} if memo is None else memo
    return [evaluate_idea(idea, bars_of(idea.symbol), cfg, nifty_bars, memo) for idea in ideas]


def chart_lines(idea: IdeaFacts, bars: Sequence[Bar], config: dict, memo: dict | None = None) -> dict:
    """T-3129: what a chart of one idea draws, on the evaluator's own view: the candles closed by the idea's time, so no later
    bar is read. {candles, fast, slow, cross_index (the last crossing candle of the idea's direction anywhere in the held
    candles, or None), supertrend_minutes, supertrends: [{period, multiplier, values per candle}], volume, usual (per candle,
    of the session of the crossing candle or else the last candle)}."""
    memo = {} if memo is None else memo
    view = _Known(idea.symbol, bars, idea.at, memo)
    tf = config["timeframe_minutes"]
    rows = view.candles(tf)
    fast, slow = _lines(view, tf, config["ema"])
    cross_at = last_cross(fast, slow, idea.direction, len(rows)) if rows else None
    st_tf = supertrend_timeframe(tf, config["supertrend"]["min_timeframe_minutes"])
    upper = view.candles(st_tf)
    tf_step, st_step = timedelta(minutes=tf), timedelta(minutes=st_tf)
    closes_at = [b.ts + st_step for b in upper]
    lines = []
    for period, mult in config["supertrend"]["settings"]:
        name = f"{period}_{mult:g}"
        line, _, _ = view.values(st_tf, f"st{name}", lambda r, p=period, m=float(mult): ind.supertrend(*_hlc(r), p, m))
        values = []
        for bar in rows:   # the band as it stood when each candle closed: the last Supertrend candle closed by then
            k = bisect_right(closes_at, bar.ts + tf_step) - 1
            values.append(line[k] if k >= 0 else None)
        lines.append({"period": period, "multiplier": mult, "values": values})
    volume, usual = None, [None] * len(rows)
    rule_applies = config["volume"]["enabled"] and not (idea.is_index and config["volume"]["index_volume"] == "off")
    if rows:
        volume = _volume_condition(view, idea, tf, cross_at, config["volume"])
        profile = _profile_of(view, idea, tf, rows[cross_at if cross_at is not None else -1], config["volume"])
        day = rows[cross_at if cross_at is not None else -1].session
        if profile is not None:
            usual = [profile.avg.get(slot_of(b.ts, tf)) if b.session == day else None for b in rows]
    return {"candles": rows, "fast": fast, "slow": slow, "cross_index": cross_at, "supertrend_minutes": st_tf, "supertrends": lines,
            "volume": volume, "volume_rule_applies": rule_applies, "usual": usual}
