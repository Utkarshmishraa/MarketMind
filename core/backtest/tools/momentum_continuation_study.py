"""Owner 7 Nov 2026 ("M&M already made 3-4 big green candles, that is our target to capture"; "we need to predict that one and two days only"): at a day's
close, which stocks keep going over the next 1, 2 and 3 sessions, and does that pay after costs on options? RESEARCH ONLY, EXPLORATORY: no Kite; read-only on
an after-close copy; nothing here changes a live rule. Development sessions only, cut before any candle exists (``ema_cross_timeframes_study.development_bars``);
the one exception is ``--illustrate``, which reads one named stock's and NIFTY's day bars of one named week AFTER the rule is frozen, as the owner asked, and
scores nothing.

Everything in PREREG was written before any outcome was computed; its digest goes into the research record. Facts are read from the stored day candles (and one
from the 5-minute bars) up to and including that day's close, mirrored for falls: on the put side "up" means down, so every fact is on the trade's side.

Two entries, never mixed:
* open: the next session's first 5-minute open, the first price anyone can act on once the close is known. THE VERDICT READS THIS ONE.
* close: that day's last 5-minute close, on the IV known after it. It assumes the facts could be read before the bell, which they cannot be in full, so it is a
  best case. Stored closes of the newest day can be pre-auction; development ends in April 2024, so that newest day is not in these figures.

Exit: the close of the 1st, 2nd or 3rd session after the decision day. Two figures, never mixed: UNDERLYING, the share's move, and MODELLED, a Black-Scholes premium
at the engine's IV (``owner_method_study``'s pricing), an UPPER BOUND (``backtest.model_bound``), at the money, net of the measured friction per side and the
dated charges, per one lot of today's lot. Plans: monthly for 1, 2 or 3 sessions (a stock rolls clear of its expiry week as live does, ``stock_ema45_hold_study``),
and a weekly-type contract for 1 session: a real weekly on an index; on a stock NO SUCH CONTRACT IS LISTED, so it is a modelled 7-day option that could not be bought.

The universe is today's F&O stocks: SURVIVORSHIP IS IN EVERY FIGURE (no point-in-time list reaches these years), and a stock is priced on sessions before it had
options. Sector = today's catalogue industry.
Price-banded rows are left out (``price_banded``): a stock locked at a fixed circuit limit had no derivatives then, because F&O stocks carry no fixed band, and nothing could be bought on those days. The first run
showed why: "5+ big candles in a row" was PATANJALI in 2020 and other locked names, with a modelled +46 %. This cut was added after that first run and before any rule of the second was read; both runs' tries are counted.
 Results and event days: the stored downloads begin in Oct 2026, so none reach a development session: fact not usable.

The owner's pullback (added 7 Nov, declared here before any figure was read): in a move on the side, price touches or dips slightly under the 20 EMA and closes back above it.
``touched``: the candle before stood on the side (EMA 9 over EMA 20, its close over EMA 20), this candle's low reached the band around EMA 20 and it closed back above; mirrored for falls.
Read on day candles and on 5- and 15-minute candles. Two tests: (a) at the day's close, as a condition of the search and on its own separate line, every outcome and control above;
(b) entered right after the first touch of the session on the next 5-minute open, held to that day's close and the close of the next 1, 2 and 3 sessions: UNDERLYING only, against the same
stock entered at every 15-minute clock of the same day (so a rising market is not credited to the touch) and the luck test on moved days. Both pools, stocks and indexes.

Controls on the same picks: the base rate (every stock on every day); every stock on the days the rule fired, as many times as it fired; random picks of the same
number on the same days; the luck test, whole days moved with ONE map over the shared calendar (common market days stay together, a stock's drift stays in the
shuffled figure), and a circular time-shift as the harsher reading. With few draws a 95 % line is itself noisy, so the premium lines of the stocks are read on more maps (``--more-luck``). The best of all tries is compared with the best of all tries on each shuffle.

    python -m backtest.tools.momentum_continuation_study --data <copy> --work <dir> --calendar
    python -m backtest.tools.momentum_continuation_study --data <copy> --work <dir> --build --shard k/n
    python -m backtest.tools.momentum_continuation_study --work <dir> --data <copy> --assemble
    python -m backtest.tools.momentum_continuation_study --work <dir> --search --shard k/n [--shuffles 150 --shifts 50]
    python -m backtest.tools.momentum_continuation_study --work <dir> --more-luck --shard k/n --shuffles 150 --shifts 150
    python -m backtest.tools.momentum_continuation_study --work <dir> --report --out <json> --txt <txt> [--summary <txt>] [--record]
    python -m backtest.tools.momentum_continuation_study --work <dir> --data <copy> --illustrate --rule "<rule>" --out <json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

import numpy as np

from backtest import ema_cross_cuts as ec
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import owner_method_study as o
from backtest.tools import stock_ema45_hold_study as hold
from backtest.tools.setup_search import SPLITS, wait_for_memory
from shared.contracts import indicators as ind
from shared.contracts.option_facts import bs_price
from shared.contracts.strikes import atm_strike

TICKET = "T-3165"     # the owner's follow-up on the same day; its own ticket number is given when the lead files it
STUDY = "backtest.tools.momentum_continuation_study"
LABEL = ("EXPLORATORY, paper, not advice. Development sessions only, no holdout spent. MODELLED = Black-Scholes premium at the engine's IV, an UPPER BOUND, never a recorded price. "
         "Friction: measured table, 16 sessions of one rising market, not a spread of any earlier year. Universe: today's F&O stocks, so survivorship is in every figure. "
         "Rupees: one lot of today's lot size. Every value is a PARAMETER UNDER TEST.")

ENTRIES = ("open", "close")
PLANS = ("1 session, weekly-type", "1 session, monthly", "2 sessions, monthly", "3 sessions, monthly")
PLAN_HOLD = (1, 1, 2, 3)
PLAN_CODE = ("1w", "1m", "2m", "3m")
HOLDS = (1, 2, 3)
SIDES = ((1, "CE"), (-1, "PE"))
SYNTHETIC_WEEK_DAYS = 7
ATR_PERIOD, RSI_PERIOD, VOLUME_DAYS, YEAR_DAYS, MIN_YEAR_DAYS = 14, 14, 20, 252, 120
BIG_ATR = 0.5                   # a "big" candle: the close moved at least this many ATRs of the day before
MAX_DAY_MISMATCH = 0.05         # a 5-minute close this far from the day candle's: the two series disagree (a split in one of them); no outcome on that row
MIN_TRAIN, MIN_TEST, MIN_SPLITS = 100, 30, 3
MIN_PEERS = 3
MAX_TRIPLE_PICKS = 30_000       # a rule of three conditions picking about 16 names every day of the sample selects nothing; left out before any outcome was read, counted
N_SHUFFLES, N_SHIFTS = 100, 50
FIRST_RUN_TRIES = 559_542 + 16_044     # the run thrown away for the locked names, and the index pool's rerun once the cut wrongly reached the indexes (rules x outcomes): their tries still count
FLAT_DAY_PCT = 0.1              # a day's whole range under this % of the close: it never traded away from one price
LIMITS_PCT = (2.0, 5.0, 10.0, 20.0)      # the fixed circuit levels as generally known, NOT checked against an NSE source: UNVALIDATED, used only to leave rows out of this research table
LIMIT_TOLERANCE_PCT = 0.1
BAND_LOOKBACK = 60              # sessions a lock counts for: the stock is still inside a band regime
STRETCH_EMA_PCT, STRETCH_RSI = 10.0, 70.0     # the watchlist study's stretch: at least 10 % from EMA 20 (or) RSI 70+, on the trade's side
TOUCH_DAY = (0.2, 1.0)          # % above and % under EMA 20 that counts as touching or dipping slightly under it, day candles
TOUCH_INTRADAY = (0.05, 0.3)    # the same on 5- and 15-minute candles; both pairs are PARAMETERS UNDER TEST
TOUCH_TFS = (5, 15)
TOUCH_HOLDS = (0, 1, 2, 3)      # 0 = that day's close
HOUR_AGO = 315                  # minutes after the open, an hour before a normal session's close
BIG_RUN_BUCKETS = (0, 1, 2, 3, 4, 5)
BENCHMARK_KEY = "model_gain_rs_per_trade"

# (id, fact, comparison, value). Conditions on one fact are never combined. All on the trade's side.
CONDITIONS = (
    ("up 2+ closes in a row", "run", ">=", 2), ("up 3+ closes in a row", "run", ">=", 3), ("up 4+ closes in a row", "run", ">=", 4),
    ("2+ big candles in a row", "big_run", ">=", 2), ("3+ big candles in a row", "big_run", ">=", 3), ("4+ big candles in a row", "big_run", ">=", 4),
    ("run worth 3+ ATR", "run_atr", ">=", 3.0), ("run worth 5+ ATR", "run_atr", ">=", 5.0),
    ("today under 1 ATR", "move1_atr", "<", 1.0), ("today 1+ ATR", "move1_atr", ">=", 1.0), ("today 2+ ATR", "move1_atr", ">=", 2.0),
    ("3 days 2+ ATR", "move3_atr", ">=", 2.0), ("3 days 4+ ATR", "move3_atr", ">=", 4.0),
    ("volume 1.5x", "volume", ">=", 1.5), ("volume 2x", "volume", ">=", 2.0), ("volume 3x", "volume", ">=", 3.0),
    ("closed in top 30 % of the day", "close_pos", ">=", 0.7), ("closed in top 10 % of the day", "close_pos", ">=", 0.9),
    ("SuperTrend on side", "st_age", ">=", 0), ("SuperTrend flipped within 3 days", "st_age", "<=", 2), ("SuperTrend flipped within 10 days", "st_age", "<=", 9),
    ("EMA 9/20 on side", "ema_age", ">=", 0), ("EMA 9/20 crossed within 3 days", "ema_age", "<=", 2), ("EMA 9/20 crossed within 10 days", "ema_age", "<=", 9),
    ("under 5 % from EMA 20", "dist_ema20", "<", 5.0), ("5 %+ from EMA 20", "dist_ema20", ">=", 5.0), ("10 %+ from EMA 20", "dist_ema20", ">=", 10.0),
    ("within 2 % of the year's extreme", "dist_extreme", "<", 2.0), ("10 %+ from the year's extreme", "dist_extreme", ">=", 10.0),
    ("RSI day under 70", "rsi_day", "<", 70.0), ("RSI day 60+", "rsi_day", ">=", 60.0), ("RSI day 70+", "rsi_day", ">=", 70.0),
    ("RSI week under 70", "rsi_week", "<", 70.0), ("RSI week 60+", "rsi_week", ">=", 60.0), ("RSI week 70+", "rsi_week", ">=", 70.0),
    ("weekly trend on side", "week_trend", "==", 1), ("day and week trend on side", "both_trend", "==", 1),
    ("beat NIFTY by 1 % today", "rel1", ">=", 1.0), ("beat NIFTY by 2 % today", "rel1", ">=", 2.0), ("beat NIFTY by 3 % over 3 days", "rel3", ">=", 3.0),
    ("NIFTY with the side today", "nifty_day", ">=", 0.0), ("NIFTY 0.5 %+ with the side today", "nifty_day", ">=", 0.5), ("NIFTY against the side today", "nifty_day", "<", 0.0),
    ("NIFTY day and week trend on side", "nifty_trend", "==", 1), ("NIFTY day and week trend against", "nifty_trend", "==", -1),
    ("sector with the side today", "sector_day", ">=", 0.0), ("sector 0.5 %+ with the side today", "sector_day", ">=", 0.5),
    ("gapped 0.5 %+ with the side", "gap", ">=", 0.5), ("gapped against the side", "gap", "<", 0.0),
    ("last hour moved 0.25+ ATR", "last_hour", ">=", 0.25),
    ("pullback to the daily EMA 20", "pull_day", "==", 1), ("pullback to a 15-minute EMA 20", "pull_15", "==", 1), ("pullback to a 5-minute EMA 20", "pull_5", "==", 1),
)
ACROSS = ("nifty_day", "nifty_trend", "sector_day", "rel1", "rel3")     # facts across names, added when the table is put together
PULLBACKS = ("pullback to the daily EMA 20", "pullback to a 15-minute EMA 20", "pullback to a 5-minute EMA 20")
OWN_FACTS = tuple(dict.fromkeys(c[1] for c in CONDITIONS if c[1] not in ACROSS)) + ("ret1", "ret3")
PREREG = {"ticket": TICKET, "facts": [list(c) for c in CONDITIONS], "banded": [FLAT_DAY_PCT, LIMITS_PCT, LIMIT_TOLERANCE_PCT, BAND_LOOKBACK], "max_conditions": 3, "max_triple_picks": MAX_TRIPLE_PICKS, "entries": ENTRIES, "plans": PLANS, "big_atr": BIG_ATR, "min": [MIN_TRAIN, MIN_TEST, MIN_SPLITS], "splits": [list(map(list, s)) for s in SPLITS],
          "stretch": [STRETCH_EMA_PCT, STRETCH_RSI], "touch": [TOUCH_DAY, TOUCH_INTRADAY, TOUCH_TFS, TOUCH_HOLDS],
          "passes": "entry open, modelled premium: walk-forward mean net % above the 95 % line of the best of ALL premium tries on moved days AND on shifted days; above every-stock-same-day in at least 3 of its walk-forward windows and pooled, with a day-clustered t >= 2; rupees a lot less the model benchmark above 0; stressed % above 0; one-position-at-a-time mean above 0"}


def config_version() -> str:
    return hashlib.sha256(json.dumps(PREREG, sort_keys=True).encode()).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- pure: facts

def _floats(values) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in values], dtype=float)


def _runs(flags: np.ndarray) -> np.ndarray:
    """Per day, how many days in a row ``flags`` held, ending today."""
    out = np.zeros(len(flags), dtype=np.int32)
    run = 0
    for i, f in enumerate(flags):
        run = run + 1 if f else 0
        out[i] = run
    return out


def _age_on_side(on: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Per day, sessions since the line got to this side (0 = today); NaN when it is not on this side or not known."""
    out = np.full(len(on), np.nan)
    age = -1
    for i in range(len(on)):
        age = age + 1 if on[i] and known[i] else -1
        if age >= 0:
            out[i] = age
    return out


