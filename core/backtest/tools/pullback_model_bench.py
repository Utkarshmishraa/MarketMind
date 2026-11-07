"""T-3207 (owner 7 Nov 2026): does a plain numeric model predict whether a 20 EMA pullback holds or fails? RESEARCH ONLY: nothing
here changes a live rule, card or setting; no Kite, no third-party model library; read-only on an after-close copy. Holdout: every
candle at or past ``HOLDOUT_FROM`` is cut while it loads, so no feature, outcome or indicator of a development row can read one.

Touch, as in the 7 Nov review (ema-pullback-stops.txt, section 0): last closed 5m bar in trend the same way, closed on the good side, a
high at least 1 ATR past the line in the last 12 bars; this bar reaches the line; first touch until price closes 1 ATR past the line
again; 09:45-15:00. Mirrored for falls and puts. Facts are read at the close of the touch bar, and the outcome starts on the next bar.

Targets. ``held_day``, ``held_next``, ``held_second``: T-3196's own score (shared.contracts.ema_pullback.score): no 5-minute close past
line - 0.5 ATR from the read on, through the session, the next, the second next, cumulative. A touch whose own bar closed past that
level has already failed and is left out (counted). ``q5_hold``: the review's Q5 reading, back to the entry level before the wider line,
same day (a touch whose bar reached the wider line is left out).

Models: ``logit`` (ridge logistic regression), ``stump`` and ``tree3`` (gradient boosting, depth 1 and depth 3), each on the same facts.
Controls: ``base`` (the training share, a constant), ``clock`` (time left only), ``geometry`` (time left and distance to the failure
level only: what a random walk alone would make of it), random times on the same days, and the shuffled-day luck tests. Walk-forward by
calendar year: fit up to Y-2, calibrate on Y-1, test on Y, for 2019 to 2024, with five calendar days between them so that two-session
outcomes cannot overlap. No setting was searched: the settings below are the only ones run.

WHAT "CLEARLY BEATS" MEANS, fixed in this file before any fit ran (``clearly_beats``). On ``held_day`` or ``held_second``, one model, one lane:
  1. log-loss better than the base rate, 90 % date interval above zero, and better in every test year;
  2. AUC at least 0.55 and above the 95th percentile of the shuffled-day luck test;
  3. top decile hit rate at least 5 points above the base rate, bottom decile at least 5 points below;
  4. calibration: mean absolute gap across ten probability bands at most 2 points;
  5. AUC above 0.5 in each of the up, down and sideways regimes;
  6. log-loss better than the ``geometry`` control, 90 % date interval above zero: a model that only rediscovers "less time left, further
     from the level" is a ruler, not a prediction, and does not need a model;
  7. on the stored live trigger points, log-loss not worse than the base rate (90 % date interval upper end above zero).
All seven or nothing goes live. MODELLED premium figures are reported, never part of the rule.

Option premiums do not exist for these years. MODELLED: at the money, 14 calendar days left, Black-Scholes at the 20-session realised vol of
the prior close (not an implied vol), measured friction table per side and dated charges on one lot taken as Rs 15 lakh of underlying.
The friction table is 16 sessions of one rising market; decay of a shorter contract and any IV change are not in it. Upper bound.

    python -m backtest.tools.pullback_model_bench --data <backup>/replay-data/data/backtest --work <dir> --build --cpus 6
    python -m backtest.tools.pullback_model_bench --work <dir> --fit --cpus 6
    python -m backtest.tools.pullback_model_bench --data ... --work <dir> --live <points.jsonl> --minutes <backup>/replay-data/data/minute_history/minute
    python -m backtest.tools.pullback_model_bench --work <dir> --report --out <txt> [--record]

Add ``--log <file>``: every step writes a stamped line at its start and end, progress at least every 60 seconds (done of total, rate, time left,
memory), any error with its traceback, each line flushed so it can be read while it runs. Each step has a time limit and a stall limit
(``STEP_LIMITS``): past either it writes why and stops that step, and the steps after it do not run. Run from a Linux copy of core, never /mnt/d
(COMMANDS known problem 22: a schedule look-up stats its files per row across the Windows-drive bridge).
"""
from __future__ import annotations

import argparse
import contextlib
import gzip
import json
import math
import multiprocessing
import os
import signal
import sys
import threading
import time
import traceback
from datetime import date, datetime, timedelta
from multiprocessing import Pool
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

import shared.session
from shared.contracts import ema_pullback as rule
from shared.contracts import indicators, option_facts
from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_spot_name
from shared.contracts.session_date import IST

TICKET = "T-3207"
HOLDOUT_FROM = date(2024, 4, 29)   # every study's development cut (backtest/studies/*_preregistration.json holdout_from)
FIRST_YEAR = 2016
TEST_YEARS = (2019, 2020, 2021, 2022, 2023, 2024)
EMBARGO_DAYS = 5
OPEN_MIN, CLOSE_MIN = 555, 930     # the regular session's 5-minute grid in these bars; short sessions are left out below
FIRST_TOUCH_MIN, LAST_TOUCH_MIN = 585, 900
SHORT_SESSION_BARS = 50
BAND_ATR = 0.5                     # config/pullback_read.yaml band_atr, the study's value
ENTRY_DAILY_ATR = 0.44             # ideas.yaml staged.stop_atr, the review's "back to entry"
OPTION_DAYS = 14
ONE_LOT_RUPEES = 1_500_000.0

FEATURES = ("depth_atr", "close_vs_line", "closed_back", "vol_log_ratio", "vol_missing", "minutes_left", "sqrt_left", "trend_age", "trend_gap",
            "ema_slope", "daily_gap", "daily_same", "weekly_gap", "weekly_same", "nifty_same", "nifty_dist", "nifty_day_pct", "atr_bp",
            "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite", "rsi", "is_short")
F = {name: k for k, name in enumerate(FEATURES)}
TARGETS = ("held_day", "held_next", "held_second", "q5_hold")
HOLD_TARGETS = ("held_day", "held_next", "held_second")
OUTCOMES = TARGETS + ("ret_day_bp", "ret_two_bp", "prem_day", "prem_two", "prem_day_stress", "bad")
Y = {name: k for k, name in enumerate(OUTCOMES)}
META = ("symbol", "ord", "year", "slot", "regime", "side")
M = {name: k for k, name in enumerate(META)}
MODELS = ("logit", "stump", "tree3")
CONTROLS = ("clock", "geometry")
LANES = ("index", "stock")
SAMPLES = ("touch", "random")
RIDGE = 1.0
BINS = 32
BOOST = {"stump": {"rounds": 300, "depth": 1}, "tree3": {"rounds": 150, "depth": 3}}
LEARNING_RATE, SUBSAMPLE, MIN_LEAF, L2 = 0.05, 0.5, 50, 1.0
SHUFFLES = 200
PIPELINE_SHUFFLES = {"logit": 20, "tree3": 5}
STEP_LIMITS = {"build": (3600, 900), "fit": (21600, 3600), "live": (1800, 600), "report": (7200, 1800)}   # seconds: whole step, no item finished
PROGRESS_SECONDS = 60.0
HARD_STOP_GRACE = 120.0


# ---- the step log ----

class StepStopped(Exception):
    """A step ran past its time limit or stalled; the message says which."""


def memory_words() -> str:
    """This run's own memory (itself and its workers) and what the machine still has available. Linux only; elsewhere it says so."""
    try:
        own = 0
        for pid in [os.getpid()] + [c.pid for c in multiprocessing.active_children()]:
            with contextlib.suppress(OSError), open(f"/proc/{pid}/status", encoding="ascii") as fh:
                own += next((int(line.split()[1]) for line in fh if line.startswith("VmRSS:")), 0)
        with open("/proc/meminfo", encoding="ascii") as fh:
            free = next(int(line.split()[1]) for line in fh if line.startswith("MemAvailable:"))
        return f"memory run {own // 1024} MB, machine available {free // 1024} MB"
    except (OSError, StopIteration, ValueError):
        return "memory not readable here"


