"""The studied alert channel's ideas as explicit, pre-registered test rules on OUR bars. RESEARCH, SIMULATED, UNCALIBRATED.

What this module is: pure functions (numpy arrays in, dicts out; no I/O, no clock, no service import) that
1. turn a symbol's 1-minute bars into per-session views (previous-day levels, closed 5 / 15 / 30-minute bars and their EMA
   trend; ``build_days``);
2. detect the five idea types the channel's posts fall into (``RULES``; the audit's labels A to E), each as one explicit
   rule with fixed parameters registered in ``REGISTRY`` BEFORE any result;
3. price a long option from the underlying with the backtest's own MODELLED premium (Black-Scholes, VIX_PATH IV, the
   engine's tick rounding; MODELLED = UNVALIDATED, the modelled-vs-real gap is measured elsewhere) and run a premium plan
   (stop %, target ladder, partial booking, stop to cost, time exit) on it with the research execution model (bid is the
   mid x (1 - half-spread), a stop-market fills at the worse of the stop and the bar's open, a resting target needs the bid
   to trade THROUGH it, a bar touching both counts as the stop, T-053) and the dated charges (``plan_trade``).

No look-ahead, by construction and by test (``tests/test_t4262_channel_rules.py``): a signal is decided on a CLOSED bar,
its order is placed at that bar's end and fills in the first 1-minute bar that opens at or after it; levels use the
previous session only; the EMA of a bar uses closes up to that bar.

Nothing here changes an alert, a card, a gate or a setting; decision support only, no order code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np

import shared.session
from shared.contracts import engine_bars, indicators
from shared.contracts.bar import Bar
from shared.session import IST

# Every clock time below comes from the one session owner (shared.session): the open of the intraday bar grid
# (``open_minute``), the plan's same-day time exit (``flat_minute``). A rule's window is "minutes after the open".
LABEL = ("SIMULATED / UNCALIBRATED: the studied channel's idea types as explicit rules on our bars; underlying moves are "
         "recorded data, option premiums are MODELLED (Black-Scholes, UNVALIDATED) unless a row says REAL_OPTION; "
         "spread and slippage from the measured friction table (Oct-Nov 2026 quotes), charges from the dated schedule")


# ------------------------------------------------------------------------------------------------ bars -> sessions

def open_minute(day: date) -> int:
    """The minute of the day the intraday bar grid of ``day`` starts (shared.session.bar_grid_anchor, the regular open)."""
    t = shared.session.bar_grid_anchor(day)
    return t.hour * 60 + t.minute


def flat_minute(day: date) -> int | None:
    """The plan's same-day time exit: bars opening before it are held. The continuous close of the cash market when a closing
    auction follows it (the auction bars are flat), else 15 minutes before the close (the earlier eras trade to the close).
    None when the schedule has no era for ``day`` (fail closed: no time exit is guessed)."""
    close = shared.session.resolve_time("CM_CAS.close", day)
    official = shared.session.resolve_time("CM_CAS.official_close", day)
    if close is None or official is None:
        return None
    c, o = close.hour * 60 + close.minute, official.hour * 60 + official.minute
    return c if o - c >= 5 else c - 15


def session_arrays(rows) -> dict[date, np.ndarray]:
    """{session: (n, 5) array [minute of day, open, high, low, close]} from (aware datetime, o, h, l, c) rows, sorted by
    time, bars with a non-positive price dropped."""
    out: dict[date, list] = {}
    for ts, o, h, l, c in rows:
        local = ts.astimezone(IST)
        if o > 0 and h > 0 and l > 0 and c > 0:
            out.setdefault(local.date(), []).append((local.hour * 60 + local.minute, o, h, l, c))
    return {d: np.array(sorted(v), dtype=float) for d, v in sorted(out.items())}


def day_epoch(session: date) -> float:
    """Epoch seconds of 00:00 IST of a session."""
    return datetime(session.year, session.month, session.day, tzinfo=IST).timestamp()


def fold_minutes(arr: np.ndarray, session: date, minutes: int) -> np.ndarray:
    """Closed ``minutes``-bars of one session through the ONE resampler (shared.contracts.engine_bars.resample, the grid
    anchored at the session's open): rows [end minute, open, high, low, close]; ``end`` is when the bar is known."""
    if len(arr) == 0:
        return np.zeros((0, 5))
    base = day_epoch(session)
    rows = [Bar(datetime.fromtimestamp(base + m * 60.0, IST), o, h, l, c, 0.0) for m, o, h, l, c in arr.tolist()]
    anchor = datetime.combine(session, shared.session.bar_grid_anchor(session), IST)
    out = engine_bars.resample(rows, minutes, anchor, open_of=lambda r: r.ts)
    return np.array([((b.at.timestamp() - base) / 60.0 + minutes, b.open, b.high, b.low, b.close) for b in out], dtype=float)


def trend_ema(values: np.ndarray, length: int) -> np.ndarray:
    """The EMA of ``shared.contracts.indicators.ema`` (SMA-seeded) as an array, NaN before ``length`` values; causal: element
    k uses values 0..k only."""
    return np.array([np.nan if v is None else v for v in indicators.ema([float(x) for x in values], length)], dtype=float)


@dataclass
class Day:
    """One session of one symbol, as the rules see it. ``bars[tf]`` rows [end, o, h, l, c] of the closed tf-minute bars;
    ``trend[tf]`` the EMA slope sign (+1 up / -1 down / 0 flat) AFTER each such bar (same length); ``prev_*``: the previous
    trading session's high, low and close (None on the first session held)."""
    session: date
    arr: np.ndarray
    pdh: float | None
    pdl: float | None
    pdc: float | None
    bars: dict[int, np.ndarray] = field(default_factory=dict)
    trend: dict[int, np.ndarray] = field(default_factory=dict)
    prev_session: date | None = None
    open_min: int = 0          # the minute of the day the bar grid starts (shared.session)
    flat_min: int = 0          # the plan's same-day time exit minute (shared.session)


TFS = (5, 15, 30)
# The trend flag is the slope of the EMA of the closes of the timeframe (up = close above its EMA). Length 34 is the one
# of {5, 9, 13, 20, 21, 34, 50} that best reproduces the audit's own "ema15_up" / "ema30_up" flags (92.5 % of 1,028 and
# 92.7 % of 902 idea times on 22 names; 20 gave 88.9 % / 88.3 %). Fitted to the audit's FLAGS only, never to a result.
EMA_LEN = 34


def build_days(sessions: dict[date, np.ndarray], ema_len: int = EMA_LEN, tfs=TFS) -> list[Day]:
    """Per-session views of a symbol. The EMA of each timeframe runs over the whole history (a session's first bars carry
    the earlier sessions' state); the previous-day levels come from the previous session held in ``sessions``."""
    keys = [d for d in sorted(sessions) if flat_minute(d) is not None]     # a day the schedule does not cover has no time exit
    per_tf: dict[int, dict[date, np.ndarray]] = {tf: {d: fold_minutes(sessions[d], d, tf) for d in keys} for tf in tfs}
    trend: dict[int, dict[date, np.ndarray]] = {}
    for tf in tfs:
        closes = np.concatenate([per_tf[tf][d][:, 4] for d in keys]) if keys else np.zeros(0)
        e = trend_ema(closes, ema_len)
        slope = np.sign(np.nan_to_num(np.diff(e, prepend=e[:1] if len(e) else e))).astype(int)   # warm-up (NaN): no trend
        at, trend[tf] = 0, {}
        for d in keys:
            n = len(per_tf[tf][d])
            trend[tf][d] = slope[at:at + n]
            at += n
    days = []
    for i, d in enumerate(keys):
        prev = sessions[keys[i - 1]] if i else None
        days.append(Day(d, sessions[d], float(prev[:, 2].max()) if prev is not None else None,
                        float(prev[:, 3].min()) if prev is not None else None,
                        float(prev[-1, 4]) if prev is not None else None,
                        {tf: per_tf[tf][d] for tf in tfs}, {tf: trend[tf][d] for tf in tfs},
                        keys[i - 1] if i else None, open_minute(d), flat_minute(d)))
    return days


def trend_at(day: Day, tf: int, end_min: float) -> int:
    """The EMA slope sign of timeframe ``tf`` after the last bar closed at or before ``end_min`` (0 if none yet today: the
    previous session's last slope is not used, a conservative reading)."""
    ends = day.bars[tf][:, 0] if len(day.bars[tf]) else np.zeros(0)
    k = int(np.searchsorted(ends, end_min, side="right")) - 1
    return int(day.trend[tf][k]) if k >= 0 else 0


# --------------------------------------------------------------------------------------------------------- rules

@dataclass(frozen=True)
class Signal:
    rule: str
    side: str            # "CE" (buy a call: the underlying is expected up) or "PE"
    session: date
    decision_min: int    # the closed bar's end: the order goes out at this minute
    spot: float          # that bar's close
    tf: int
    why: str = ""


@dataclass(frozen=True)
class RuleSpec:
    """One registered rule. Every number is UNCALIBRATED (read off the channel's posts, never fitted on a result)."""
    rule: str
    words: str
    first_min: int          # earliest decision, in minutes after the open (the bar must have closed)
    last_min: int           # latest decision, in minutes after the open
    source: str             # which of the audit's observations this rule restates


# Windows are minutes AFTER THE OPEN (the open is the session owner's); every number UNCALIBRATED.
FIRST_A = 15            # rule A: from the first closed 15-minute bar (09:30 on a 09:15 open)
OPENING_RANGE = 30      # the opening range is the first 30 minutes; rules B, C, CT and CR start when it is complete
ENTRY_LAST_MIN = 315    # no new idea later than this (the channel's ideas thin out in the last hour; 14:30 on a 09:15 open)
C_LAST = 120            # rule C: until 11:15
DE_FIRST, DE_LAST = 45, 285   # rules D and E: 10:00 to 14:00
NEAR_EXTREME_PCT = 0.5          # rule D: the close within 0.5 % of the day's low (high) of the trade's own side


def _scan(day: Day, tf: int, first: int, last: int):
    """The closed tf bars ending ``first`` to ``last`` minutes after the open: (index, end, o, h, l, c)."""
    b = day.bars[tf]
    for k in range(len(b)):
        if first <= b[k, 0] - day.open_min <= last:
            yield k, int(b[k, 0]), b[k, 1], b[k, 2], b[k, 3], b[k, 4]


def rule_a(day: Day, tf: int) -> Signal | None:
    """A: the first closed ``tf`` bar of the session at or after 09:30 that closes beyond the previous day's high (call) or
    low (put), with the 15-minute EMA slope on the same side."""
    if day.pdh is None:
        return None
    for _k, end, _o, _h, _l, c in _scan(day, tf, FIRST_A, ENTRY_LAST_MIN):
        t15 = trend_at(day, 15, end)
        if c > day.pdh and t15 > 0:
            return Signal("A", "CE", day.session, end, c, tf, "close above previous-day high, 15m trend up")
        if c < day.pdl and t15 < 0:
            return Signal("A", "PE", day.session, end, c, tf, "close below previous-day low, 15m trend down")
    return None


def opening_range(day: Day, minutes: int = OPENING_RANGE) -> tuple[float, float] | None:
    """(high, low) of the first ``minutes`` minutes after the open."""
    a = day.arr
    sel = a[(a[:, 0] >= day.open_min) & (a[:, 0] < day.open_min + minutes)]
    return (float(sel[:, 2].max()), float(sel[:, 3].min())) if len(sel) else None


def rule_b(day: Day, tf: int) -> Signal | None:
    """B: the first closed ``tf`` bar from 09:45 that closes beyond the 30-minute opening range, with the 15-minute trend."""
    rng = opening_range(day)
    if rng is None:
        return None
    hi, lo = rng
    for _k, end, _o, _h, _l, c in _scan(day, tf, OPENING_RANGE, ENTRY_LAST_MIN):
        t15 = trend_at(day, 15, end)
        if c > hi and t15 > 0:
            return Signal("B", "CE", day.session, end, c, tf, "close above the 30-minute opening range, 15m trend up")
        if c < lo and t15 < 0:
            return Signal("B", "PE", day.session, end, c, tf, "close below the 30-minute opening range, 15m trend down")
    return None


def rule_c(day: Day, tf: int = 15) -> Signal | None:
    """C: inside the previous day's range and the 30-minute opening range, both trends the same way: the first closed
    15-minute bar from 09:45 to 11:15, traded with the trend."""
    rng = opening_range(day)
    if rng is None or day.pdh is None:
        return None
    hi, lo = rng
    for _k, end, _o, _h, _l, c in _scan(day, 15, OPENING_RANGE, C_LAST):
        t15, t30 = trend_at(day, 15, end), trend_at(day, 30, end)
        if day.pdl < c < day.pdh and lo <= c <= hi and t15 != 0 and t15 == t30:
            return Signal("C", "CE" if t15 > 0 else "PE", day.session, end, c, 15, "inside both ranges, 15m and 30m trend aligned")
    return None


def rule_d(day: Day, tf: int = 15) -> Signal | None:
    """D: against both trends (a reversal): both EMA slopes down and the bar closes up within ``NEAR_EXTREME_PCT`` of the
    day's low so far (call), or both up and the bar closes down within it of the day's high (put); 10:00 to 14:00."""
    a = day.arr
    for _k, end, o, _h, _l, c in _scan(day, 15, DE_FIRST, DE_LAST):
        seen = a[a[:, 0] < end]
        if not len(seen):
            continue
        t15, t30 = trend_at(day, 15, end), trend_at(day, 30, end)
        lo, hi = float(seen[:, 3].min()), float(seen[:, 2].max())
        if t15 < 0 and t30 < 0 and c > o and (c - lo) / lo * 100 <= NEAR_EXTREME_PCT:
            return Signal("D", "CE", day.session, end, c, 15, "both trends down, up bar near the day low")
        if t15 > 0 and t30 > 0 and c < o and (hi - c) / hi * 100 <= NEAR_EXTREME_PCT:
            return Signal("D", "PE", day.session, end, c, 15, "both trends up, down bar near the day high")
    return None


def rule_e(day: Day, tf: int = 15) -> Signal | None:
    """E: mixed trend signals: the 15-minute and 30-minute slopes disagree; traded with the 15-minute slope; first such
    closed 15-minute bar from 10:00 to 14:00."""
    for _k, end, _o, _h, _l, c in _scan(day, 15, DE_FIRST, DE_LAST):
        t15, t30 = trend_at(day, 15, end), trend_at(day, 30, end)
        if t15 != 0 and t30 != 0 and t15 != t30:
            return Signal("E", "CE" if t15 > 0 else "PE", day.session, end, c, 15, "15m and 30m trends disagree, with the 15m")
    return None


def rule_ctrl_trend(day: Day, tf: int = 15) -> Signal | None:
    """CONTROL T: the first closed 15-minute bar from 09:45 traded with the 15-minute trend: no level, no filter (what the
    trend alone does)."""
    for _k, end, _o, _h, _l, c in _scan(day, 15, OPENING_RANGE, ENTRY_LAST_MIN):
        t15 = trend_at(day, 15, end)
        if t15 != 0:
            return Signal("CT", "CE" if t15 > 0 else "PE", day.session, end, c, 15, "control: with the 15m trend at 09:45")
    return None


def rule_ctrl_coin(day: Day, tf: int = 15) -> Signal | None:
    """CONTROL R: the first closed 15-minute bar from 09:45, the side by a fixed pseudo-random draw of the session date:
    the null of 'any direction at the same time' (no information)."""
    h = (day.session.toordinal() * 2654435761) % 1000003
    for _k, end, _o, _h, _l, c in _scan(day, 15, OPENING_RANGE, OPENING_RANGE):
        return Signal("CR", "CE" if h % 2 == 0 else "PE", day.session, end, c, 15, "control: coin side at 09:45")
    return None


REGISTRY: dict[str, RuleSpec] = {
    "A": RuleSpec("A", "previous-day high / low break with the trend (close beyond, 15m EMA slope)", FIRST_A, ENTRY_LAST_MIN,
                  "setup A, 1,104 of 1,846 context-read ideas: spot median 0.16 % beyond the previous-day level"),
    "B": RuleSpec("B", "30-minute opening-range break with the trend", OPENING_RANGE, ENTRY_LAST_MIN, "setup B, 126 ideas"),
    "C": RuleSpec("C", "inside the previous-day and opening range, 15m and 30m trend aligned", OPENING_RANGE, C_LAST,
                  "setup C, 192 ideas: median 34 minutes from the open"),
    "D": RuleSpec("D", "against both trends: a bounce bar near the day's extreme (reversal)", DE_FIRST, DE_LAST,
                  "setup D, 282 ideas: spot near the day low, counter-trend calls on indices"),
    "E": RuleSpec("E", "mixed trend signals, with the 15m slope", DE_FIRST, DE_LAST, "setup E, 142 ideas"),
    "CT": RuleSpec("CT", "control: with the 15m trend at 09:45, no level", OPENING_RANGE, ENTRY_LAST_MIN, "control"),
    "CR": RuleSpec("CR", "control: coin-flip side at 09:45", OPENING_RANGE, OPENING_RANGE, "control (null)"),
}
RULES = {"A": rule_a, "B": rule_b, "C": rule_c, "D": rule_d, "E": rule_e, "CT": rule_ctrl_trend, "CR": rule_ctrl_coin}


def tf_for(is_index: bool) -> int:
    """The signal timeframe: 5-minute for an index, 15-minute for a stock (the audit's chart reads: entry on a candle CLOSE
    beyond a level, 5-minute on index charts, 15-minute on stock charts; 13 charts, UNCALIBRATED)."""
    return 5 if is_index else 15


def signals_for_day(day: Day, is_index: bool, rules=tuple(RULES)) -> list[Signal]:
    out = []
    tf = tf_for(is_index)
    for r in rules:
        s = RULES[r](day, tf)
        if s is not None:
            out.append(s)
    return out


# ---------------------------------------------------------------------------------------- underlying path outcome

def fill_index(day: Day, decision_min: int) -> int | None:
    """The index into the 1-minute array of the first minute that opens at or after the decision minute (None when none)."""
    k = int(np.searchsorted(day.arr[:, 0], decision_min, side="left"))
    return k if k < len(day.arr) else None


HORIZONS = (15, 30, 60, 120)


def underlying_path(day: Day, sig: Signal) -> dict | None:
    """What the underlying did after the signal, in the signal's direction (a call: up), from the entry minute's OPEN:
    the return after each horizon (minutes) and to the 15:15 close, the best (MFE) and worst (MAE) excursion to the close,
    all in percent of the entry price. Recorded prices only: no option model."""
    k = fill_index(day, sig.decision_min)
    if k is None:
        return None
    a = day.arr[k:]
    a = a[a[:, 0] < day.flat_min]
    if not len(a):
        return None
    sgn = 1.0 if sig.side == "CE" else -1.0
    p0 = a[0, 1]
    out = {"entry_min": int(a[0, 0]), "p0": float(p0)}
    for h in HORIZONS:
        j = a[a[:, 0] < a[0, 0] + h]
        out[f"ret_{h}m"] = round(sgn * (j[-1, 4] / p0 - 1) * 100, 4)
    out["ret_close"] = round(sgn * (a[-1, 4] / p0 - 1) * 100, 4)
    best = a[:, 2].max() if sgn > 0 else a[:, 3].min()
    worst = a[:, 3].min() if sgn > 0 else a[:, 2].max()
    out["mfe_pct"] = round(sgn * (best / p0 - 1) * 100, 4)
    out["mae_pct"] = round(sgn * (worst / p0 - 1) * 100, 4)
    return out