def closed_trends(sessions: list[date], closes: np.ndarray, fast: int = 9, slow: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """(day sign, week sign) known at each day's close: EMA ``fast`` against ``slow`` on closes up to that day, and on the closed weeks. A week counts once the NEXT
    session lies in a later calendar week, ``setup_evaluator.closed_day_week_trend``'s rule read for the next session, in one pass (its copy is held equal by a test).
    The last day has no next session and so does not close its week."""
    n = len(closes)
    day_fast, day_slow = _floats(ind.ema(list(closes), fast)), _floats(ind.ema(list(closes), slow))
    with np.errstate(invalid="ignore"):
        day_sign = np.nan_to_num(np.sign(day_fast - day_slow), nan=0.0)
    day_sign[~(np.isfinite(day_fast) & np.isfinite(day_slow))] = np.nan
    ends = [i for i in range(n - 1) if sessions[i + 1].isocalendar()[:2] != sessions[i].isocalendar()[:2]]
    week_sign = np.full(n, np.nan)
    if ends:
        values = closes[ends]
        week_fast, week_slow = _floats(ind.ema(list(values), fast)), _floats(ind.ema(list(values), slow))
        k = -1
        for i in range(n):
            while k + 1 < len(ends) and ends[k + 1] <= i:
                k += 1
            if k >= 0 and np.isfinite(week_fast[k]) and np.isfinite(week_slow[k]):
                week_sign[i] = np.sign(week_fast[k] - week_slow[k])
    return day_sign, week_sign


def closed_week_rsi(sessions: list[date], closes: np.ndarray) -> np.ndarray:
    """RSI 14 of the closed weeks known at each day's close; the same closing rule as ``closed_trends``."""
    n = len(closes)
    ends = [i for i in range(n - 1) if sessions[i + 1].isocalendar()[:2] != sessions[i].isocalendar()[:2]]
    out = np.full(n, np.nan)
    if ends:
        values = _floats(ind.rsi(list(closes[ends]), RSI_PERIOD))
        k = -1
        for i in range(n):
            while k + 1 < len(ends) and ends[k + 1] <= i:
                k += 1
            if k >= 0:
                out[i] = values[k]
    return out


def day_facts(sessions: list[date], opens, highs, lows, closes, volumes) -> dict[str, dict[int, np.ndarray]]:
    """Every fact of every closed day, per side: {fact: {+1: array, -1: array}}. Nothing at a position reads a later position, except that a week's closure asks whether the
    next session has begun, which the calendar knows at the close. Facts across names (NIFTY, the sector) are added when the table is put together."""
    o_, h, l, c, v = (np.asarray(x, dtype=float) for x in (opens, highs, lows, closes, volumes))
    n = len(c)
    prev = np.concatenate(([np.nan], c[:-1]))
    atr_today = _floats(ind.atr(list(h), list(l), list(c), ATR_PERIOD))
    atr = np.concatenate(([np.nan], atr_today[:-1]))        # the ATR before today, so a huge day does not shrink its own size
    ema9, ema20 = _floats(ind.ema(list(c), 9)), _floats(ind.ema(list(c), 20))
    st = _floats(ind.supertrend(list(h), list(l), list(c), 7, 3.0)[1])
    rsi_day = _floats(ind.rsi(list(c), RSI_PERIOD))
    rsi_week = closed_week_rsi(sessions, c)
    day_sign, week_sign = closed_trends(sessions, c)
    usual = np.full(n, np.nan)
    high_year, low_year = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(n):
        if i >= VOLUME_DAYS:
            mean = v[i - VOLUME_DAYS:i].mean()
            usual[i] = mean if mean > 0 else np.nan
        if i + 1 >= MIN_YEAR_DAYS:
            high_year[i], low_year[i] = h[max(0, i + 1 - YEAR_DAYS):i + 1].max(), l[max(0, i + 1 - YEAR_DAYS):i + 1].min()
    out: dict[str, dict[int, np.ndarray]] = {}

    def put(name: str, up: np.ndarray, down: np.ndarray) -> None:
        out[name] = {1: up.astype(np.float32), -1: down.astype(np.float32)}
    rng = h - l
    with np.errstate(invalid="ignore", divide="ignore"):
        pos = np.where(rng > 0, (c - l) / rng, np.nan)
        volume = np.where(v > 0, v / usual, np.nan)
        for s in (1, -1):
            move = s * (c - prev)
            flags, big = move > 0, move >= BIG_ATR * atr
            run = _runs(flags)
            base = np.array([c[i - run[i]] if run[i] and i - run[i] >= 0 else np.nan for i in range(n)])
            three = np.concatenate((np.full(3, np.nan), c[:-3])) if n > 3 else np.full(n, np.nan)
            st_on, ema_on = s * st > 0, s * (ema9 - ema20) > 0
            out.setdefault("run", {})[s] = run.astype(np.float32)
            out.setdefault("big_run", {})[s] = _runs(big).astype(np.float32)
            out.setdefault("run_atr", {})[s] = (s * (c - base) / atr).astype(np.float32)
            out.setdefault("move1_atr", {})[s] = (move / atr).astype(np.float32)
            out.setdefault("move3_atr", {})[s] = (s * (c - three) / atr).astype(np.float32)
            out.setdefault("close_pos", {})[s] = (pos if s > 0 else 1 - pos).astype(np.float32)
            out.setdefault("st_age", {})[s] = _age_on_side(st_on, np.isfinite(st)).astype(np.float32)
            out.setdefault("ema_age", {})[s] = _age_on_side(ema_on, np.isfinite(ema9) & np.isfinite(ema20)).astype(np.float32)
            out.setdefault("dist_ema20", {})[s] = (s * (c / ema20 - 1) * 100).astype(np.float32)
            out.setdefault("dist_extreme", {})[s] = ((high_year - c) / c * 100 if s > 0 else (c - low_year) / c * 100).astype(np.float32)
            out.setdefault("rsi_day", {})[s] = (rsi_day if s > 0 else 100 - rsi_day).astype(np.float32)
            out.setdefault("rsi_week", {})[s] = (rsi_week if s > 0 else 100 - rsi_week).astype(np.float32)
            out.setdefault("week_trend", {})[s] = (s * week_sign).astype(np.float32)
            out.setdefault("both_trend", {})[s] = np.where(day_sign == week_sign, s * day_sign, np.where(np.isfinite(day_sign) & np.isfinite(week_sign), 0.0, np.nan)).astype(np.float32)
            out.setdefault("gap", {})[s] = (s * (o_ / prev - 1) * 100).astype(np.float32)
            out.setdefault("ret1", {})[s] = (s * (c / prev - 1) * 100).astype(np.float32)
            out.setdefault("ret3", {})[s] = (s * (c / three - 1) * 100).astype(np.float32)
            out.setdefault("pull_day", {})[s] = np.where(touched(h, l, c, ema9, ema20, s, TOUCH_DAY), 1.0, 0.0).astype(np.float32)
    put("volume", volume, volume)
    return out


def touched(high, low, close, fast, slow, side: int, band: tuple[float, float]) -> np.ndarray:
    """Per candle, the owner's pullback on ``side``: the candle before stood on the side (fast over slow, its close over slow), this one reached the band around slow and closed back over it."""
    high, low, close, fast, slow = (np.asarray(x, dtype=float) for x in (high, low, close, fast, slow))
    above, under = band[0] / 100, band[1] / 100
    out = np.zeros(len(close), dtype=bool)
    if len(close) < 2:
        return out
    with np.errstate(invalid="ignore"):
        stood = (side * (fast[:-1] - slow[:-1]) > 0) & (side * (close[:-1] - slow[:-1]) > 0)
        if side > 0:
            reach = (low[1:] <= slow[1:] * (1 + above)) & (low[1:] >= slow[1:] * (1 - under))
        else:
            reach = (high[1:] >= slow[1:] * (1 - above)) & (high[1:] <= slow[1:] * (1 + under))
        back = side * (close[1:] - slow[1:]) > 0
    out[1:] = stood & reach & back
    return out


def touch_table(bars: list, tf: int, days: np.ndarray, side: int) -> tuple[np.ndarray, np.ndarray]:
    """(any touch this session, the close-time in minutes since the epoch of the first one; -1 none), per entry of ``days``, on candles of ``tf`` minutes."""
    rows = ec.resample(bars, tf)
    ts, day = ec.stamps(rows)
    h, l, c = [b.high for b in rows], [b.low for b in rows], [b.close for b in rows]
    hit = touched(h, l, c, _floats(ind.ema(c, 9)), _floats(ind.ema(c, 20)), side, TOUCH_INTRADAY)
    first = np.full(len(days), -1, dtype=np.int64)
    at = np.nonzero(hit)[0]
    where = np.searchsorted(days, day[at])
    for a, w in zip(at[::-1], where[::-1]):
        if w < len(days) and days[w] == day[a]:
            first[w] = ts[a] + tf
    return first >= 0, first


def locked_days(highs, lows, closes, prev=None) -> np.ndarray:
    """Per candle, it did not move all day, or it closed exactly on its high (low) at a fixed limit. ``prev``: the close before each candle (default: the
    candle before in ``closes``); T-3212 passes the full day before a 15:15 candle so far."""
    h, l, c = (np.asarray(x, dtype=float) for x in (highs, lows, closes))
    prev = np.concatenate(([np.nan], c[:-1])) if prev is None else np.asarray(prev, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        move = (c / prev - 1) * 100
        flat = (h - l) / c * 100 < FLAT_DAY_PCT
        on_limit = np.zeros(len(c), dtype=bool)
        for limit in LIMITS_PCT:
            on_limit |= (np.abs(np.abs(move) - limit) <= LIMIT_TOLERANCE_PCT) & (((move > 0) & (c >= h)) | ((move < 0) & (c <= l)))
    return flat | on_limit


def price_banded(highs, lows, closes) -> np.ndarray:
    """Per day, the stock is in a fixed-band regime: on this day, or within BAND_LOOKBACK sessions before it, it did not move all day, or it closed exactly on its high (low) at a fixed limit.
    Only earlier days and this one are read. A proxy: no point-in-time F&O list reaches these years."""
    locked = locked_days(highs, lows, closes)
    c = np.asarray(closes, dtype=float)
    out = np.zeros(len(c), dtype=bool)
    last = -BAND_LOOKBACK - 1
    for i in range(len(c)):
        if locked[i]:
            last = i
        out[i] = i - last <= BAND_LOOKBACK
    return out


def rule_mask(table: dict, conditions: tuple) -> np.ndarray:
    """Where every condition holds; ``table``: {fact: array}. A NaN is never a pass."""
    mask = None
    with np.errstate(invalid="ignore"):
        for _, fact, op, value in conditions:
            x = table[fact]
            one = x >= value if op == ">=" else x < value if op == "<" else x <= value if op == "<=" else x == value
            mask = one if mask is None else mask & one
    return mask


def rule_list(conditions: tuple = CONDITIONS, deepest: int = 3) -> list[tuple[int, ...]]:
    """Every rule of one to ``deepest`` conditions, never two on one fact."""
    out: list[tuple[int, ...]] = []
    for size in range(1, deepest + 1):
        for combo in combinations(range(len(conditions)), size):
            if len({conditions[k][1] for k in combo}) == size:
                out.append(combo)
    return out


def rule_words(combo: tuple[int, ...], conditions: tuple = CONDITIONS) -> str:
    return " + ".join(conditions[k][0] for k in combo)


def rule_from_words(words: str, conditions: tuple = CONDITIONS) -> tuple[int, ...]:
    names = [c[0] for c in conditions]
    return tuple(names.index(w.strip()) for w in words.split(" + "))


def contract_of(plan: int, is_index: bool, days: list[date], i: int, t: int, expiries: list[date], left) -> date | None:
    """The contract of a plan bought on ``days[i]`` and sold at the close of ``days[t]``. Monthly: a stock's roll rule (``stock_ema45_hold_study.roll_plan``), an index the
    month's last expiry after the exit. Weekly-type: an index's real near expiry; a stock has none, so a modelled option SYNTHETIC_WEEK_DAYS days out."""
    if plan == 0:
        if not is_index:
            return days[i] + timedelta(days=SYNTHETIC_WEEK_DAYS)
        return o.expiry_choice(expiries, days[i], days[t], "near")
    if is_index:
        return o.expiry_choice(expiries, days[i], days[t], "monthly")
    found = hold.roll_plan(days, i, t - i, expiries, left)
    return found[0] if found else None


def one_at_a_time(days: np.ndarray, hold_sessions: int, entry: str) -> np.ndarray:
    """Positions of the picks taken one at a time, per stock: the next entry only after the last exit's session. ``days``: this stock's day positions, ascending."""
    keep, free = [], -1
    for k, d in enumerate(days):
        enters = int(d) + (1 if entry == "open" else 0)
        if enters > free:
            keep.append(k)
            free = int(d) + hold_sessions
    return np.array(keep, dtype=np.int64)


def clustered_t(values: np.ndarray, day: np.ndarray) -> float | None:
    """t of the mean of per-day means: stocks of one day are not independent of each other."""
    good = np.isfinite(values)
    if good.sum() < 2:
        return None
    _, inverse = np.unique(day[good], return_inverse=True)
    per_day = np.bincount(inverse, weights=values[good]) / np.bincount(inverse)
    if len(per_day) < 2 or per_day.std(ddof=1) == 0:
        return None
    return round(float(per_day.mean() / (per_day.std(ddof=1) / np.sqrt(len(per_day)))), 2)


def nested_walk(sums: np.ndarray, counts: np.ndarray, years: np.ndarray, splits=SPLITS, min_train=MIN_TRAIN, min_test=MIN_TEST) -> tuple[float, int, list[int]]:
    """The honest walk-forward: in each split the rule with the best mean of the earlier years alone, scored on the next years; (pooled mean, trades, the rule of each split)."""
    total, trades, chosen = 0.0, 0, []
    for train, test in splits:
        tr, te = np.isin(years, train), np.isin(years, test)
        tn, ts, xn, xs = counts[:, tr].sum(1), sums[:, tr].sum(1), counts[:, te].sum(1), sums[:, te].sum(1)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = np.where((tn >= min_train) & (xn >= min_test), ts / np.maximum(tn, 1), -np.inf)
        best = int(mean.argmax())
        if not np.isfinite(mean[best]):
            chosen.append(-1)
            continue
        chosen.append(best)
        total += float(xs[best])
        trades += int(xn[best])
    return (total / trades if trades else float("nan")), trades, chosen


# ------------------------------------------------------------------------------------------------- build

def price_one(net_row, pricing: o.Pricing, spot: float, out_spot: float, at_in, at_out, expiry: date, step: float, iv_in, iv_out, lot: int) -> None:
    """Both sides of one plan into ``net_row(side, net, rupees, money, stress)``."""
    expiry_at = pricing.expiry_at(expiry)   # T-3597: the index or the stock option instant
    at_end = min(at_out, expiry_at)
    t_in, t_out = o.years_between(expiry_at, at_in), o.years_between(expiry_at, at_end)
    strike = atm_strike(spot, step)
    sigma_in, sigma_out = o.sigma_at(iv_in, spot), o.sigma_at(iv_out, out_spot)
    for sd, (_, cp) in enumerate(SIDES):
        p_in = bs_price(spot, strike, t_in, sigma_in, pricing.rate, cp)
        if p_in < o.MIN_ENTRY_PREMIUM:
            continue
        p_out = bs_price(out_spot, strike, t_out, sigma_out, pricing.rate, cp)
        got = pricing.net(p_in, p_out, at_in.date(), at_in, at_end, strike, spot, out_spot, cp, lot)
        if got is not None:
            net_row(sd, *got)


def build_symbol(symbol: str, root: str, group: int, ctx, cache, windows: dict, calendar: list[date], target: Path) -> str:
    bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
    if len(bars) < 2000:
        return "too few bars"
    base, facts5 = ec.build_base(bars), ec.build_days(bars)
    day_no = facts5.days
    days = [ec.from_day(int(d)) for d in day_no]
    first = np.searchsorted(base.day, day_no, "left")
    last = np.append(first[1:], len(base.day)) - 1
    day_open, day_close = base.o[first], base.c[last]
    holdout = date.fromisoformat(windows["holdout_from"])
    daily = [b for b in cache.daily(symbol) if b.session < holdout]
    sessions = [b.session for b in daily]
    at = {d: i for i, d in enumerate(sessions)}
    read = day_facts(sessions, [b.open for b in daily], [b.high for b in daily], [b.low for b in daily], [b.close for b in daily], [b.volume or 0 for b in daily])
    place = np.array([at.get(d, -1) for d in days])
    held = place >= 0
    arrays: dict[str, np.ndarray] = {}
    for name, sides in read.items():
        for s, values in sides.items():
            row = np.full(len(days), np.nan, dtype=np.float32)
            row[held] = values[place[held]]
            arrays[f"f:{name}:{s}"] = row
    day_atr = _floats(ind.atr([b.high for b in daily], [b.low for b in daily], [b.close for b in daily], ATR_PERIOD))
    before = np.concatenate(([np.nan], day_atr[:-1]))
    grid = o.entry_table(base, day_no, facts5.open_minute)
    hour_ago = grid[:, o.SLOTS.index(HOUR_AGO)]
    atr_row = np.full(len(days), np.nan)
    atr_row[held] = before[place[held]]
    with np.errstate(invalid="ignore", divide="ignore"):
        for s in (1, -1):
            arrays[f"f:last_hour:{s}"] = (s * (day_close - hour_ago) / atr_row).astype(np.float32)
    daily_close = np.full(len(days), np.nan)
    daily_close[held] = np.array([b.close for b in daily])[place[held]]
    with np.errstate(invalid="ignore", divide="ignore"):
        mismatch = ~(np.abs(day_close / daily_close - 1) <= MAX_DAY_MISMATCH)
    for tf in TOUCH_TFS:
        for s in (1, -1):
            any_touch, first_at = touch_table(bars, tf, day_no, s)
            arrays[f"f:pull_{tf}:{s}"] = np.where(any_touch, 1.0, 0.0).astype(np.float32)
            starts = np.searchsorted(base.ts, first_at)
            good = any_touch & (starts < len(base.ts))
            good[good] = base.day[starts[good]] == day_no[good]     # a touch on the session's last candle has no entry that session
            entry_at = np.full(len(days), np.nan)
            entry_at[good] = base.o[starts[good]]
            for h in TOUCH_HOLDS:
                out_at = np.full(len(days), np.nan)
                if h < len(days):
                    out_at[:len(days) - h] = day_close[h:]
                with np.errstate(invalid="ignore", divide="ignore"):
                    arrays[f"touch:{tf}:{s}:{h}"] = (s * (out_at / entry_at - 1) * 100).astype(np.float32)
                    if tf == TOUCH_TFS[0]:
                        arrays[f"clock:{s}:{h}"] = (s * (np.nanmean(out_at[:, None] / grid - 1, axis=1) * 100)).astype(np.float32)
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root, group, days, daily, sessions, day_open)
    left = lambda day, expiry: hold.sessions_left(calendar, day, expiry)
    shape = (2, len(ENTRIES), len(PLANS), len(days))
    net, rupees, money, stress = (np.full(shape, np.nan, dtype=np.float32) for _ in range(4))
    moves = np.full((len(ENTRIES), len(HOLDS), len(days)), np.nan, dtype=np.float32)
    for di, day in enumerate(days):
        if place[di] < 0 or mismatch[di]:
            continue
        for en, entry in enumerate(ENTRIES):
            i = di + 1 if entry == "open" else di
            if di + 1 >= len(days) or place[di + 1] != place[di] + 1 or mismatch[di + 1]:     # a hole in either series: no next session to read
                continue
            spot = float(day_open[i] if entry == "open" else day_close[i])
            at_in = o.at_clock(days[i], 0) if entry == "open" else o.at_clock(days[i], o.session_minutes(days[i]))
            iv_in = ivs[di + 1]
            for hi, h in enumerate(HOLDS):
                t = di + h
                if t >= len(days) or place[t] != place[di] + h or mismatch[t] or not np.isfinite(day_close[t]) or not np.isfinite(spot):
                    continue
                moves[en, hi, di] = (day_close[t] / spot - 1) * 100
            if iv_in is None or steps[i] is None:
                continue
            for pi, h in enumerate(PLAN_HOLD):
                t = di + h
                if t >= len(days) or place[t] != place[di] + h or mismatch[t] or ivs[t] is None:
                    continue
                expiry = contract_of(pi, group == 0, days, i, t, expiries[i], left)
                if expiry is None or (pi == 0 and group == 0 and not expiries[i]):
                    continue

                def keep(sd, a, b, c_, d, en=en, pi=pi, di=di):
                    net[sd, en, pi, di], rupees[sd, en, pi, di], money[sd, en, pi, di], stress[sd, en, pi, di] = a, b, c_, d
                price_one(keep, pricing, spot, float(day_close[t]), at_in, o.at_clock(days[t], o.session_minutes(days[t])), expiry, steps[i], iv_in, ivs[t], lot_of(days[i], expiry))   # T-3607: the lot known at entry
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, days=day_no, net=net, rupees=rupees, money=money, stress=stress, moves=moves, mismatch=mismatch, **arrays)
    temp.replace(target)
    return "built"