class StepLog:
    """One log file for a run: stamped, flushed lines. ``step`` watches a step from a side thread, so a line appears even while the step sits in
    one long call, and a limit is enforced even then: SIGALRM stops Python code, and past a grace period a stuck C call ends the process."""

    def __init__(self, path: Path | None, *, every: float = PROGRESS_SECONDS, grace: float = HARD_STOP_GRACE, also_print: bool = True) -> None:
        self.path, self.every, self.grace, self.also_print = path, every, grace, also_print
        self.lock = threading.Lock()
        self.name, self.total, self.count = "", 0, 0
        self.why: str | None = None
        self.errors = 0
        self._progress_at = time.monotonic()

    def line(self, text: str) -> None:
        stamped = f"{datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S')} IST {text}"
        with self.lock:
            if self.path is not None:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(stamped + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
            if self.also_print:
                print(stamped, flush=True)

    def done(self, count: int = 1) -> None:
        self.count += count
        self._progress_at = time.monotonic()

    def error(self, where: str, text: str) -> None:
        self.errors += 1
        self.line(f"ERROR {self.name} {where}:\n{text.rstrip()}")

    def progress_words(self, elapsed: float) -> str:
        rate = self.count / elapsed if elapsed > 0 else 0.0
        left = f"{(self.total - self.count) / rate / 60:.1f} min left" if rate > 0 and self.total else "time left not known yet"
        return f"{self.name}: {self.count} of {self.total or '?'} done, {rate * 60:.1f} a minute, {left}, {memory_words()}"

    def _watch(self, started: float, limit: float, stall: float, stop: threading.Event, main: int) -> None:
        last = started
        ended_at = None
        while not stop.wait(min(1.0, self.every)):
            now = time.monotonic()
            if ended_at is not None:
                if now - ended_at > self.grace:
                    self.line(f"HARD STOP {self.name}: still inside one call {self.grace:.0f} s after it was told to stop. Ending the process.")
                    os._exit(3)
                continue
            if now - last >= self.every:
                self.line("PROGRESS " + self.progress_words(now - started))
                last = now
            why = None
            if now - started > limit:
                why = f"past its time limit of {limit:.0f} s with {self.count} of {self.total or '?'} done"
            elif now - self._progress_at > stall:
                why = f"stalled: nothing finished for {now - self._progress_at:.0f} s (limit {stall:.0f} s), {self.count} of {self.total or '?'} done"
            if why:
                self.why, ended_at = why, now
                if hasattr(signal, "pthread_kill"):
                    signal.pthread_kill(main, signal.SIGALRM)

    @contextlib.contextmanager
    def step(self, name: str, *, total: int = 0, limit: float, stall: float):
        self.name, self.total, self.count, self.why = name, total, 0, None
        started = self._progress_at = time.monotonic()
        self.line(f"START {name}: limit {limit:.0f} s, stall limit {stall:.0f} s, {memory_words()}")

        def stopped(*_: Any) -> None:
            raise StepStopped(self.why or "stopped")
        previous = signal.signal(signal.SIGALRM, stopped) if hasattr(signal, "SIGALRM") else None
        stop = threading.Event()
        watcher = threading.Thread(target=self._watch, args=(started, limit, stall, stop, threading.main_thread().ident), daemon=True)
        watcher.start()
        try:
            yield self
            self.line(f"END {name}: finished in {time.monotonic() - started:.0f} s, {self.count} of {self.total or '?'} done, {self.errors} errors, {memory_words()}")
        except StepStopped as exc:
            self.line(f"STOPPED {name}: {exc}. It wrote what it had finished; the steps after it do not run.")
            raise
        except Exception:
            self.line(f"ERROR {name}: failed after {time.monotonic() - started:.0f} s:\n{traceback.format_exc().rstrip()}")
            raise
        finally:
            stop.set()
            watcher.join(timeout=5)
            if previous is not None:
                signal.signal(signal.SIGALRM, previous)


def guarded(job: tuple) -> tuple[Any, str | None]:
    """A pool item: its result, or its traceback for the log; one bad item never loses the rest of a step."""
    fn, arg = job
    try:
        return fn(arg), None
    except Exception:
        return arg, traceback.format_exc()


def run_items(log: StepLog, fn: Any, items: list, cpus: int) -> None:
    """Every item on the pool, counted on the log. A stopped step leaves the pool through ``with``, which ends the workers."""
    with Pool(cpus) as pool:
        for result, failure in pool.imap_unordered(guarded, [(fn, item) for item in items]):
            log.done()
            if failure:
                log.error(str(result)[:120], failure)


# ---- candles ----

class Bars(NamedTuple):
    t: np.ndarray   # minutes: date ordinal x 1440 + minute of the day, IST
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray


def _stamp(text: str) -> tuple[date, int]:
    return date(int(text[:4]), int(text[5:7]), int(text[8:10])), int(text[11:13]) * 60 + int(text[14:16])


def development_rows(candles: list[list], before: date = HOLDOUT_FROM) -> list[tuple]:
    """[stamp, o, h, l, c, v] of the session grid, candles at or past the holdout dropped before anything is computed."""
    rows = []
    for row in candles:
        day, minute = _stamp(row[0])
        if day < before and OPEN_MIN <= minute < CLOSE_MIN:
            rows.append((day.toordinal() * 1440 + minute, row[1], row[2], row[3], row[4], row[5] or 0))
    return rows


def bars_of(rows: list[tuple]) -> Bars | None:
    if not rows:
        return None
    a = np.array(rows, dtype=np.float64)
    a = a[np.argsort(a[:, 0], kind="stable")]
    return Bars(a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


def load_development(data: Path, name: str) -> Bars | None:
    rows: list[tuple] = []
    for year in range(FIRST_YEAR, HOLDOUT_FROM.year + 1):   # a later year's file is never opened
        path = data / "5minute" / name / f"{year}.json.gz"
        if path.exists():
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                rows.extend(development_rows(json.load(fh)["candles"]))
    return bars_of(rows)


def series(values: list) -> np.ndarray:
    return np.array(values, dtype=np.float64)


def run_length(mask: np.ndarray) -> np.ndarray:
    """How many bars in a row ``mask`` has held, this one included; 0 where it does not hold."""
    index = np.arange(len(mask))
    return index - np.maximum.accumulate(np.where(mask, -1, index))


def frame_context(b: Bars) -> dict[str, np.ndarray]:
    """The line, ATR, RSI and trend of each bar, from that bar and earlier only (shared.contracts.indicators, as live)."""
    closes, highs, lows = b.c.tolist(), b.h.tolist(), b.l.tolist()
    e20, e50 = series(indicators.ema(closes, 20)), series(indicators.ema(closes, 50))
    earlier = np.full(len(e20), np.nan)
    earlier[5:] = e20[:-5]
    with np.errstate(invalid="ignore"):
        up, down = (e20 > e50) & (e20 > earlier), (e20 < e50) & (e20 < earlier)
    return {"e20": e20, "e50": e50, "earlier": earlier, "atr": series(indicators.atr(highs, lows, closes, 14)), "rsi": series(indicators.rsi(closes, 14)),
            "up": up, "down": down, "age_up": run_length(up), "age_down": run_length(down)}


class DayTable(NamedTuple):
    days: np.ndarray    # ordinals, closed sessions
    close: np.ndarray
    atr: np.ndarray
    e20: np.ndarray
    high_year: np.ndarray
    low_year: np.ndarray
    vol20: np.ndarray
    week_keys: np.ndarray
    week_close: np.ndarray
    week_e20: np.ndarray


def _week_key(ordinal: int) -> int:
    year, week, _ = date.fromordinal(int(ordinal)).isocalendar()
    return year * 100 + week


def day_table(days: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray) -> DayTable:
    n = len(days)
    atr = series(indicators.atr(high.tolist(), low.tolist(), close.tolist(), 14))
    e20 = series(indicators.ema(close.tolist(), 20))
    high_year, low_year, vol20 = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        logs = np.r_[np.nan, np.diff(np.log(np.where(close > 0, close, np.nan)))]
    for i in range(n):
        if i >= 59:
            high_year[i], low_year[i] = high[max(0, i - 249):i + 1].max(), low[max(0, i - 249):i + 1].min()
        if i >= 20:
            vol20[i] = float(np.nanstd(logs[i - 19:i + 1])) * math.sqrt(252)
    keys = np.array([_week_key(d) for d in days], dtype=np.int64)
    week_keys, reversed_first = np.unique(keys[::-1], return_index=True)
    last_of_week = n - 1 - reversed_first
    week_close = close[last_of_week]
    return DayTable(days, close, atr, e20, high_year, low_year, vol20, week_keys, week_close, series(indicators.ema(week_close.tolist(), 20)))


def day_facts(table: DayTable, session_ord: np.ndarray, session_open: np.ndarray, price: np.ndarray, sign: int) -> dict[str, np.ndarray]:
    """Facts of the closed days before each session, and of its open. The session's own high, low and close are never read."""
    prev = np.searchsorted(table.days, session_ord, side="left") - 1
    has = prev >= 5
    p = np.where(has, prev, 0)
    atr = np.where(has, table.atr[p], np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        daily_gap = sign * (table.close[p] - table.e20[p]) / atr
        moving = sign * (table.e20[p] - table.e20[np.maximum(p - 5, 0)]) > 0
        extreme, opposite = (table.high_year[p], table.low_year[p]) if sign > 0 else (table.low_year[p], table.high_year[p])
        keys = np.array([_week_key(d) for d in session_ord], dtype=np.int64)
        w = np.searchsorted(table.week_keys, keys, side="left") - 1
        known = w >= 19
        wi = np.where(known, w, 0)
        weekly_gap = np.where(known, sign * (table.week_close[wi] - table.week_e20[wi]) / atr, np.nan)
        return {"daily_gap": daily_gap, "daily_same": np.where(np.isfinite(daily_gap), ((daily_gap > 0) & moving).astype(float), np.nan),
                "weekly_gap": weekly_gap, "weekly_same": np.where(np.isfinite(weekly_gap), (weekly_gap > 0).astype(float), np.nan),
                "gap": sign * (session_open - table.close[p]) / atr, "day_atr_pct": atr / price * 100,
                "to_year_extreme": np.log1p(np.maximum(sign * (extreme - price) / atr, 0)),
                "from_year_opposite": np.log1p(np.maximum(sign * (price - opposite) / atr, 0)), "day_atr": atr, "vol20": np.where(has, table.vol20[p], np.nan)}


class Market(NamedTuple):
    t: np.ndarray
    c: np.ndarray
    e20: np.ndarray
    atr: np.ndarray
    up: np.ndarray
    down: np.ndarray
    day_open: np.ndarray
    table: DayTable


def market_of(b: Bars) -> Market:
    frame = frame_context(b)
    days = b.t // 1440
    unique, first = np.unique(days, return_index=True)
    last = np.r_[first[1:] - 1, len(days) - 1]
    high = np.array([b.h[s:e + 1].max() for s, e in zip(first, last)])
    low = np.array([b.l[s:e + 1].min() for s, e in zip(first, last)])
    return Market(b.t, b.c, frame["e20"], frame["atr"], frame["up"], frame["down"], b.o[first][np.searchsorted(unique, days)], day_table(unique, high, low, b.c[last]))


def market_facts(m: Market, bar_open: np.ndarray, sign: int) -> dict[str, np.ndarray]:
    """NIFTY at its bar closing with this one (known at this close)."""
    j = np.searchsorted(m.t, bar_open, side="right") - 1
    has = j >= 0
    k = np.where(has, j, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        same = np.where(has, (m.up if sign > 0 else m.down)[k].astype(float), np.nan)
        dist = np.where(has, sign * (m.c[k] - m.e20[k]) / m.atr[k], np.nan)
        day = np.where(has, sign * (m.c[k] - m.day_open[k]) / m.day_open[k] * 100, np.nan)
    return {"nifty_same": same, "nifty_dist": dist, "nifty_day_pct": day}


def regime_of(table: DayTable, session_ord: np.ndarray) -> np.ndarray:
    """NIFTY's regime at the prior close: 1 up (above its daily EMA20, which is rising over 5 days), -1 down, 0 sideways."""
    p = np.searchsorted(table.days, session_ord, side="left") - 1
    k = np.maximum(p, 0)
    earlier = table.e20[np.maximum(k - 5, 0)]
    with np.errstate(invalid="ignore"):
        up = (table.close[k] > table.e20[k]) & (table.e20[k] > earlier)
        down = (table.close[k] < table.e20[k]) & (table.e20[k] < earlier)
    return np.where(p < 5, 0, np.where(up, 1, np.where(down, -1, 0)))


def assemble(*, sign: int, line: np.ndarray, atr: np.ndarray, reach: np.ndarray, price: np.ndarray, minute_end: np.ndarray, vol_recent: np.ndarray,
             vol_prior: np.ndarray, age: np.ndarray, e20: np.ndarray, e50: np.ndarray, e20_before: np.ndarray, rsi: np.ndarray,
             day: dict[str, np.ndarray], market: dict[str, np.ndarray]) -> np.ndarray:
    """The fact matrix, in one place for history and live, mirrored for falls: every value reads as "the good way is up".
    ``reach``: the bar's extreme towards the line; ``price``: the close known at this moment; both unmirrored."""
    n = len(line)
    out = np.full((n, len(FEATURES)), np.nan, dtype=np.float32)
    with np.errstate(invalid="ignore", divide="ignore"):
        left = np.maximum(CLOSE_MIN - minute_end, 0.0)
        vol_ok = (vol_recent > 0) & (vol_prior > 0)
        out[:, F["depth_atr"]] = np.maximum(sign * (line - reach) / atr, 0.0)
        out[:, F["close_vs_line"]] = sign * (price - line) / atr
        out[:, F["closed_back"]] = (sign * (price - line) > 0).astype(float)
        out[:, F["vol_log_ratio"]] = np.where(vol_ok, np.log(np.where(vol_ok, vol_recent / np.where(vol_ok, vol_prior, 1.0), 1.0)), np.nan)
        out[:, F["vol_missing"]] = (~vol_ok).astype(float)
        out[:, F["minutes_left"]] = left / (CLOSE_MIN - OPEN_MIN)
        out[:, F["sqrt_left"]] = np.sqrt(left / (CLOSE_MIN - OPEN_MIN))
        out[:, F["trend_age"]] = np.log1p(age)
        out[:, F["trend_gap"]] = sign * (e20 - e50) / atr
        out[:, F["ema_slope"]] = sign * (e20 - e20_before) / atr
        out[:, F["atr_bp"]] = np.log(atr / price * 1e4)
        out[:, F["rsi"]] = (rsi if sign > 0 else 100.0 - rsi) / 100.0
    out[:, F["is_short"]] = float(sign < 0)
    for key in ("daily_gap", "daily_same", "weekly_gap", "weekly_same", "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite"):
        out[:, F[key]] = day[key]
    for key in ("nifty_same", "nifty_dist", "nifty_day_pct"):
        out[:, F[key]] = market[key]
    return out


def find_touches(frame_long: dict[str, np.ndarray], h: np.ndarray, l: np.ndarray, c: np.ndarray, minutes: np.ndarray) -> list[int]:
    """The review's touch in the long frame (falls already mirrored). A bar qualifies on the bars closed before it."""
    n = len(c)
    e20, atr, trend = frame_long["e20"], frame_long["atr"], frame_long["trend"]
    if n < 70:
        return []
    from numpy.lib.stride_tricks import sliding_window_view
    high_12 = np.full(n, np.nan)
    high_12[11:] = sliding_window_view(h, 12).max(axis=1)
    cand = np.zeros(n, dtype=bool)
    with np.errstate(invalid="ignore"):
        cand[1:] = trend[:-1] & (c[:-1] > e20[:-1]) & (high_12[:-1] >= e20[:-1] + atr[:-1]) & (l[1:] <= e20[:-1]) & (minutes[1:] >= FIRST_TOUCH_MIN) & (minutes[1:] <= LAST_TOUCH_MIN)
        armed = np.flatnonzero(c >= e20 + atr)
    touches, last = [], -1
    for i in np.flatnonzero(cand):
        k = np.searchsorted(armed, i)
        if k == 0 or (last >= 0 and armed[k - 1] <= last):
            continue
        last = int(i)
        touches.append(int(i))
    return touches


def holds_through(c_long: np.ndarray, start: int, ends: list[int | None], level: float) -> tuple[list[float], int]:
    """T-3196's score in the long frame: no close under ``level`` from bar ``start`` on, cumulative through each session's last bar.
    A session that does not exist stays unknown (nan), never held. The bar of the first such close, or -1."""
    out, first_break, begin = [], -1, start
    for end in ends:
        if end is None:
            out.append(float("nan") if first_break < 0 else 0.0)
            continue
        if first_break < 0 and begin <= end:
            seg = c_long[begin:end + 1] < level
            if seg.any():
                first_break = begin + int(seg.argmax())
            begin = end + 1
        out.append(0.0 if first_break >= 0 else 1.0)
    return out, first_break


def back_to_entry(h_long: np.ndarray, l_long: np.ndarray, start: int, end: int, entry: float, level: float) -> float:
    """The review's Q5: reaches back to the entry level before the wider line, same day."""
    for k in range(start, end + 1):
        if l_long[k] <= level:
            return 0.0
        if h_long[k] >= entry:
            return 1.0
    return 0.0


def modelled_net(pricing: Any, sign: int, spot_in: float, spot_out: float, minutes_held: float, vol: float, day: date, at_in: datetime, at_out: datetime, rate: float) -> tuple[float, float]:
    """MODELLED (% of the money in, stressed %): module docstring. nan when the cost table has no cell or the vol is unknown."""
    if not (vol > 0 and spot_in > 0 and spot_out > 0):
        return float("nan"), float("nan")
    kind = "CE" if sign > 0 else "PE"
    years_in = OPTION_DAYS / 365.0
    years_out = max(years_in - minutes_held / (365.0 * 1440.0), 1e-6)
    entry = option_facts.bs_price(spot_in, spot_in, years_in, vol, rate, kind)
    out = option_facts.bs_price(spot_out, spot_in, years_out, vol, rate, kind)
    got = pricing.net(entry, out, day, at_in, at_out, spot_in, spot_in, spot_out, kind, max(1, round(ONE_LOT_RUPEES / spot_in)))
    return (float("nan"), float("nan")) if got is None else (float(got[0]), float(got[3]))


def _at(minutes: int) -> datetime:
    return datetime.combine(date.fromordinal(int(minutes // 1440)), datetime.min.time(), IST) + timedelta(minutes=int(minutes % 1440))


def symbol_rows(symbol_id: int, name: str, b: Bars, market: Market, pricing: Any, rate: float, seed: int) -> dict[str, np.ndarray]:
    """Touches and random-time controls of one name, both ways, with facts, outcomes and meta."""
    rng = np.random.default_rng(seed)
    frame = frame_context(b)
    t, minutes = b.t, b.t % 1440
    days = b.t // 1440
    unique, first = np.unique(days, return_index=True)
    last = np.r_[first[1:] - 1, len(t) - 1]
    day_bars = last - first + 1
    high = np.array([b.h[s:e + 1].max() for s, e in zip(first, last)])
    low = np.array([b.l[s:e + 1].min() for s, e in zip(first, last)])
    table = day_table(unique, high, low, b.c[last])
    pos = np.searchsorted(unique, days)
    groups: dict[str, list[np.ndarray]] = {f"{s}_{p}": [] for s in SAMPLES for p in "XYM"}
    seen = 0
    for sign in (1, -1):
        o, h, l, c = (b.o, b.h, b.l, b.c) if sign > 0 else (-b.o, -b.l, -b.h, -b.c)
        e20, e50 = sign * frame["e20"], sign * frame["e50"]
        trend, age = (frame["up"], frame["age_up"]) if sign > 0 else (frame["down"], frame["age_down"])
        atr = frame["atr"]
        long_frame = {"e20": e20, "atr": atr, "trend": trend}
        touches = [i for i in find_touches(long_frame, h, l, c, minutes) if pos[i] >= 25 and day_bars[pos[i]] >= SHORT_SESSION_BARS and atr[i - 1] > 0]
        for sample in SAMPLES:
            if sample == "touch":
                idx = np.array(touches, dtype=np.int64)
                lines = frame["e20"][idx - 1] if len(idx) else np.zeros(0)   # the line of the last closed bar
                fills = None
            else:
                picked = []
                for i in touches:
                    s, e = first[pos[i]], last[pos[i]]
                    choices = np.flatnonzero((minutes[s:e + 1] >= FIRST_TOUCH_MIN) & (minutes[s:e + 1] <= LAST_TOUCH_MIN)) + s
                    choices = choices[(choices >= 1) & (atr[np.maximum(choices - 1, 0)] > 0)]
                    picked.append(int(choices[rng.integers(len(choices))]) if len(choices) else -1)
                idx = np.array([q for q in picked if q >= 0], dtype=np.int64)
                lines = sign * o[idx]      # the bar's open stands in for a line at a random time, as the review's control
                fills = o[idx]
            if not len(idx):
                continue
            if sample == "touch":
                seen += len(idx)
            real_line = lines
            line_long = sign * real_line
            a = atr[idx - 1]
            levels = line_long - BAND_ATR * a
            valid = c[idx] >= levels
            idx, real_line, line_long, a, levels = idx[valid], real_line[valid], line_long[valid], a[valid], levels[valid]
            fills = None if fills is None else fills[valid]
            if not len(idx):
                continue
            ses = pos[idx]
            price = b.c[idx]
            vol_recent = np.array([b.v[i - 2:i + 1].mean() if i >= 12 else np.nan for i in idx])
            vol_prior = np.array([b.v[i - 12:i - 2].mean() if i >= 12 else np.nan for i in idx])
            day = day_facts(table, unique[ses], b.o[first[ses]], price, sign)
            nifty = market_facts(market, t[idx], sign)
            X = assemble(sign=sign, line=real_line, atr=a, reach=(b.l[idx] if sign > 0 else b.h[idx]), price=price, minute_end=(minutes[idx] + 5).astype(float),
                         vol_recent=vol_recent, vol_prior=vol_prior, age=age[idx - 1].astype(float), e20=frame["e20"][idx - 1], e50=frame["e50"][idx - 1],
                         e20_before=frame["e20"][np.maximum(idx - 6, 0)], rsi=frame["rsi"][idx], day=day, market=nifty)
            Yrows = np.full((len(idx), len(OUTCOMES)), np.nan, dtype=np.float32)
            for row, i in enumerate(idx):
                d0 = int(ses[row])
                ends: list[int | None] = [int(last[d0]), int(last[d0 + 1]) if d0 + 1 < len(last) else None, int(last[d0 + 2]) if d0 + 2 < len(last) else None]
                held, broke = holds_through(c, int(i) + 1, ends, float(levels[row]))
                Yrows[row, Y["held_day"]], Yrows[row, Y["held_next"]], Yrows[row, Y["held_second"]] = held
                if l[i] > levels[row] and day["day_atr"][row] > 0:
                    start = float(fills[row]) if fills is not None else min(float(o[i]), float(line_long[row]))
                    Yrows[row, Y["q5_hold"]] = back_to_entry(h, l, int(i) + 1, ends[0], start + ENTRY_DAILY_ATR * float(day["day_atr"][row]), float(levels[row]))
                exit_day = broke if 0 <= broke <= ends[0] else ends[0]
                ret_day = (c[exit_day] - c[i]) / abs(c[i])
                Yrows[row, Y["ret_day_bp"]] = ret_day * 1e4
                exit_two = None
                if ends[2] is not None:
                    exit_two = broke if 0 <= broke <= ends[2] else ends[2]
                    Yrows[row, Y["ret_two_bp"]] = (c[exit_two] - c[i]) / abs(c[i]) * 1e4
                bad = abs(ret_day) >= 0.05 or b.c[i] <= 0 or (exit_two is not None and abs((c[exit_two] - c[i]) / abs(c[i])) >= 0.25)
                Yrows[row, Y["bad"]] = float(bad)
                if bad or pricing is None:
                    continue
                at_in, at_out = int(t[i]) + 5, int(t[exit_day]) + 5
                vol = float(day["vol20"][row])
                Yrows[row, Y["prem_day"]], Yrows[row, Y["prem_day_stress"]] = modelled_net(pricing, sign, float(b.c[i]), float(b.c[exit_day]), at_out - at_in, vol, date.fromordinal(int(unique[d0])), _at(at_in), _at(at_out), rate)
                if exit_two is not None:
                    at_two = int(t[exit_two]) + 5
                    Yrows[row, Y["prem_two"]] = modelled_net(pricing, sign, float(b.c[i]), float(b.c[exit_two]), at_two - at_in, vol, date.fromordinal(int(unique[d0])), _at(at_in), _at(at_two), rate)[0]
            meta = np.zeros((len(idx), len(META)), dtype=np.int32)
            meta[:, M["symbol"]] = symbol_id
            meta[:, M["ord"]] = unique[ses]
            meta[:, M["year"]] = [date.fromordinal(int(d)).year for d in unique[ses]]
            meta[:, M["slot"]] = (minutes[idx] - OPEN_MIN) // 5
            meta[:, M["regime"]] = regime_of(market.table, unique[ses])
            meta[:, M["side"]] = sign
            groups[f"{sample}_X"].append(X)
            groups[f"{sample}_Y"].append(Yrows)
            groups[f"{sample}_M"].append(meta)
    out: dict[str, np.ndarray] = {"touches_seen": np.array([seen])}
    for key, parts in groups.items():
        width = {"X": len(FEATURES), "Y": len(OUTCOMES), "M": len(META)}[key[-1]]
        kind = np.int32 if key[-1] == "M" else np.float32
        out[key] = np.vstack(parts) if parts else np.zeros((0, width), dtype=kind)
    return out


# ---- models: numpy only ----

def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def logit(p: np.ndarray) -> np.ndarray:
    q = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(q / (1 - q))


def fit_logistic(A: np.ndarray, y: np.ndarray, ridge: float = RIDGE, iters: int = 15) -> np.ndarray:
    """Newton steps on a design with its intercept in column 0 (the intercept takes no ridge). Coefficients."""
    A = np.asarray(A, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    beta = np.zeros(A.shape[1])
    beta[0] = float(logit(np.array([y.mean()]))[0])
    penalty = np.full(A.shape[1], ridge)
    penalty[0] = 0.0
    for _ in range(iters):
        p = sigmoid(A @ beta)
        w = np.maximum(p * (1 - p), 1e-6)
        step = np.linalg.solve((A * w[:, None]).T @ A + np.diag(penalty + 1e-9), A.T @ (y - p) - penalty * beta)
        beta = beta + step
        if float(np.max(np.abs(step))) < 1e-5:
            break
    return beta


def design_columns(kind: str, X: np.ndarray) -> np.ndarray:
    """The columns a logistic model reads: every fact for ``logit``; only time left and distance for the controls."""
    X = np.asarray(X, dtype=np.float64)
    if kind == "logit":
        return X
    root = X[:, F["sqrt_left"]]
    side = X[:, F["is_short"]]
    if kind == "clock":
        return np.column_stack([root, root * root, side])
    if kind == "geometry":
        dist = X[:, F["close_vs_line"]] + BAND_ATR
        return np.column_stack([root, root * root, dist, dist * dist, dist / np.maximum(root, 0.05), dist * root, side])
    raise ValueError(kind)


def fit_linear_model(kind: str, X: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    C = design_columns(kind, X)
    mean, std = np.nanmean(C, axis=0), np.nanstd(C, axis=0)
    keep = std > 1e-9
    Z = _standard(C, mean, std, keep)
    return {"kind": kind, "mean": mean.tolist(), "std": std.tolist(), "keep": keep.tolist(), "beta": fit_logistic(Z, y).tolist()}


def _standard(C: np.ndarray, mean: np.ndarray, std: np.ndarray, keep: np.ndarray) -> np.ndarray:
    Z = (C[:, keep] - mean[keep]) / std[keep]
    Z = np.clip(np.nan_to_num(Z, nan=0.0, posinf=0.0, neginf=0.0), -6, 6)
    return np.column_stack([np.ones(len(Z)), Z])


def bin_edges(X: np.ndarray, bins: int = BINS) -> list[list[float]]:
    edges = []
    q = np.linspace(0, 100, bins + 1)[1:-1]
    for j in range(X.shape[1]):
        col = X[:, j]
        col = col[np.isfinite(col)]
        edges.append(np.unique(np.percentile(col, q)).tolist() if len(col) else [])
    return edges


def to_bins(X: np.ndarray, edges: list[list[float]], bins: int = BINS) -> np.ndarray:
    """uint8 bins; a missing value takes the last bin, so a split can send it on its own side."""
    B = np.zeros(X.shape, dtype=np.uint8)
    for j, cut in enumerate(edges):
        col = X[:, j]
        B[:, j] = np.where(np.isfinite(col), np.searchsorted(np.asarray(cut), col, side="right"), bins)
    return B


def fit_boost(X: np.ndarray, y: np.ndarray, rounds: int, depth: int, *, rate: float = LEARNING_RATE, subsample: float = SUBSAMPLE, min_leaf: int = MIN_LEAF,
              l2: float = L2, bins: int = BINS, seed: int = 3207) -> dict[str, Any]:
    """Gradient boosting on histograms, log-loss. Each tree: complete to ``depth``, level by level. A split: bin <= cut goes left."""
    edges = bin_edges(X, bins)
    B = to_bins(X, edges, bins)
    y = np.asarray(y, dtype=np.float64)
    n, p = B.shape
    rng = np.random.default_rng(seed)
    start = float(logit(np.array([y.mean()]))[0])
    score = np.full(n, start)
    width = bins + 1
    trees = []
    for _ in range(rounds):
        prob = sigmoid(score)
        grad, hess = y - prob, np.maximum(prob * (1 - prob), 1e-6)
        rows = rng.random(n) < subsample
        node = np.zeros(n, dtype=np.int32)
        features, cuts = [], []
        for level in range(depth):
            count = 1 << level
            pick_f, pick_c = np.full(count, -1, dtype=np.int32), np.zeros(count, dtype=np.int32)
            best = np.zeros(count)
            ids = node[rows]
            g, h = grad[rows], hess[rows]
            B_rows = B[rows]
            g_node = np.bincount(ids, g, minlength=count)
            h_node = np.bincount(ids, h, minlength=count)
            c_node = np.bincount(ids, minlength=count)
            parent = g_node * g_node / (h_node + l2)
            for j in range(p):
                key = ids * width + B_rows[:, j]
                g_hist = np.bincount(key, g, minlength=count * width).reshape(count, width).cumsum(axis=1)
                h_hist = np.bincount(key, h, minlength=count * width).reshape(count, width).cumsum(axis=1)
                c_hist = np.bincount(key, minlength=count * width).reshape(count, width).cumsum(axis=1)
                gain = (g_hist[:, :-1] ** 2 / (h_hist[:, :-1] + l2)
                        + (g_node[:, None] - g_hist[:, :-1]) ** 2 / (h_node[:, None] - h_hist[:, :-1] + l2) - parent[:, None])
                gain[(c_hist[:, :-1] < min_leaf) | (c_node[:, None] - c_hist[:, :-1] < min_leaf)] = 0.0
                at = gain.argmax(axis=1)
                top = gain[np.arange(count), at]
                better = top > best
                best[better], pick_f[better], pick_c[better] = top[better], j, at[better]
            features.append(pick_f.tolist())
            cuts.append(pick_c.tolist())
            node = _descend(node, B, pick_f, pick_c)
        leaves = 1 << depth
        ids = node[rows]
        g_leaf = np.bincount(ids, grad[rows], minlength=leaves)
        h_leaf = np.bincount(ids, hess[rows], minlength=leaves)
        values = rate * g_leaf / (h_leaf + l2)
        score += values[node]
        trees.append({"f": features, "c": cuts, "v": values.tolist()})
    return {"kind": "boost", "start": start, "edges": edges, "bins": bins, "trees": trees, "depth": depth}


def _descend(node: np.ndarray, B: np.ndarray, feature: np.ndarray, cut: np.ndarray) -> np.ndarray:
    f = feature[node]
    has = f >= 0
    go_right = np.zeros(len(node), dtype=np.int32)
    rows = np.flatnonzero(has)
    go_right[rows] = B[rows, f[rows]] > cut[node[rows]]
    return node * 2 + go_right


def raw_score(model: dict[str, Any], X: np.ndarray) -> np.ndarray:
    if model["kind"] == "boost":
        B = to_bins(np.asarray(X, dtype=np.float64), model["edges"], model["bins"])
        score = np.full(len(B), model["start"])
        for tree in model["trees"]:
            node = np.zeros(len(B), dtype=np.int32)
            for f, c in zip(tree["f"], tree["c"]):
                node = _descend(node, B, np.array(f, dtype=np.int32), np.array(c, dtype=np.int32))
            score += np.array(tree["v"])[node]
        return score
    C = design_columns(model["kind"], X)
    return _standard(C, np.array(model["mean"]), np.array(model["std"]), np.array(model["keep"], dtype=bool)) @ np.array(model["beta"])


def fit_platt(score: np.ndarray, y: np.ndarray) -> list[float]:
    """Probability calibration on later data than the fit: intercept and slope on the score."""
    return fit_logistic(np.column_stack([np.ones(len(score)), score]), y, ridge=0.0).tolist()


def predict(model: dict[str, Any], X: np.ndarray) -> np.ndarray:
    a, b = model["platt"]
    return sigmoid(a + b * raw_score(model, X))


def fit_any(name: str, X: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    if name in BOOST:
        return fit_boost(X, y, BOOST[name]["rounds"], BOOST[name]["depth"])
    return fit_linear_model(name, X, y)


def fold_masks(meta: np.ndarray, year: int, usable: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fit up to Y-2, calibrate on Y-1, test on Y; the embargo keeps a multi-session outcome from crossing either boundary."""
    ords = meta[:, M["ord"]]
    cal_start = date(year - 1, 1, 1).toordinal()
    test_start = date(year, 1, 1).toordinal()
    fit = usable & (ords < cal_start - EMBARGO_DAYS)
    cal = usable & (ords >= cal_start) & (ords < test_start - EMBARGO_DAYS)
    test = usable & (meta[:, M["year"]] == year)
    return fit, cal, test


# ---- scores ----

def auc(y: np.ndarray, p: np.ndarray) -> float:
    return auc_on_ranks(y, tied_ranks(p))


def tied_ranks(p: np.ndarray) -> np.ndarray:
    _, inverse, counts = np.unique(p, return_inverse=True, return_counts=True)
    ends = np.cumsum(counts)
    return (ends - (counts - 1) / 2.0)[inverse]


def auc_on_ranks(y: np.ndarray, ranks: np.ndarray) -> float:
    positive = y > 0.5
    n1 = int(positive.sum())
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    return float((ranks[positive].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def log_loss_rows(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    q = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(q) + (1 - y) * np.log(1 - q))


def date_interval(values: np.ndarray, dates: np.ndarray, draws: int = 1000, seed: int = 3207, level: float = 0.90) -> tuple[float, float, float]:
    """Mean, with an interval from resampling whole dates: every name on one date moves together, so a date is the unit."""
    unique, inverse = np.unique(dates, return_inverse=True)
    sums, counts = np.bincount(inverse, values), np.bincount(inverse)
    rng = np.random.default_rng(seed)
    picks = rng.integers(len(unique), size=(draws, len(unique)))
    means = sums[picks].sum(axis=1) / counts[picks].sum(axis=1)
    tail = (1 - level) / 2 * 100
    return float(sums.sum() / counts.sum()), float(np.percentile(means, tail)), float(np.percentile(means, 100 - tail))


def calibration_table(y: np.ndarray, p: np.ndarray, bands: int = 10) -> list[dict[str, float]]:
    order = np.argsort(p, kind="stable")
    rows = []
    for part in np.array_split(order, bands):
        if len(part):
            rows.append({"n": int(len(part)), "said": float(p[part].mean()) * 100, "was": float(y[part].mean()) * 100})
    return rows


def calibration_gap(table: list[dict[str, float]]) -> float:
    return float(np.mean([abs(r["said"] - r["was"]) for r in table])) if table else float("nan")


def shuffled_labels(y: np.ndarray, dates: np.ndarray, slots: np.ndarray | None, rng: np.random.Generator) -> np.ndarray:
    """The luck test: whole days' outcomes read from another day. With ``slots``, within the same clock slot, so what time alone explains
    stays and only what the model adds beyond it is broken."""
    out = np.full(len(y), np.nan)
    groups = [np.arange(len(y))] if slots is None else [np.flatnonzero(slots == s) for s in np.unique(slots)]
    for rows in groups:
        order = rows[np.argsort(dates[rows], kind="stable")]
        unique, first, counts = np.unique(dates[order], return_index=True, return_counts=True)
        moved = rng.permutation(len(unique))
        for k in range(len(unique)):
            to = order[first[k]:first[k] + counts[k]]
            source = order[first[moved[k]]:first[moved[k]] + counts[moved[k]]]
            out[to] = y[source[np.arange(len(to)) % len(source)]]
    return out


def clearly_beats(s: dict[str, Any]) -> tuple[bool, list[str]]:
    """The seven tests of the module docstring, on one lane, target and model. Returns the verdict and each failed test in words."""
    fails = []
    if not (s["ll_gain_low"] > 0 and min(s["ll_gain_by_year"].values()) > 0):
        fails.append("log-loss not better than the base rate in every year with its interval above zero")
    if not (s["auc"] >= 0.55 and s["auc"] > s["luck_p95"]):
        fails.append("AUC under 0.55 or inside the luck test")
    if not (s["top_decile"] >= s["base"] + 5 and s["bottom_decile"] <= s["base"] - 5):
        fails.append("deciles not 5 points either side of the base rate")
    if not s["calibration_gap"] <= 2.0:
        fails.append("calibration gap over 2 points")
    if not min(s["auc_by_regime"].values()) > 0.5:
        fails.append("no skill in one of the regimes")
    if not s["ll_gain_vs_geometry_low"] > 0:
        fails.append("no better than time left and distance alone")
    if s.get("live_ll_gain_high") is None or not s["live_ll_gain_high"] > 0:
        fails.append("worse than the base rate on the live points")
    return not fails, fails


# ---- steps ----

_MARKET: Market | None = None
_PRICING: dict[str, Any] = {}


def _pricing(name: str) -> Any:
    from backtest.tools.owner_method_study import Pricing
    import option_charges as oc
    if name not in _PRICING:
        _PRICING[name] = Pricing(_root(name), {}, 0.0, oc.backtest_costs(oc.load_costs()), oc.load_friction(), 1)
    return _PRICING[name]


def _root(name: str) -> str:
    return {"NIFTY_50": "NIFTY", "NIFTY_BANK": "BANKNIFTY", "NIFTY_FIN_SERVICE": "FINNIFTY", "NIFTY_MID_SELECT": "MIDCPNIFTY", "NIFTY_NEXT_50": "NIFTYNXT50"}.get(name, name)


def _index_names() -> list[str]:
    return ["NIFTY_50", "NIFTY_BANK", "NIFTY_FIN_SERVICE", "NIFTY_MID_SELECT", "NIFTY_NEXT_50"]


def _build_one(arg: tuple[int, str, str, str]) -> tuple[str, int]:
    symbol_id, name, data, work = arg
    target = Path(work) / "symbols" / f"{name}.npz"
    if target.exists():
        return name, -1
    bars = load_development(Path(data), name)
    if bars is None or len(bars.t) < 500:
        return name, 0
    rows = symbol_rows(symbol_id, name, bars, _MARKET, _pricing(name), float(option_facts.load_config()["model"]["risk_free_rate"]), 3207 + symbol_id * 1009)
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, **rows)
    os.replace(temp, target)
    return name, len(rows["touch_X"])


def run_build(data: Path, work: Path, cpus: int, log: StepLog) -> None:
    global _MARKET
    (work / "symbols").mkdir(parents=True, exist_ok=True)
    nifty = load_development(data, "NIFTY_50")
    if nifty is None:
        raise SystemExit("no NIFTY_50 bars")
    _MARKET = market_of(nifty)
    indices = _index_names()
    stocks = sorted(s for s in os.listdir(data / "minute") if s not in indices and (data / "5minute" / s).is_dir())
    names = [(k, n) for k, n in enumerate(indices)] + [(k + 10, n) for k, n in enumerate(stocks)]
    (work / "symbols.json").write_text(json.dumps(names), encoding="utf-8")
    _pricing("NIFTY_50")   # the imports happen once, before the fork
    log.total = len(names)
    run_items(log, _build_one, [(i, n, str(data), str(work)) for i, n in names], cpus)
    merge(work, indices)


def merge(work: Path, indices: list[str]) -> None:
    lanes: dict[str, dict[str, list[np.ndarray]]] = {}
    seen = {"index": 0, "stock": 0}
    for path in sorted((work / "symbols").glob("*.npz")):
        lane = "index" if path.stem in indices else "stock"
        with np.load(path) as body:
            for key in body.files:
                if key == "touches_seen":
                    seen[lane] += int(body[key][0])
                else:
                    lanes.setdefault(f"{lane}_{key}", {}).setdefault("rows", []).append(body[key])
    for key, value in lanes.items():
        np.save(work / f"{key}.npy", np.vstack(value["rows"]))
    (work / "touches_seen.json").write_text(json.dumps(seen), encoding="utf-8")


def lane_arrays(work: Path, lane: str, sample: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return tuple(np.load(work / f"{lane}_{sample}_{p}.npy", mmap_mode="r") for p in "XYM")


def usable_rows(y_all: np.ndarray, target: str) -> np.ndarray:
    return np.isfinite(y_all[:, Y[target]]) & (np.nan_to_num(y_all[:, Y["bad"]]) == 0)


def fit_fold(arg: tuple[str, str, str, str, int, int, str]) -> str:
    """One model on one fold. ``seed`` 0 = the real labels; otherwise labels shuffled by day, in training and test alike: the whole pipeline's luck."""
    lane, sample, target, name, year, seed, work_text = arg
    work = Path(work_text)
    key = f"{lane}-{sample}-{target}-{name}-{year}-{seed}"
    path = work / "oos" / f"{key}.npz"
    if path.exists():
        return key
    X, Yall, meta = lane_arrays(work, lane, sample)
    usable = usable_rows(Yall, target)
    y = np.array(Yall[:, Y[target]], dtype=np.float64)
    if seed:
        rows = np.flatnonzero(usable)
        y[rows] = shuffled_labels(y[rows], np.asarray(meta[rows, M["ord"]]), None, np.random.default_rng(seed + year))
    fit, cal, test = fold_masks(np.asarray(meta), year, usable)
    if fit.sum() < 500 or cal.sum() < 200 or test.sum() == 0:
        np.savez(path, rows=np.zeros(0, dtype=np.int64), p=np.zeros(0), base=np.zeros(1))
        return key
    model = fit_any(name, np.asarray(X[fit], dtype=np.float64), y[fit])
    model["platt"] = fit_platt(raw_score(model, np.asarray(X[cal], dtype=np.float64)), y[cal])
    base = float(y[fit | cal].mean())
    rows = np.flatnonzero(test)
    p = predict(model, np.asarray(X[rows], dtype=np.float64))
    temp = path.with_suffix(".tmp.npz")
    np.savez(temp, rows=rows, p=p.astype(np.float32), base=np.array([base]))
    os.replace(temp, path)
    if year == TEST_YEARS[-1] and not seed and sample == "touch":
        model.update(base=base, target=target, lane=lane, fitted_through=f"{year - 2}-12-26", calibrated_on=str(year - 1), features=list(FEATURES))
        (work / "final" / f"{lane}-{target}-{name}.json").write_text(json.dumps(model), encoding="utf-8")
    return key


def run_fit(work: Path, cpus: int, log: StepLog) -> None:
    (work / "oos").mkdir(exist_ok=True)
    (work / "final").mkdir(exist_ok=True)
    tasks = []
    for lane in LANES:
        for target in TARGETS:
            for name in CONTROLS + MODELS:
                tasks += [(lane, "touch", target, name, year, 0, str(work)) for year in TEST_YEARS]
        for name in CONTROLS + MODELS:   # the same pipeline at random times: is a touch special?
            tasks += [(lane, "random", "held_day", name, year, 0, str(work)) for year in TEST_YEARS]
        for name, count in PIPELINE_SHUFFLES.items():
            for seed in range(1, count + 1):
                tasks += [(lane, "touch", "held_day", name, year, seed, str(work)) for year in TEST_YEARS]
    log.total = len(tasks)
    run_items(log, fit_fold, tasks, cpus)


# ---- live trigger points ----

def _live_frame(rows: list, minutes: int, end: datetime) -> tuple[Bars, list[rule.Candle]]:
    candles = rule.closed_candles(rows, minutes, end, shared.session.load())
    t = np.array([c.at.astimezone(IST).date().toordinal() * 1440 + c.at.astimezone(IST).hour * 60 + c.at.astimezone(IST).minute for c in candles], dtype=np.int64)
    return Bars(t, *(np.array([getattr(c, k) for c in candles], dtype=np.float64) for k in ("open", "high", "low", "close", "volume"))), candles


def _day_table_of(data: Path, name: str, before: date) -> DayTable | None:
    """Closed day candles before the live window, only as the trailing facts (year extreme, daily and weekly trend). No outcome is read from them."""
    rows = []
    for year in range(before.year - 2, before.year + 1):
        path = data / "day" / name / f"{year}.json.gz"
        if path.exists():
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                rows += json.load(fh)["candles"]
    if not rows:
        return None
    rows = sorted({_stamp(r[0])[0].toordinal(): r for r in rows}.items())
    days = np.array([d for d, _ in rows], dtype=np.int64)
    return day_table(days, *(np.array([r[k] for _, r in rows], dtype=np.float64) for k in (2, 3, 4)))


def live_point_row(point: dict[str, Any], frame: dict[str, np.ndarray], bars: Bars, partial: tuple[float, float] | None, table: DayTable, market: Market, session_open: float) -> np.ndarray:
    """One live trigger as facts: the last closed candle's line and ATR (rule.trigger's), the price at that minute, the reach of the forming
    candle so far, volume of closed candles only. Mirrors ``symbol_rows`` at the moment the live read starts."""
    k, sign = int(point["index"]), int(point["direction"])
    at = datetime.fromisoformat(point["at"]).astimezone(IST)
    price = float(point["price"])
    reach = partial if partial is not None else (float(bars.l[k]), float(bars.h[k]))
    minute_end = at.hour * 60.0 + at.minute
    one = lambda v: np.array([v], dtype=np.float64)
    ord_ = np.array([at.date().toordinal()], dtype=np.int64)
    day = day_facts(table, ord_, one(session_open), one(price), sign)
    nifty_open = at.date().toordinal() * 1440 + (at.hour * 60 + at.minute) - 5
    nifty = market_facts(market, np.array([nifty_open]), sign)
    return assemble(sign=sign, line=one(float(point["line"])), atr=one(float(point["atr"])), reach=one(reach[0] if sign > 0 else reach[1]), price=one(price),
                    minute_end=one(minute_end), vol_recent=one(bars.v[max(k - 2, 0):k + 1].mean()), vol_prior=one(bars.v[max(k - 12, 0):max(k - 2, 0)].mean() if k >= 12 else float("nan")),
                    age=one(float((frame["age_up"] if sign > 0 else frame["age_down"])[k])), e20=one(frame["e20"][k]), e50=one(frame["e50"][k]),
                    e20_before=one(frame["e20"][max(k - 5, 0)]), rsi=one(frame["rsi"][k]), day=day, market=nifty)[0]


def _load_minutes(folder: Path, name: str) -> list:
    path = folder / f"{name}.json"
    if not path.exists():
        return []
    body = json.loads(path.read_text(encoding="utf-8"))
    return [_Minute(datetime.strptime(r[0], "%Y-%m-%dT%H:%M:%S%z"), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5] or 0)) for r in body.get("candles") or []]


class _Minute(NamedTuple):
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def premium_outcome(point: dict[str, Any], options: Path, level_break: datetime | None, session_end: datetime | None, spot_in: float, spot_out: float | None, vol: float, rate: float) -> tuple[str, float]:
    """Net % of the premium from the read to the first 5-minute close past the level or the session's last bar: REAL from stored minute
    bars of this contract, else MODELLED (labelled), else unavailable."""
    if session_end is None or spot_out is None:
        return "NONE", float("nan")
    leaving = level_break or session_end
    at_in = datetime.fromisoformat(point["at"])
    kind = point.get("option_type")
    pricing = _pricing(_index_name_for(point))
    path = options / f"{point.get('tradingsymbol')}.json"
    if kind in ("CE", "PE") and point.get("kind") == "OPTION" and point.get("side") == "BUY" and path.exists():
        rows = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
        bars = [(datetime.strptime(r[0], "%Y-%m-%dT%H:%M:%S%z"), float(r[4])) for r in rows]
        before = [c for when, c in bars if when + timedelta(minutes=1) <= at_in and when.date() == at_in.astimezone(IST).date()]
        after = [c for when, c in bars if when + timedelta(minutes=1) <= leaving and when.date() == at_in.astimezone(IST).date()]
        strike = float(point.get("strike") or 0)
        lot = int(float(point.get("lot_size") or 1))
        if before and after and strike:
            got = pricing.net(before[-1], after[-1], at_in.astimezone(IST).date(), at_in, leaving, strike, spot_in, spot_out, kind, lot)
            if got is not None:
                return "REAL", float(got[0])
    sign = int(point["direction"])
    held = (leaving - at_in).total_seconds() / 60.0
    return "MODELLED", modelled_net(pricing, sign, spot_in, spot_out, held, vol, at_in.astimezone(IST).date(), at_in, leaving, rate)[0]


def _index_name_for(point: dict[str, Any]) -> str:
    return str(index_spot_name(point["underlying"]) or point["underlying"]).replace(" ", "_")


def run_live(data: Path, work: Path, points_path: Path, minutes: Path, log: StepLog) -> None:
    points = [json.loads(line) for line in points_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    log.total = len(points)
    closed_through = max(datetime.fromisoformat(p["at"]) for p in points).astimezone(IST).date()
    end = datetime.combine(closed_through + timedelta(days=1), datetime.min.time(), IST)
    rate = float(option_facts.load_config()["model"]["risk_free_rate"])
    frames: dict[tuple[str, str], tuple[Bars, dict, list]] = {}
    minutes_of: dict[str, list] = {}
    tables: dict[str, DayTable | None] = {}
    nifty_rows = _load_minutes(minutes, "NIFTY_50")
    nifty_bars, _ = _live_frame(nifty_rows, 5, end)
    nifty_table = _day_table_of(data, "NIFTY_50", closed_through)
    nifty_frame = frame_context(nifty_bars)
    nifty_days = nifty_bars.t // 1440
    uniq, first = np.unique(nifty_days, return_index=True)
    market = Market(nifty_bars.t, nifty_bars.c, nifty_frame["e20"], nifty_frame["atr"], nifty_frame["up"], nifty_frame["down"], nifty_bars.o[first][np.searchsorted(uniq, nifty_days)], nifty_table)
    X, y, info = [], [], []
    for point in points:
        log.done()
        name = _index_name_for(point)
        if name not in minutes_of:
            minutes_of[name] = _load_minutes(minutes, name)
            tables[name] = _day_table_of(data, name, closed_through)
        rows, table = minutes_of[name], tables[name]
        if not rows or table is None:
            info.append({"skip": "no bars", "name": name})
            continue
        for tf, m in rule.TIMEFRAME_MINUTES.items():
            if (name, tf) not in frames:
                bars, candles = _live_frame(rows, m, end)
                frames[(name, tf)] = (bars, frame_context(bars), candles)
        bars, frame, candles = frames[(name, point["timeframe"])]
        k = int(point["index"])
        at = datetime.fromisoformat(point["at"])
        closed_at = candles[k].at + timedelta(minutes=rule.TIMEFRAME_MINUTES[point["timeframe"]])
        forming = [r for r in rows if closed_at <= r.open_time and r.open_time + timedelta(minutes=1) <= at]
        partial = (min(r.low for r in forming), max(r.high for r in forming)) if forming else None
        day_rows = [r for r in rows if r.open_time.astimezone(IST).date() == at.astimezone(IST).date()]
        row = live_point_row(point, frame, bars, partial, table, market, day_rows[0].open if day_rows else float("nan"))
        five, five_candles = frames[(name, "5m")][0], frames[(name, "5m")][2]
        by_day: dict[date, list] = {}
        for c in five_candles:
            by_day.setdefault(c.at.astimezone(IST).date(), []).append(c)
        day0 = at.astimezone(IST).date()
        sessions = (day0, shared.session.next_session(day0), shared.session.next_session(shared.session.next_session(day0)))
        scored = rule.score({"trigger_at": at, "failure_level": float(point["failure_level"]), "direction": int(point["direction"])}, by_day, {}, sessions, closed_through)
        broke = next((c for c in by_day.get(day0, []) if c.at >= at and int(point["direction"]) * (c.close - float(point["failure_level"])) < 0), None)
        today_after = [c for c in by_day.get(day0, []) if c.at >= at]
        session_end = (today_after[-1].at + timedelta(minutes=5)) if today_after else None
        spot_out = broke.close if broke is not None else (today_after[-1].close if today_after else None)
        vol_prior = float(table.vol20[max(np.searchsorted(table.days, day0.toordinal()) - 1, 0)])
        basis, net = premium_outcome(point, data / "options_minute", (broke.at + timedelta(minutes=5)) if broke is not None else None, session_end, float(point["price"]), spot_out, vol_prior, rate)
        X.append(row)
        y.append([np.nan if scored[k2] is None else float(scored[k2]) for k2 in HOLD_TARGETS])
        info.append({"name": name, "lane": "index" if point["underlying"] in INDEX_SPOT_NAMES or name in _index_names() else "stock", "timeframe": point["timeframe"],
                     "date": day0.isoformat(), "ord": day0.toordinal(), "sampled": bool(point.get("sampled")), "premium_basis": basis, "premium_net": net, "direction": int(point["direction"]),
                     "candle": f"{name}|{point['timeframe']}|{k}"})
    used = [i for i in info if "skip" not in i]
    X_a, y_a = np.array(X, dtype=np.float64), np.array(y, dtype=np.float64)
    predictions: dict[str, list[float]] = {}
    for target in HOLD_TARGETS:
        for name in CONTROLS + MODELS:
            out = np.full(len(used), np.nan)
            for lane in LANES:
                path = work / "final" / f"{lane}-{target}-{name}.json"
                rows_lane = np.array([k for k, i in enumerate(used) if i["lane"] == lane], dtype=np.int64)
                if path.exists() and len(rows_lane):
                    out[rows_lane] = predict(json.loads(path.read_text(encoding="utf-8")), X_a[rows_lane])
            predictions[f"{target}|{name}"] = out.tolist()
    bases = {f"{lane}|{t}": json.loads((work / "final" / f"{lane}-{t}-logit.json").read_text(encoding="utf-8"))["base"] for lane in LANES for t in HOLD_TARGETS}
    body = {"points": len(points), "used": len(used), "skipped": [i for i in info if "skip" in i], "info": used, "y": np.where(np.isnan(y_a), None, y_a).tolist(),
            "predictions": {k: [None if math.isnan(v) else v for v in vals] for k, vals in predictions.items()}, "bases": bases,
            "facts": np.where(np.isnan(X_a), None, X_a).tolist()}
    (work / "live.json").write_text(json.dumps(body), encoding="utf-8")


# ---- report ----

def oos(work: Path, lane: str, sample: str, target: str, name: str, seed: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    rows, p, base = [], [], []
    for year in TEST_YEARS:
        path = work / "oos" / f"{lane}-{sample}-{target}-{name}-{year}-{seed}.npz"
        if not path.exists():
            return None
        with np.load(path) as body:
            rows.append(body["rows"])
            p.append(body["p"].astype(np.float64))
            base.append(np.full(len(body["rows"]), float(body["base"][0])))
    return np.concatenate(rows), np.concatenate(p), np.concatenate(base)


def decile_rates(y: np.ndarray, p: np.ndarray, years: np.ndarray) -> list[float]:
    """Hit rate by decile of the probability, ranked within each test year, so a year's level cannot pass as skill."""
    deciles = np.zeros(len(y), dtype=np.int64)
    for year in np.unique(years):
        rows = np.flatnonzero(years == year)
        deciles[rows] = np.minimum((tied_ranks(p[rows]) - 1) * 10 // len(rows), 9).astype(np.int64)
    return [float(y[deciles == d].mean()) * 100 if (deciles == d).any() else float("nan") for d in range(10)]


def luck_of(y: np.ndarray, p: np.ndarray, dates: np.ndarray, slots: np.ndarray | None, draws: int) -> dict[str, float]:
    ranks = tied_ranks(p)
    rng = np.random.default_rng(3207)
    got = []
    for _ in range(draws):
        moved = shuffled_labels(y, dates, slots, rng)
        ok = np.isfinite(moved)
        got.append(auc_on_ranks(moved[ok], tied_ranks(p[ok]) if not ok.all() else ranks))
    return {"typical": float(np.median(got)), "p95": float(np.percentile(got, 95)), "draws": draws}


def summarise(work: Path, lane: str, target: str, name: str, draws: int) -> dict[str, Any] | None:
    got = oos(work, lane, "touch", target, name)
    if got is None or not len(got[0]):
        return None
    rows, p, base = got
    _, Yall, meta = lane_arrays(work, lane, "touch")
    y = np.array(Yall[rows, Y[target]], dtype=np.float64)
    years, dates = np.asarray(meta[rows, M["year"]]), np.asarray(meta[rows, M["ord"]])
    gain = log_loss_rows(y, base) - log_loss_rows(y, p)
    mean, low, high = date_interval(gain, dates)
    table = calibration_table(y, p)
    deciles = decile_rates(y, p, years)
    out: dict[str, Any] = {
        "lane": lane, "target": target, "model": name, "n": int(len(y)), "dates": int(len(np.unique(dates))), "base": float(y.mean()) * 100, "base_predicted": float(base.mean()) * 100,
        "auc": auc(y, p), "ll_gain": mean, "ll_gain_low": low, "ll_gain_high": high,
        "ll_gain_by_year": {int(u): float(gain[years == u].mean()) for u in np.unique(years)}, "auc_by_year": {int(u): auc(y[years == u], p[years == u]) for u in np.unique(years)},
        "calibration": table, "calibration_gap": calibration_gap(table), "deciles": deciles, "top_decile": deciles[9], "bottom_decile": deciles[0],
        "brier": float(np.mean((p - y) ** 2)), "brier_base": float(np.mean((base - y) ** 2))}
    regimes = np.asarray(meta[rows, M["regime"]])
    out["auc_by_regime"] = {r: auc(y[regimes == v], p[regimes == v]) for r, v in (("up", 1), ("down", -1), ("sideways", 0))}
    out["regime_table"] = {r: {"n": int((regimes == v).sum()), "base": float(y[regimes == v].mean()) * 100, "auc": out["auc_by_regime"][r], "deciles": decile_rates(y[regimes == v], p[regimes == v], years[regimes == v])} for r, v in (("up", 1), ("down", -1), ("sideways", 0))}
    sides = np.asarray(meta[rows, M["side"]])
    out["auc_by_side"] = {("long" if s > 0 else "short"): auc(y[sides == s], p[sides == s]) for s in np.unique(sides)}
    geo = oos(work, lane, "touch", target, "geometry")
    if geo is not None and name != "geometry":
        gain_geo = log_loss_rows(y, geo[1]) - log_loss_rows(y, p)
        out["ll_gain_vs_geometry"], out["ll_gain_vs_geometry_low"], out["ll_gain_vs_geometry_high"] = date_interval(gain_geo, dates)
    else:
        out["ll_gain_vs_geometry"], out["ll_gain_vs_geometry_low"], out["ll_gain_vs_geometry_high"] = float("nan"), float("nan"), float("nan")
    luck = luck_of(y, p, dates, None, draws)
    slots = np.asarray(meta[rows, M["slot"]])
    out["luck_typical"], out["luck_p95"] = luck["typical"], luck["p95"]
    keep = luck_of(y, p, dates, slots, 20) if draws >= SHUFFLES else {"typical": float("nan"), "p95": float("nan")}   # slow: only where the rule reads it
    out["luck_same_clock_typical"], out["luck_same_clock_p95"] = keep["typical"], keep["p95"]
    premiums = {}
    for key in ("prem_day", "prem_two", "prem_day_stress", "ret_day_bp", "ret_two_bp"):
        values = np.array(Yall[rows, Y[key]], dtype=np.float64)
        premiums[key] = _by_decile(values, p, years)
    out["money"] = premiums
    return out


def _by_decile(values: np.ndarray, p: np.ndarray, years: np.ndarray) -> list[float]:
    deciles = np.zeros(len(p), dtype=np.int64)
    for year in np.unique(years):
        rows = np.flatnonzero(years == year)
        deciles[rows] = np.minimum((tied_ranks(p[rows]) - 1) * 10 // len(rows), 9).astype(np.int64)
    return [float(np.nanmean(values[deciles == d])) if np.isfinite(values[deciles == d]).any() else float("nan") for d in range(10)]


def live_summary(work: Path, target: str, name: str, lane: str | None = None, timeframe: str | None = None) -> dict[str, Any] | None:
    path = work / "live.json"
    if not path.exists():
        return None
    body = json.loads(path.read_text(encoding="utf-8"))
    y = np.array([r[HOLD_TARGETS.index(target)] if r[HOLD_TARGETS.index(target)] is not None else np.nan for r in body["y"]], dtype=np.float64)
    p = np.array([np.nan if v is None else v for v in body["predictions"][f"{target}|{name}"]], dtype=np.float64)
    info = body["info"]
    keep = np.isfinite(y) & np.isfinite(p) & np.array([(lane is None or i["lane"] == lane) and (timeframe is None or i["timeframe"] == timeframe) for i in info])
    if keep.sum() < 10:
        return {"n": int(keep.sum())}
    base = np.array([body["bases"][f"{i['lane']}|{target}"] for i in info], dtype=np.float64)
    dates = np.array([i["ord"] for i in info])
    gain = log_loss_rows(y[keep], base[keep]) - log_loss_rows(y[keep], p[keep])
    mean, low, high = date_interval(gain, dates[keep])
    order = np.argsort(p[keep])
    top, bottom = order[-max(1, len(order) // 5):], order[:max(1, len(order) // 5)]
    return {"n": int(keep.sum()), "dates": int(len(np.unique(dates[keep]))), "was": float(y[keep].mean()) * 100, "said": float(p[keep].mean()) * 100, "train_base": float(base[keep].mean()) * 100,
            "auc": auc(y[keep], p[keep]), "ll_gain": mean, "ll_gain_low": low, "ll_gain_high": high, "top_fifth": float(y[keep][top].mean()) * 100, "bottom_fifth": float(y[keep][bottom].mean()) * 100,
            "calibration": calibration_table(y[keep], p[keep], 5)}


def _fmt(v: float, digits: int = 1) -> str:
    return "n/a" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f"{v:.{digits}f}"


def tries_counted() -> int:
    """Every model, control and target run on real labels, per lane (the random-time runs and the live scoring included)."""
    real = (len(MODELS) + len(CONTROLS)) * len(TARGETS) * len(LANES)
    random_runs = (len(MODELS) + len(CONTROLS)) * len(LANES)
    return real + random_runs


def run_report(work: Path, out: Path, record: bool, log: StepLog, draws: int = SHUFFLES) -> dict[str, Any]:
    summaries: dict[str, Any] = {}
    log.total = len(LANES) * len(TARGETS) * (len(MODELS) + len(CONTROLS))
    for lane in LANES:
        for target in TARGETS:
            for name in MODELS + CONTROLS:
                got = summarise(work, lane, target, name, draws if name in MODELS and target in ("held_day", "held_second") else 20)
                if got is not None:
                    summaries[f"{lane}|{target}|{name}"] = got
                log.done()
    random_side: dict[str, Any] = {}
    for lane in LANES:
        for name in MODELS + CONTROLS:
            got = oos(work, lane, "random", "held_day", name)
            if got is None or not len(got[0]):
                continue
            rows, p, base = got
            _, Yall, meta = lane_arrays(work, lane, "random")
            y = np.array(Yall[rows, Y["held_day"]], dtype=np.float64)
            dates = np.asarray(meta[rows, M["ord"]])
            mean, low, high = date_interval(log_loss_rows(y, base) - log_loss_rows(y, p), dates)
            random_side[f"{lane}|{name}"] = {"n": int(len(y)), "base": float(y.mean()) * 100, "auc": auc(y, p), "ll_gain": mean, "ll_gain_low": low, "ll_gain_high": high}
    pipeline: dict[str, Any] = {}
    for lane in LANES:
        for name, count in PIPELINE_SHUFFLES.items():
            values = []
            for seed in range(1, count + 1):
                got = oos(work, lane, "touch", "held_day", name, seed)
                if got is None or not len(got[0]):
                    continue
                rows, p, _ = got
                _, Yall, meta = lane_arrays(work, lane, "touch")
                usable = usable_rows(Yall, "held_day")
                y_all = np.array(Yall[:, Y["held_day"]], dtype=np.float64)
                base_rows = np.flatnonzero(usable)
                aucs = []
                for year in TEST_YEARS:
                    y_all[base_rows] = shuffled_labels(np.array(Yall[base_rows, Y["held_day"]], dtype=np.float64), np.asarray(meta[base_rows, M["ord"]]), None, np.random.default_rng(seed + year))
                    pick = np.asarray(meta[rows, M["year"]]) == year
                    aucs.append(auc(y_all[rows[pick]], p[pick]))
                values.append(float(np.nanmean(aucs)))
            if values:
                pipeline[f"{lane}|{name}"] = {"runs": len(values), "typical": float(np.median(values)), "highest": float(np.max(values))}
    live: dict[str, Any] = {}
    for target in HOLD_TARGETS:
        for name in MODELS + CONTROLS:
            for lane in (None,) + LANES:
                got = live_summary(work, target, name, lane)
                if got is not None:
                    live[f"{target}|{name}|{lane or 'all'}"] = got
            for timeframe in rule.TIMEFRAME_MINUTES:
                got = live_summary(work, target, name, None, timeframe)
                if got is not None:
                    live[f"{target}|{name}|{timeframe}"] = got
    verdicts: dict[str, Any] = {}
    for key, s in summaries.items():
        lane, target, name = key.split("|")
        if target in ("held_day", "held_second") and name in MODELS:
            info = live.get(f"{target}|{name}|{lane}")
            s = {**s, "live_ll_gain_high": (info or {}).get("ll_gain_high")}
            passed, fails = clearly_beats(s)
            verdicts[key] = {"passed": passed, "fails": fails}
    report = {"summaries": summaries, "random": random_side, "pipeline_luck": pipeline, "live": live, "verdicts": verdicts, "tries": tries_counted(), "shuffles": draws}
    (work / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    if out is not None:
        out.write_text(text_of(report, work), encoding="utf-8")
    if record:
        from backtest import trial_ledger
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl",
                                  [{"ticket": TICKET, "study": "backtest.tools.pullback_model_bench", "exploratory": True, "evaluated_at": "2026-11-07", "combinations_tried": report["tries"], "shuffles": draws,
                                    "note": "plain numeric models on the facts at a 20 EMA touch, walk-forward by year on development sessions; no setting searched; any model promoted later carries this total; on top of the earlier totals"}])
    return report


def text_of(report: dict[str, Any], work: Path) -> str:
    lines = ["PULLBACK MODEL BENCH: raw tables. T-3207, research only. All option figures are MODELLED (module docstring), live figures say REAL or MODELLED.", ""]
    lines.append("Each row: test sessions 2019 to 28 Apr 2024, fit up to Y-2, calibrated on Y-1. AUC 0.5 = a coin. LL gain = log-loss below the base rate per row (higher is better), 90 % interval by date.")
    for key, s in report["summaries"].items():
        lines.append(f"{key}: n {s['n']} dates {s['dates']} hit {_fmt(s['base'])} % (base rate said {_fmt(s['base_predicted'])}) AUC {s['auc']:.3f} LL gain {s['ll_gain']:+.4f} [{s['ll_gain_low']:+.4f},{s['ll_gain_high']:+.4f}] "
                     f"vs geometry {_fmt(s['ll_gain_vs_geometry'], 4)} [{_fmt(s['ll_gain_vs_geometry_low'], 4)},{_fmt(s['ll_gain_vs_geometry_high'], 4)}] calibration gap {_fmt(s['calibration_gap'], 2)} pts")
        lines.append("   deciles low to high: " + " ".join(_fmt(v) for v in s["deciles"]))
        lines.append("   AUC by year: " + " ".join(f"{y}:{v:.3f}" for y, v in s["auc_by_year"].items()) + " | luck p95 " + f"{s['luck_p95']:.3f}" + " same-clock luck typical " + f"{s['luck_same_clock_typical']:.3f} p95 {s['luck_same_clock_p95']:.3f}")
        lines.append("   regimes: " + " ".join(f"{r} n {v['n']} hit {_fmt(v['base'])} AUC {v['auc']:.3f} low {_fmt(v['deciles'][0])} high {_fmt(v['deciles'][9])};" for r, v in s["regime_table"].items()))
        lines.append("   sides AUC: " + " ".join(f"{k} {v:.3f}" for k, v in s["auc_by_side"].items()))
        lines.append("   calibration said/was: " + " ".join(f"{_fmt(c['said'])}/{_fmt(c['was'])}" for c in s["calibration"]))
        lines.append("   net premium same day % MODELLED by decile: " + " ".join(_fmt(v) for v in s["money"]["prem_day"]))
        lines.append("   net premium 2 sessions % MODELLED by decile: " + " ".join(_fmt(v) for v in s["money"]["prem_two"]))
        lines.append("   underlying same day bp by decile: " + " ".join(_fmt(v, 2) for v in s["money"]["ret_day_bp"]))
    lines += ["", "RANDOM TIMES, same days, held_day:"]
    for key, s in report["random"].items():
        lines.append(f"{key}: n {s['n']} hit {_fmt(s['base'])} % AUC {s['auc']:.3f} LL gain {s['ll_gain']:+.4f} [{s['ll_gain_low']:+.4f},{s['ll_gain_high']:+.4f}]")
    lines += ["", "WHOLE PIPELINE ON LABELS SHUFFLED BY DAY, held_day:"]
    for key, s in report["pipeline_luck"].items():
        lines.append(f"{key}: runs {s['runs']} AUC typical {s['typical']:.3f} highest {s['highest']:.3f}")
    lines += ["", "LIVE TRIGGER POINTS (model fixed before reading them):"]
    for key, s in report["live"].items():
        if s.get("n", 0) >= 10:
            lines.append(f"{key}: n {s['n']} dates {s['dates']} held {_fmt(s['was'])} % model said {_fmt(s['said'])} train base {_fmt(s['train_base'])} AUC {_fmt(s['auc'], 3)} LL gain {s['ll_gain']:+.4f} [{s['ll_gain_low']:+.4f},{s['ll_gain_high']:+.4f}] top fifth {_fmt(s['top_fifth'])} bottom fifth {_fmt(s['bottom_fifth'])}")
    lines += ["", "VERDICTS against the rule fixed in the module docstring:"]
    for key, v in report["verdicts"].items():
        lines.append(f"{key}: {'PASSES' if v['passed'] else 'fails: ' + '; '.join(v['fails'])}")
    lines += ["", f"Tries counted: {report['tries']} (models and controls x targets x lanes, plus the random-time runs); no setting searched."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--fit", action="store_true")
    parser.add_argument("--live", type=Path)
    parser.add_argument("--minutes", type=Path)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--cpus", type=int, default=6)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    log = StepLog(args.log)
    steps = []
    if args.build:
        steps.append(("build", lambda: run_build(args.data, args.work, args.cpus, log)))
    if args.fit:
        steps.append(("fit", lambda: run_fit(args.work, args.cpus, log)))
    if args.live:
        steps.append(("live", lambda: run_live(args.data, args.work, args.live, args.minutes, log)))
    if args.report:
        steps.append(("report", lambda: run_report(args.work, args.out, args.record, log)))
    return run_steps(log, steps)


def run_steps(log: StepLog, steps: list[tuple[str, Any]]) -> int:
    """Each step under its limits. A step that stops or fails ends the run, with the reason in the log: later steps read its output."""
    for name, job in steps:
        limit, stall = STEP_LIMITS[name]
        try:
            with log.step(name, limit=limit, stall=stall):
                job()
        except (StepStopped, Exception):   # already written, traceback included, by the step
            return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