def run_build(data: Path, work: Path, shard: str | None, symbols: list[str] | None) -> None:
    study.lower_priority()
    ctx, cache, windows, root = o.load_context(data)
    from backtest.core import file_name
    with np.load(work / "calendar.npz") as held:
        calendar = [ec.from_day(int(d)) for d in held["days"]]
    target = work / "t"
    target.mkdir(parents=True, exist_ok=True)
    wanted = [n for n in study.universe(cache, root) if not symbols or file_name(n[0]) in symbols]
    for symbol, root_name, group in study.shard_of(wanted, shard):
        path = target / f"{file_name(symbol)}.npz"
        if path.exists():
            continue
        wait_for_memory()
        print(symbol, build_symbol(symbol, root_name, group, ctx, cache, windows, calendar, path), flush=True)


# ------------------------------------------------------------------------------------------------- the table of one pool: days x names

def run_assemble(data: Path, work: Path) -> None:
    """One table per pool (``stock``, ``index``): every fact, outcome and name by day, with the facts across names added: NIFTY's day and trend, the move against NIFTY, the sector's median."""
    ctx, cache, windows, root = o.load_context(data)
    from backtest.core import file_name
    with np.load(work / "calendar.npz") as held:
        cal_no = held["days"]
    G = len(cal_no)
    names = study.universe(cache, root)
    catalogue = json.loads((Path(root) / "catalogue" / "nifty_total_market.json").read_text(encoding="utf-8"))["rows"]
    industry = {str(r["symbol"]).strip(): str(r.get("industry") or "").strip() for r in catalogue}
    holdout = date.fromisoformat(windows["holdout_from"])
    nifty_daily = [b for b in cache.daily(o.INDEX_SPOT_NAMES["NIFTY"]) if b.session < holdout]
    n_days = np.array([ec.to_day(b.session) for b in nifty_daily])
    n_close = np.array([b.close for b in nifty_daily], dtype=float)
    n_day, n_week = closed_trends([b.session for b in nifty_daily], n_close)
    n_agree = np.where(n_day == n_week, n_day, 0.0)
    n_ret1 = np.concatenate(([np.nan], (n_close[1:] / n_close[:-1] - 1) * 100))
    n_ret3 = np.concatenate((np.full(3, np.nan), (n_close[3:] / n_close[:-3] - 1) * 100))
    place = np.searchsorted(n_days, cal_no)
    on_cal = (place < len(n_days)) & (n_days[np.minimum(place, len(n_days) - 1)] == cal_no)
    cal_ret1, cal_ret3, cal_trend = (np.where(on_cal, x[np.minimum(place, len(n_days) - 1)], np.nan) for x in (n_ret1, n_ret3, n_agree))
    for pool, group in (("stock", 1), ("index", 0)):
        members = [(file_name(sym), r) for sym, r, g in names if g == group and (work / "t" / f"{file_name(sym)}.npz").exists()]
        S = len(members)
        facts = {(f, s): np.full((G, S), np.nan, dtype=np.float32) for f in OWN_FACTS for s in (1, -1)}
        touches = {key: np.full((G, S), np.nan, dtype=np.float32) for key in [f"touch:{tf}:{s}:{h}" for tf in TOUCH_TFS for s in (1, -1) for h in TOUCH_HOLDS] + [f"clock:{s}:{h}" for s in (1, -1) for h in TOUCH_HOLDS]}
        net, rupees, money, stress = (np.full((2, len(ENTRIES), len(PLANS), G, S), np.nan, dtype=np.float32) for _ in range(4))
        moves = np.full((len(ENTRIES), len(HOLDS), G, S), np.nan, dtype=np.float32)
        mismatched = banded_rows = 0
        ask = {file_name(sym): sym for sym, _, g in names if g == group}
        for k, (name, _) in enumerate(members):
            with np.load(work / "t" / f"{name}.npz") as held:
                where = np.searchsorted(cal_no, held["days"])
                inside = (where < G) & (cal_no[np.minimum(where, G - 1)] == held["days"])
                at = where[inside]
                mismatched += int(held["mismatch"].sum())
                for (f, s), table in facts.items():
                    table[at, k] = held[f"f:{f}:{s}"][inside]
                for table, key in ((net, "net"), (rupees, "rupees"), (money, "money"), (stress, "stress")):
                    table[:, :, :, at, k] = held[key][:, :, :, inside]
                moves[:, :, at, k] = held["moves"][:, :, inside]
                for key, table in touches.items():
                    table[at, k] = held[key][inside]
            if group == 0:      # an index has no circuit limit of this kind; its close often sits on its high
                continue
            daily = [b for b in cache.daily(ask[name]) if b.session < holdout]
            lock = price_banded([b.high for b in daily], [b.low for b in daily], [b.close for b in daily])
            d_no = np.array([ec.to_day(b.session) for b in daily])
            found = np.searchsorted(cal_no, d_no)
            good = (found < G) & (cal_no[np.minimum(found, G - 1)] == d_no)
            on_cal = np.zeros(G, dtype=bool)
            on_cal[found[good]] = lock[good]
            drop = on_cal.copy()
            drop[:-1] |= on_cal[1:]         # nothing can be bought when the entry session itself is inside a band
            banded_rows += int(drop.sum())
            for table in facts.values():
                table[drop, k] = np.nan
            for table in touches.values():
                table[drop, k] = np.nan
            moves[:, :, drop, k] = np.nan
            for table in (net, rupees, money, stress):
                table[:, :, :, drop, k] = np.nan
        for s in (1, -1):
            facts[("nifty_day", s)] = np.tile((s * cal_ret1)[:, None], (1, S)).astype(np.float32)
            facts[("nifty_trend", s)] = np.tile((s * cal_trend)[:, None], (1, S)).astype(np.float32)
            facts[("rel1", s)] = facts[("ret1", s)] - facts[("nifty_day", s)]
            facts[("rel3", s)] = facts[("ret3", s)] - np.tile((s * cal_ret3)[:, None], (1, S)).astype(np.float32)
            sector = np.full((G, S), np.nan, dtype=np.float32)
            if group == 1:
                labels = np.array([industry.get(r, "") for _, r in members])
                for label in set(labels) - {""}:
                    peers = np.nonzero(labels == label)[0]
                    if len(peers) <= MIN_PEERS:
                        continue
                    part = facts[("ret1", s)][:, peers]
                    for pos, k in enumerate(peers):     # the sector's median without the name itself
                        rest = np.delete(part, pos, axis=1)
                        enough = np.isfinite(rest).sum(axis=1) >= MIN_PEERS
                        if enough.any():
                            with np.errstate(all="ignore"):
                                sector[enough, k] = np.nanmedian(rest[enough], axis=1)
            facts[("sector_day", s)] = sector
        path = work / f"table_{pool}"
        path.mkdir(exist_ok=True)
        for (f, s), table in facts.items():
            np.save(path / f"f_{f}_{s}.npy", table)
        for key, table in (("net", net), ("rupees", rupees), ("money", money), ("stress", stress), ("moves", moves)):
            np.save(path / f"{key}.npy", table)
        for key, table in touches.items():
            np.save(path / f"{key.replace(':', '_')}.npy", table)
        (path / "meta.json").write_text(json.dumps({"names": [m[0] for m in members], "mismatched_rows": mismatched, "banded_rows": banded_rows, "pool": pool}), encoding="utf-8")
        print(pool, S, G, mismatched, banded_rows, flush=True)


def table_of(work: Path, pool: str, side: int, mmap: bool = True) -> dict[str, np.ndarray]:
    path = work / f"table_{pool}"
    return {c[1]: np.load(path / f"f_{c[1]}_{side}.npy", mmap_mode="r" if mmap else None) for c in CONDITIONS}


# ------------------------------------------------------------------------------------------------- search: rules x years per outcome

def outcome_names() -> list[str]:
    return [f"{e}|{c}" for e in ENTRIES for c in PLAN_CODE] + [f"{e}|move{h}" for e in ENTRIES for h in HOLDS]


def outcome_of(work: Path, pool: str, side_index: int, name: str) -> np.ndarray:
    """Days x names of one outcome, on the trade's side."""
    entry, code = name.split("|")
    en = ENTRIES.index(entry)
    if code.startswith("move"):
        table = np.load(work / f"table_{pool}" / "moves.npy", mmap_mode="r")
        return np.asarray(table[en, HOLDS.index(int(code[4:]))]) * SIDES[side_index][0]
    table = np.load(work / f"table_{pool}" / "net.npy", mmap_mode="r")
    return np.asarray(table[side_index, en, PLAN_CODE.index(code)])


def build_rule_index(work: Path, pool: str, side_index: int, deepest: int) -> Path:
    """The picks of every rule as a flat index (day * names + name), kept on disk so the search's processes share it. A rule with too few picks to walk is left out, counted."""
    side = SIDES[side_index][0]
    folder = work / f"index_{pool}_{SIDES[side_index][1]}"
    if (folder / "rules.json").exists():
        return folder
    folder.mkdir(exist_ok=True)
    table = table_of(work, pool, side)
    flat = {k: rule_mask({c[1]: np.asarray(table[c[1]])}, (c,)).ravel() for k, c in enumerate(CONDITIONS)}
    rules, ptr, chunks, total, dropped = [], [0], [], 0, 0
    floor = MIN_TRAIN + MIN_TEST
    with open(folder / "indices.bin", "wb") as handle:
        for combo in rule_list(deepest=deepest):
            mask = flat[combo[0]]
            for k in combo[1:]:
                mask = mask & flat[k]
            at = np.flatnonzero(mask).astype(np.int32)
            if len(at) < floor or (len(combo) == 3 and len(at) > MAX_TRIPLE_PICKS):
                dropped += 1
                continue
            at.tofile(handle)
            total += len(at)
            ptr.append(total)
            rules.append(combo)
    np.save(folder / "ptr.npy", np.array(ptr, dtype=np.int64))
    (folder / "rules.json").write_text(json.dumps({"rules": rules, "dropped_too_few": dropped, "nnz": total}), encoding="utf-8")
    print(pool, SIDES[side_index][1], "rules", len(rules), "dropped", dropped, "picks", total, flush=True)
    return folder


BLOCK = 8_000_000


def blocks_of(ptr: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], 0
    while start < len(ptr) - 1:
        end = int(np.searchsorted(ptr, ptr[start] + BLOCK, "right")) - 1
        end = max(end, start + 1)
        out.append((start, end))
        start = end
    return out


def sums_by_year(indices: np.ndarray, ptr: np.ndarray, blocks: list, y_flat: np.ndarray, year_of_row: np.ndarray, n_years: int) -> tuple[np.ndarray, np.ndarray]:
    """(sums, counts), rules x years, of the outcome at each rule's picks; a NaN outcome is no trade."""
    rules = len(ptr) - 1
    sums, counts = np.zeros((rules, n_years)), np.zeros((rules, n_years))
    for start, end in blocks:
        a, b = int(ptr[start]), int(ptr[end])
        at = np.asarray(indices[a:b])
        lengths = np.diff(ptr[start:end + 1])
        keys = np.repeat(np.arange(end - start, dtype=np.int64), lengths) * n_years + year_of_row[at]
        values = y_flat[at]
        good = np.isfinite(values)
        size = (end - start) * n_years
        sums[start:end] = np.bincount(keys[good], weights=values[good], minlength=size).reshape(-1, n_years)
        counts[start:end] = np.bincount(keys[good], minlength=size).reshape(-1, n_years)
    return sums, counts


def more_luck(work: Path, pool: str, side_index: int, outcome: str, shuffles: int, shifts: int, cal_no: np.ndarray) -> None:
    """The same luck test on more, other maps, so a 95 % line read from few draws is not the reason a rule passes or fails. Same rules, same outcomes: no new tries."""
    folder = work / f"index_{pool}_{SIDES[side_index][1]}"
    target = work / "s_more" / f"{pool}_{SIDES[side_index][1]}_{outcome.replace('|', '_')}.npz"
    if target.exists():
        return
    ptr = np.load(folder / "ptr.npy")
    indices = np.memmap(folder / "indices.bin", dtype=np.int32, mode="r")
    blocks = blocks_of(ptr)
    y = outcome_of(work, pool, side_index, outcome).astype(np.float64)
    G, S = y.shape
    years_of_day = np.array([ec.from_day(int(d)).year for d in cal_no])
    years = np.unique(years_of_day)
    year_row = np.repeat(np.searchsorted(years, years_of_day), S).astype(np.int64)
    maps, moved = o.day_perms(G, shuffles, 3210), o.day_shifts(G, shifts, 3211)
    luck = np.full((shuffles + shifts, 2), np.nan)
    for k, m in enumerate(np.vstack((maps, moved))):
        s_sum, s_count = sums_by_year(indices, ptr, blocks, y[m].ravel(), year_row, len(years))
        s_score = o.walk_scores(s_sum, s_count, years, SPLITS, MIN_TRAIN, MIN_TEST, MIN_SPLITS)[0]
        luck[k, 0] = np.nanmax(s_score) if np.isfinite(s_score).any() else np.nan
        luck[k, 1] = nested_walk(s_sum, s_count, years)[0]
    target.parent.mkdir(exist_ok=True)
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, luck=luck, n_maps=shuffles)
    temp.replace(target)
    print(pool, SIDES[side_index][1], outcome, flush=True)


def run_more_luck(work: Path, shard: str | None, shuffles: int, shifts: int) -> None:
    study.lower_priority()
    with np.load(work / "calendar.npz") as held:
        cal_no = held["days"]
    jobs = [("stock", side_index, outcome) for side_index in range(2) for outcome in outcome_names() if "move" not in outcome]
    for pool, side_index, outcome in study.shard_of(jobs, shard):
        wait_for_memory()
        more_luck(work, pool, side_index, outcome, shuffles, shifts, cal_no)


def search_outcome(work: Path, pool: str, side_index: int, outcome: str, shuffles: int, shifts: int, cal_no: np.ndarray) -> None:
    folder = work / f"index_{pool}_{SIDES[side_index][1]}"
    target = work / "s" / f"{pool}_{SIDES[side_index][1]}_{outcome.replace('|', '_')}.npz"
    if target.exists():
        return
    meta = json.loads((folder / "rules.json").read_text(encoding="utf-8"))
    ptr = np.load(folder / "ptr.npy")
    indices = np.memmap(folder / "indices.bin", dtype=np.int32, mode="r")
    blocks = blocks_of(ptr)
    y = outcome_of(work, pool, side_index, outcome).astype(np.float64)
    G, S = y.shape
    years_of_day = np.array([ec.from_day(int(d)).year for d in cal_no])
    years = np.unique(years_of_day)
    year_row = np.repeat(np.searchsorted(years, years_of_day), S).astype(np.int8).astype(np.int64)
    sums, counts = sums_by_year(indices, ptr, blocks, y.ravel(), year_row, len(years))
    score, oos_n, chosen = o.walk_scores(sums, counts, years, SPLITS, MIN_TRAIN, MIN_TEST, MIN_SPLITS)
    nested, nested_n, nested_rules = nested_walk(sums, counts, years)
    maps = o.day_perms(G, shuffles, 3200) if shuffles else np.zeros((0, G), dtype=np.int32)      # one map per shuffle, across outcomes, sides and pools of one length
    moved = o.day_shifts(G, shifts, 3201) if shifts else np.zeros((0, G), dtype=np.int32)
    luck = np.full((len(maps) + len(moved), 2), np.nan)
    for k, m in enumerate(np.vstack((maps, moved))):
        shuffled = y[m].ravel()
        s_sum, s_count = sums_by_year(indices, ptr, blocks, shuffled, year_row, len(years))
        s_score = o.walk_scores(s_sum, s_count, years, SPLITS, MIN_TRAIN, MIN_TEST, MIN_SPLITS)[0]
        luck[k, 0] = np.nanmax(s_score) if np.isfinite(s_score).any() else np.nan
        luck[k, 1] = nested_walk(s_sum, s_count, years)[0]
    target.parent.mkdir(exist_ok=True)
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, score=score.astype(np.float32), oos_n=oos_n.astype(np.int32), chosen=chosen.astype(np.int8), sums=sums.astype(np.float32), counts=counts.astype(np.int32), years=years, luck=luck, n_maps=len(maps),
                        nested=np.array([nested, nested_n]), nested_rules=np.array(nested_rules))
    temp.replace(target)
    print(pool, SIDES[side_index][1], outcome, "rules", len(ptr) - 1, "best", np.nanmax(score) if np.isfinite(score).any() else None, "nested", round(nested, 3), flush=True)
    del meta


def run_search(work: Path, shard: str | None, shuffles: int, shifts: int, deepest_stock: int = 3, deepest_index: int = 2) -> None:
    study.lower_priority()
    with np.load(work / "calendar.npz") as held:
        cal_no = held["days"]
    jobs = [(pool, side_index, outcome) for pool in ("stock", "index") for side_index in range(2) for outcome in outcome_names()]
    for pool, deepest in (("stock", deepest_stock), ("index", deepest_index)):
        for side_index in range(2):
            if not (work / f"index_{pool}_{SIDES[side_index][1]}" / "rules.json").exists():
                if shard and not shard.startswith("0/"):
                    raise SystemExit("run --search --shard 0/n alone first: it builds the rule index the others share")
                build_rule_index(work, pool, side_index, deepest)
    for pool, side_index, outcome in study.shard_of(jobs, shard):
        wait_for_memory()
        search_outcome(work, pool, side_index, outcome, shuffles, shifts, cal_no)


# ------------------------------------------------------------------------------------------------- reading: one group of picks with its controls

def _m(x) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(x.mean()), 3) if len(x) else None


def _med(x) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(np.median(x)), 3) if len(x) else None


def group_line(mask: np.ndarray, y: np.ndarray) -> dict:
    """Picks ``mask`` (days x names) on outcome ``y``: mean, median, win %, then the excess over every stock on the same days, with a day-clustered t."""
    good = mask & np.isfinite(y)
    if not good.any():
        return {"n": 0}
    day_mean = np.nanmean(np.where(np.isfinite(y), y, np.nan), axis=1)
    values = y[good]
    day = np.nonzero(good)[0]
    return {"n": int(good.sum()), "days": int(len(np.unique(day))), "mean": _m(values), "median": _med(values), "win_pct": round(float((values > 0).mean()) * 100, 1),
            "same_days_all_stocks": _m(day_mean[day]), "excess": _m(values - day_mean[day]), "excess_t": clustered_t(values - day_mean[day], day)}


def short(r: dict) -> str:
    if not r.get("n"):
        return "no picks"
    return (f"{r['n']} picks: mean {r['mean']}, median {r['median']}, win {r['win_pct']} %; all names same days {r['same_days_all_stocks']}, excess {r['excess']} (t {r['excess_t']})")


def read_rule(work: Path, pool: str, side_index: int, combo: tuple, outcome: str, bench: float | None, maps: np.ndarray, moved: np.ndarray, years_of_day: np.ndarray, seed: int = 3202) -> dict:
    """One rule on one outcome, with every control, the walk-forward windows, one position at a time, and rupees where it is a premium."""
    table = table_of(work, pool, SIDES[side_index][0])
    mask = rule_mask(table, tuple(CONDITIONS[k] for k in combo))
    y = outcome_of(work, pool, side_index, outcome)
    entry, code = outcome.split("|")
    out = {"rule": rule_words(combo), "pool": pool, "side": SIDES[side_index][1], "outcome": outcome, **group_line(mask, y)}
    if not out["n"]:
        return out
    good = mask & np.isfinite(y)
    days = np.nonzero(good)[0]
    day_mean = np.nanmean(y, axis=1)
    windows = {}
    for train, test in SPLITS:
        te = np.isin(years_of_day[days], test)
        if te.any():
            real = y[good][te]
            windows["-".join(map(str, test))] = {"n": int(te.sum()), "mean": _m(real), "control": _m(day_mean[days[te]]), "beats_control": bool(real.mean() > np.nanmean(day_mean[days[te]]))}
    out["windows"] = windows
    oos = np.isin(years_of_day[days], [t for _, test in SPLITS for t in test])
    out["walk_forward_all"] = {"n": int(oos.sum()), "mean": _m(y[good][oos]), "control": _m(day_mean[days[oos]]), "excess_t": clustered_t(y[good][oos] - day_mean[days[oos]], days[oos])}
    rng = np.random.default_rng(seed)
    by_day = {int(d): int(k) for d, k in zip(*np.unique(days, return_counts=True))}
    draws = []
    for _ in range(100):
        total = n = 0.0
        for d, k in by_day.items():
            pool_y = y[d][np.isfinite(y[d])]
            take = rng.choice(pool_y, size=min(k, len(pool_y)), replace=False)
            total += take.sum()
            n += len(take)
        draws.append(total / n)
    out["random_same_number"] = {"mean": _m(draws), "p95": round(float(np.quantile(draws, 0.95)), 3)}
    for name, table_map in (("luck_moved_days", maps), ("luck_shifted", moved)):
        if len(table_map):
            names = np.nonzero(good)[1]
            values = y[table_map[:, days], names]
            per = np.nanmean(values, axis=1)
            out[name] = {"typical": round(float(np.nanmedian(per)), 3), "p95": round(float(np.nanquantile(per, 0.95)), 3), "beats": bool(out["mean"] > np.nanquantile(per, 0.95))}
    h = PLAN_HOLD[PLAN_CODE.index(code)] if not code.startswith("move") else int(code[4:])
    kept: list[float] = []
    names_all = np.nonzero(good)[1]
    for name in np.unique(names_all):
        d = days[names_all == name]
        kept.extend(y[d[one_at_a_time(d, h, entry)], name])
    out["one_at_a_time"] = {"n": len(kept), "mean": _m(kept), "median": _med(kept)}
    if not code.startswith("move"):
        path = work / f"table_{pool}"
        at = (side_index, ENTRIES.index(entry), PLAN_CODE.index(code))
        rupees = np.asarray(np.load(path / "rupees.npy", mmap_mode="r")[at])[good]
        stress = np.asarray(np.load(path / "stress.npy", mmap_mode="r")[at])[good]
        money = np.asarray(np.load(path / "money.npy", mmap_mode="r")[at])[good]
        out.update({"rupees_mean": round(float(rupees.mean())), "rupees_median": round(float(np.median(rupees))), "money_mean": round(float(money.mean())), "stress_mean": _m(stress)})
        if bench is not None:
            out["rupees_less_benchmark"] = round(float(rupees.mean()) - bench)
    years = {}
    for year in np.unique(years_of_day[days]):
        at = years_of_day[days] == year
        years[int(year)] = {"n": int(at.sum()), "mean": _m(y[good][at]), "control": _m(day_mean[days[at]])}
    out["years"] = years
    calm = years_of_day[days] != 2020
    out["without_2020"] = {"n": int(calm.sum()), "mean": _m(y[good][calm]), "median": _med(y[good][calm]), "control": _m(day_mean[days[calm]]), "excess_t": clustered_t(y[good][calm] - day_mean[days[calm]], days[calm])}
    if not code.startswith("move"):
        out["without_2020"]["rupees_mean"] = round(float(rupees[calm].mean())) if calm.any() else None
        out["rupees_as_pct_of_money"] = round(float(rupees.sum() / money.sum() * 100), 2)
    return out


def passes(r: dict, line_days: float, line_shift: float) -> dict:
    """PREREG's bar for one rule (entry open, modelled premium). The walk-forward score is what was compared with the luck lines."""
    w = r.get("windows") or {}
    wf = r.get("walk_forward_all") or {}
    checks = {"above_luck_moved": r.get("oos") is not None and r["oos"] > line_days, "above_luck_shifted": r.get("oos") is not None and r["oos"] > line_shift,
              "beats_control_3_windows": sum(v["beats_control"] for v in w.values()) >= 3, "pooled_t_2": (wf.get("excess_t") or 0) >= 2.0 and (wf.get("mean") or -9e9) > (wf.get("control") or 9e9),
              "rupees_after_benchmark": (r.get("rupees_less_benchmark") or -1) > 0, "stressed": (r.get("stress_mean") or -1) > 0, "one_at_a_time": ((r.get("one_at_a_time") or {}).get("mean") or -1) > 0}
    return {**checks, "passes": all(checks.values())}


# ------------------------------------------------------------------------------------------------- report

def read_search(work: Path, pool: str, side_index: int, outcome: str) -> dict | None:
    path = work / "s" / f"{pool}_{SIDES[side_index][1]}_{outcome.replace('|', '_')}.npz"
    if not path.exists():
        return None
    with np.load(path) as held:
        out = {k: held[k] for k in held.files}
    extra = work / "s_more" / path.name
    if extra.exists():
        with np.load(extra) as held:
            k, j = int(out["n_maps"]), int(held["n_maps"])
            out["luck"] = np.vstack((out["luck"][:k], held["luck"][:j], out["luck"][k:], held["luck"][j:]))
            out["n_maps"] = k + j
    return out


def luck_lines(found: list[dict]) -> dict:
    """The best of ALL the tries given, per shuffle, then its 95 % line, on moved days and on shifted days."""
    if not found:
        return {}
    k = int(found[0]["n_maps"])
    best = np.nanmax(np.vstack([f["luck"][:, 0] for f in found]), axis=0)
    nest = np.nanmax(np.vstack([f["luck"][:, 1] for f in found]), axis=0)
    out = {"moved_typical": round(float(np.nanmedian(best[:k])), 3), "moved_p95": round(float(np.nanquantile(best[:k], 0.95)), 3), "nested_moved_p95": round(float(np.nanquantile(nest[:k], 0.95)), 3)}
    if len(best) > k:
        out.update({"shifted_typical": round(float(np.nanmedian(best[k:])), 3), "shifted_p95": round(float(np.nanquantile(best[k:], 0.95)), 3), "nested_shifted_p95": round(float(np.nanquantile(nest[k:], 0.95)), 3)})
    return out


def bucket_tables(work: Path, pool: str) -> dict:
    """Does a run continue or stop: by the number of big candles in a row and of closes in a row, next 1, 2, 3 sessions; stretched against not; the base rate; each pullback alone."""
    out: dict = {}
    for side_index, (side, cp) in enumerate(SIDES):
        table = table_of(work, pool, side)
        block: dict = {}
        ys = {name: outcome_of(work, pool, side_index, name) for name in outcome_names()}
        everyone = np.isfinite(ys["close|move1"])
        block["base"] = {name: group_line(everyone, y) for name, y in ys.items()}
        for fact, label in (("big_run", "big candles in a row"), ("run", "closes in a row")):
            for k in BIG_RUN_BUCKETS:
                with np.errstate(invalid="ignore"):
                    mask = (np.asarray(table[fact]) >= k) if k == BIG_RUN_BUCKETS[-1] else (np.asarray(table[fact]) == k)
                block[f"{label} = {k}{'+' if k == BIG_RUN_BUCKETS[-1] else ''}"] = {name: group_line(mask, y) for name, y in ys.items()}
        with np.errstate(invalid="ignore"):
            far, hot = np.asarray(table["dist_ema20"]) >= STRETCH_EMA_PCT, np.asarray(table["rsi_day"]) >= STRETCH_RSI
            known = np.isfinite(np.asarray(table["dist_ema20"])) & np.isfinite(np.asarray(table["rsi_day"]))
            strong = np.asarray(table["move1_atr"]) >= 1.0
            ran = np.asarray(table["big_run"]) >= 3
        for scope, within in (("all days", known), ("a 1+ ATR day", known & strong), ("3+ big candles in a row", known & ran)):
            for label, mask in (("stretched", far | hot), ("not stretched", ~(far | hot)), ("10 %+ from EMA 20", far), ("RSI day 70+", hot)):
                block[f"{scope}: {label}"] = {name: group_line(mask & within, y) for name, y in ys.items()}
        for k, c in enumerate(CONDITIONS):
            block[f"cond: {c[0]}"] = {name: group_line(rule_mask({c[1]: np.asarray(table[c[1]])}, (c,)), y) for name, y in ys.items()}
        out[cp] = block
    return out


def touch_lines(work: Path, pool: str, cal_no: np.ndarray, shuffles: int) -> dict:
    """Test (b): entered after the session's first touch; against the same stock at every clock of the same day; the luck test moves whole days."""
    path = work / f"table_{pool}"
    maps = o.day_perms(len(cal_no), shuffles, 3203)
    out: dict = {}
    for tf in TOUCH_TFS:
        for side_index, (side, cp) in enumerate(SIDES):
            for h in TOUCH_HOLDS:
                y = np.load(path / f"touch_{tf}_{side}_{h}.npy")
                ctrl = np.load(path / f"clock_{side}_{h}.npy")
                good = np.isfinite(y)
                day, name = np.nonzero(good)
                if not len(day):
                    out[f"{tf} min|{cp}|{h}"] = {"n": 0}
                    continue
                diff = y[good] - ctrl[good]
                moved = ctrl[maps[:, day], name]
                real = np.nanmean(diff)
                luck = np.nanmean(y[maps[:, day], name] - moved, axis=1)
                both = good & np.isfinite(ctrl)
                out[f"{tf} min|{cp}|{h}"] = {"n": int(good.sum()), "days": int(len(np.unique(day))), "mean": _m(y[good]), "median": _med(y[good]), "win_pct": round(float((y[good] > 0).mean()) * 100, 1),
                                             "same_stock_every_clock": _m(ctrl[good]), "control_win_pct": round(float((ctrl[both] > 0).mean()) * 100, 1), "every_stock_every_day": _m(ctrl), "difference": _m(diff), "difference_t": clustered_t(diff, day),
                                             "beats_luck_95": bool(real > np.nanquantile(luck, 0.95)), "luck_p95": round(float(np.nanquantile(luck, 0.95)), 3)}
    return out


def run_report(work: Path, out: Path, txt: Path, summary: Path | None, record: bool, tops: int) -> None:
    from backtest import model_bound, trial_ledger
    import option_charges as oc
    bench = (model_bound.benchmark() or {}).get(BENCHMARK_KEY)
    with np.load(work / "calendar.npz") as held:
        cal_no = held["days"]
    years_of_day = np.array([ec.from_day(int(d)).year for d in cal_no])
    report: dict = {"label": LABEL, "config_version": config_version(), "friction_source": oc.friction_source(), "benchmark_rs_per_trade": bench, "windows": json.loads((work / "windows.json").read_text(encoding="utf-8")), "pools": {}}
    tried = FIRST_RUN_TRIES
    for pool in ("stock", "index"):
        meta = json.loads((work / f"table_{pool}" / "meta.json").read_text(encoding="utf-8"))
        block: dict = {"names": len(meta["names"]), "mismatched_rows": meta["mismatched_rows"], "banded_rows": meta["banded_rows"], "tables": bucket_tables(work, pool), "touch": touch_lines(work, pool, cal_no, 200), "search": {}, "rules": [], "pullback_rules": []}
        found: dict = {}
        tried += len(block["touch"])
        for side_index, (side, cp) in enumerate(SIDES):
            info = json.loads((work / f"index_{pool}_{cp}" / "rules.json").read_text(encoding="utf-8"))
            rules = [tuple(r) for r in info["rules"]]
            block[f"rules_{cp}"] = {"scored": len(rules), "dropped_too_few_picks": info["dropped_too_few"]}
            for outcome in outcome_names():
                f = read_search(work, pool, side_index, outcome)
                if f is None:
                    continue
                found[(cp, outcome)] = (f, rules)
                tried += len(rules)
        premium = [f for (cp, n), (f, _) in found.items() if "move" not in n]
        moves = [f for (cp, n), (f, _) in found.items() if "move" in n]
        lines = {"premium": luck_lines(premium), "underlying": luck_lines(moves)}
        block["luck_all_tries"] = lines
        maps = o.day_perms(len(cal_no), N_SHUFFLES, 3200)
        moved = o.day_shifts(len(cal_no), N_SHIFTS, 3201)
        for (cp, outcome), (f, rules) in found.items():
            own = luck_lines([f])
            score = f["score"]
            order = np.argsort(np.where(np.isfinite(score), -score, np.inf))
            has = np.isfinite(score)
            nested_rules = [rule_words(rules[int(k)]) if k >= 0 else None for k in f["nested_rules"]]
            block["search"][f"{cp}|{outcome}"] = {"tries": len(rules), "chosen_in_enough_windows": int(has.sum()), "best": round(float(score[order[0]]), 3) if has.any() else None, "best_rule": rule_words(rules[int(order[0])]) if has.any() else None, "best_trades": int(f["oos_n"][order[0]]) if has.any() else 0,
                                                  "nested": round(float(f["nested"][0]), 3), "nested_trades": int(f["nested"][1]), "nested_rules": nested_rules, "luck_this_outcome": own}
            side_index = 0 if cp == "CE" else 1
            if outcome.startswith("open|") and "move" not in outcome and has.any():
                for k in order[:tops]:
                    if not np.isfinite(score[k]):
                        continue
                    r = read_rule(work, pool, side_index, rules[int(k)], outcome, bench, maps, moved, years_of_day)
                    r["oos"] = round(float(score[k]), 3)
                    r["oos_trades"] = int(f["oos_n"][k])
                    r["verdict"] = passes(r, lines["premium"].get("moved_p95", np.inf), lines["premium"].get("shifted_p95", np.inf))
                    block["rules"].append(r)
                    print(pool, cp, outcome, r["rule"], r["oos"], r["verdict"]["passes"], flush=True)
            if outcome.endswith(("|move1", "|move2", "|move3")) and has.any():
                r = read_rule(work, pool, side_index, rules[int(order[0])], outcome, None, maps, moved, years_of_day)
                r["oos"] = round(float(score[order[0]]), 3)
                r["above_all_luck"] = bool(r["oos"] > lines["underlying"].get("moved_p95", np.inf) and r["oos"] > lines["underlying"].get("shifted_p95", np.inf))
                block.setdefault("underlying_rules", []).append(r)
        for words in PULLBACKS:
            combo = rule_from_words(words)
            for side_index in range(2):
                for outcome in outcome_names():
                    if (SIDES[side_index][1], outcome) in found:
                        block["pullback_rules"].append(read_rule(work, pool, side_index, combo, outcome, bench, maps, moved, years_of_day))
        report["pools"][pool] = block
    report["tried"] = tried
    passing = [r for b in report["pools"].values() for r in b["rules"] if r["verdict"]["passes"]]
    report["passing"] = passing
    report["best_premium_rule"] = max((r for r in report["pools"]["stock"]["rules"] if r["side"] == "CE"), key=lambda r: r["oos"], default=None)
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(text_of(report, summary), encoding="utf-8")
    if record:
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl",
                                  [{"ticket": TICKET, "study": STUDY, "exploratory": True, "evaluated_at": "2026-11-07", "combinations_tried": tried, "shuffles": N_SHUFFLES + N_SHIFTS, "config_version": config_version(),
                                    "note": "momentum continuation at a day's close, facts of one to three conditions, stocks and indexes, both sides, two entries, four option plans and the share's move, the owner's pullback to the 20 EMA among them; any candidate promoted later carries this total; on top of the T-3121, T-3154 and T-3165 totals"}])


def _tail(block: dict, name: str, cols=("close|move1", "close|move2", "close|move3", "open|move1", "open|2m")) -> str:
    return " | ".join(f"{c}: {short(block[name][c])}" for c in cols if c in block[name])


def text_of(report: dict, summary: Path | None) -> str:
    lines = [summary.read_text(encoding="utf-8").rstrip(), ""] if summary and summary.exists() else []
    lines += [report["label"], f"Friction: {report['friction_source']}", f"Benchmark to take off: Rs {report['benchmark_rs_per_trade']} a trade", f"Sessions {report['windows']['range']}, holdout from {report['windows']['holdout_from']} not read; config {report['config_version']}; tries counted {report['tried']}", ""]
    for pool, b in report["pools"].items():
        lines += [f"===== {pool.upper()}: {b['names']} names; rows whose 5-minute and day closes disagree (no outcome): {b['mismatched_rows']}; price-banded rows left out: {b['banded_rows']}; all-tries luck lines {b['luck_all_tries']}", ""]
        for cp, t in b["tables"].items():
            lines += [f"--- {cp}: base rate (every name, every day)", "  " + _tail(t, "base"), "", "--- run of big candles (close moved 0.5+ ATR), and closes in a row"]
            lines += [f"  {k}: " + _tail(t, k) for k in t if k.startswith(("big candles", "closes in"))]
            lines += ["", "--- stretched against not (10 %+ from EMA 20 or RSI day 70+)"]
            lines += [f"  {k}: " + _tail(t, k) for k in t if ":" in k and not k.startswith("cond")]
            lines += ["", "--- each fact alone"] + [f"  {k[6:]}: " + _tail(t, k, ("close|move1", "open|move1", "open|2m")) for k in t if k.startswith("cond")] + [""]
        lines += ["--- search, walk-forward: best of all tries on each outcome; nested = chosen on earlier years only"]
        for k, s in b["search"].items():
            lines.append(f"  {k}: {s['tries']} tries; best {s['best']} on {s['best_trades']} ({s['best_rule']}); nested {s['nested']} on {s['nested_trades']}; this outcome's luck {s['luck_this_outcome']}")
        lines += ["", "--- top premium rules, entry at the next open, with every control"]
        for r in b["rules"]:
            lines.append(f"  {r['side']} {r['outcome']} [{r['rule']}]: walk-forward {r['oos']} on {r['oos_trades']}; {short(r)}; random same number {r.get('random_same_number')}; luck moved {r.get('luck_moved_days')}; shifted {r.get('luck_shifted')}; one at a time {r.get('one_at_a_time')}; Rs {r.get('rupees_mean')} a lot (median {r.get('rupees_median')}, {r.get('rupees_as_pct_of_money')} % of all money in), less benchmark {r.get('rupees_less_benchmark')}; without 2020 {r.get('without_2020')}; stressed {r.get('stress_mean')}; windows {r.get('windows')}; {r['verdict']}")
        lines += ["", "--- best underlying rule per outcome"]
        for r in b.get("underlying_rules", []):
            lines.append(f"  {r['side']} {r['outcome']} [{r['rule']}]: walk-forward {r['oos']}, above all luck {r['above_all_luck']}; {short(r)}; shuffled {r.get('luck_moved_days')}; windows {r.get('windows')}")
        lines += ["", "--- THE OWNER'S PULLBACK TO THE 20 EMA (a): at the day's close, every outcome"]
        for r in b["pullback_rules"]:
            lines.append(f"  {r['side']} {r['outcome']} [{r['rule']}]: {short(r)}; random {r.get('random_same_number')}; luck moved {r.get('luck_moved_days')}; shifted {r.get('luck_shifted')}; Rs {r.get('rupees_mean')}, less benchmark {r.get('rupees_less_benchmark')}")
        lines += ["", "--- THE OWNER'S PULLBACK TO THE 20 EMA (b): entered after the first touch of the session, the share's move, % (hold 0 = that day's close)"]
        for k, r in b["touch"].items():
            if r.get("n"):
                lines.append(f"  {k}: {r['n']} on {r['days']} days: mean {r['mean']}, median {r['median']}, win {r['win_pct']} %; same stock every clock {r['same_stock_every_clock']} (win {r['control_win_pct']} %); difference {r['difference']} (t {r['difference_t']}), luck 95 % {r['luck_p95']}, {'beats it' if r['beats_luck_95'] else 'does not beat it'}")
        lines.append("")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------------- one named example: reads one stock's and NIFTY's day bars of the holdout, scores nothing

def run_illustrate(data: Path, out: Path, symbol: str, days: list[str], words: list[str]) -> None:
    """After the rule is frozen, as the owner asked: which conditions hold on the named days. This reads ``symbol``'s and NIFTY's stored day bars past the development cut, for these days' facts only;
    no outcome is read, nothing is chosen, no peer or 5-minute bar of that period is read, so a sector or last-hour or intraday fact stays unknown."""
    ctx, cache, windows, _ = o.load_context(data)
    bars = cache.daily(symbol)
    sessions = [b.session for b in bars]
    read = day_facts(sessions, [b.open for b in bars], [b.high for b in bars], [b.low for b in bars], [b.close for b in bars], [b.volume or 0 for b in bars])
    nifty = cache.daily(o.INDEX_SPOT_NAMES["NIFTY"])
    n_at = {b.session: i for i, b in enumerate(nifty)}
    n_close = np.array([b.close for b in nifty], dtype=float)
    n_day, n_week = closed_trends([b.session for b in nifty], n_close)
    result: dict = {"note": "reads one stock's and NIFTY's day bars past the development cut for these days' facts only; nothing scored or chosen; the newest day's stored close can be pre-auction", "days": {}}
    for text in days:
        d = date.fromisoformat(text)
        i, n = sessions.index(d), n_at[d]
        nifty_pct = (n_close[n] / n_close[n - 1] - 1) * 100
        nifty_3 = (n_close[n] / n_close[n - 3] - 1) * 100
        table = {name: float(sides[1][i]) for name, sides in read.items()}
        table.update({"nifty_day": float(nifty_pct), "nifty_trend": float(n_day[n] if n_day[n] == n_week[n] else 0.0), "rel1": table["ret1"] - float(nifty_pct), "rel3": table["ret3"] - float(nifty_3)})
        rows = {}
        for c in CONDITIONS:
            rows[c[0]] = bool(rule_mask({c[1]: np.array([table[c[1]]])}, (c,))[0]) if c[1] in table else None
        rules = {}
        for rule in words:
            flags = [rows[w.strip()] for w in rule.split(" + ")]
            rules[rule] = None if None in flags else all(flags)
        result["days"][text] = {"close": bars[i].close, "facts": {k: round(v, 2) if np.isfinite(v) else None for k, v in table.items()}, "conditions_holding": [k for k, v in rows.items() if v], "unknown": [k for k, v in rows.items() if v is None], "rules": rules}
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--calendar", "--build", "--assemble", "--search", "--more-luck", "--report", "--record", "--illustrate"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--shard")
    parser.add_argument("--symbols")
    parser.add_argument("--shuffles", type=int, default=N_SHUFFLES)
    parser.add_argument("--shifts", type=int, default=N_SHIFTS)
    parser.add_argument("--tops", type=int, default=5)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--symbol", default="M&M")
    parser.add_argument("--days", default="2026-11-02,2026-11-03,2026-11-04,2026-11-05")
    parser.add_argument("--rule", action="append", default=[])
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.calendar:
        hold.run_calendar(args.data, args.work)
    elif args.build:
        run_build(args.data, args.work, args.shard, args.symbols.split(",") if args.symbols else None)
    elif args.assemble:
        run_assemble(args.data, args.work)
    elif args.search:
        run_search(args.work, args.shard, args.shuffles, args.shifts)
    elif args.more_luck:
        run_more_luck(args.work, args.shard, args.shuffles, args.shifts)
    elif args.report:
        run_report(args.work, args.out, args.txt, args.summary, args.record, args.tops)
    elif args.illustrate:
        run_illustrate(args.data, args.out, args.symbol, args.days.split(","), args.rule)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
