"""T-3154 (owner 7 Nov 2026): does the owner's real method hold up: buy a trend already running, mostly late in the day, near the money,
and hold overnight or longer. RESEARCH ONLY, EXPLORATORY: nothing here changes a live rule, card or setting; no Kite; read-only on an
after-close copy. The S2 holdout and embargo are cut before any candle exists (``ema_cross_timeframes_study.development_bars``); nothing
spends a holdout. Trial accounting: one row in ``backtest/research_searches.jsonl``.

Layer B is the underlying's 5-minute history, two figures per trade, never mixed: UNDERLYING, the spot move in %, and MODELLED, a Black-Scholes
premium (``shared.contracts.option_facts.bs_price``) at the engine's MODELLED IV (``engine.modelled_iv``: VIX_PATH level per session, moving with
spot along the holding), so time decay, the gap and the IV change of the exit day are all in it; net of the measured friction table per side
and the dated charges. MODELLED figures are an UPPER BOUND (``backtest.model_bound``): the model flattered recorded premiums, so the
report also takes the benchmark's rupees off. The friction table is 16 sessions of one rising market, never a spread of an earlier year.

One entry a day per setup: the first candle close in the window where every condition holds; the fill is the next 5-minute bar's open.

Every outcome is held per day and clock slot, so a setup is a list of (day, slot), and a control or a shuffle reads the same table:
* random times on the same days; every day at the same clock regardless of trend (the market's drift);
* the luck test moves whole days: the outcome of (day, slot) is read from another day at that slot, so a filter constant across a day is
  broken too, which the within-session shuffle of ``setup_search`` could not do. Drift stays in the shuffled figures, so what is left is
  what the selection itself adds. A random time-shift (keeps runs of days together) is the harsher second reading.

    python -m backtest.tools.owner_method_study --data <copy> --work <dir> --build --symbols NIFTY_50,NIFTY_BANK
    python -m backtest.tools.owner_method_study --work <dir> --search --symbols NIFTY_50,NIFTY_BANK [--shuffles 200]
    python -m backtest.tools.owner_method_study --data <copy> --work <dir> --layer-a
    python -m backtest.tools.owner_method_study --data <copy> --work <dir> --plans --symbols NIFTY_50,NIFTY_BANK
    python -m backtest.tools.owner_method_study --work <dir> --report --out <json> --txt <txt> [--summary <txt>] [--record]

T-3165 (owner 7 Nov 2026): the owner's index rule. NIFTY and BANKNIFTY, calls when the closed day and closed week trends are both up, puts when both
down, otherwise nothing (``setup_evaluator.closed_day_week_trend``, the one rule live reads too); a weekly for a day, the true monthly for 2-3 days, a new
contract if the trend still agrees after the exit. Same sessions, model and friction as above; one position at a time per index:

    python -m backtest.tools.owner_method_study --data <copy> --work <dir> --index-rule --out <json> --txt <txt> [--existing <owner-method-test.json>] [--record] [--shuffles 200]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path

import numpy as np

import option_charges as oc
import shared.session
from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest import model_bound
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools.setup_search import SPLITS, line_view, wait_for_memory
from shared.contracts.kite_names import INDEX_SPOT_NAMES, is_index
from shared.contracts.option_facts import bs_price
from shared.contracts.strikes import atm_strike

TICKET = "T-3154"
IST = shared.session.IST
LABEL = ("EXPLORATORY, paper, not advice. Layer B: development sessions only, no holdout spent. MODELLED = Black-Scholes premium at the engine's IV, an UPPER BOUND, "
         "never a recorded price. UNDERLYING = spot move, never option profit. Friction: measured table, 16 sessions of one rising market, not a spread of any earlier year. "
         "Every period, age, window and horizon is a PARAMETER UNDER TEST.")
SLOT_MINUTES = 15
LATE_FROM = 255                                           # minutes after the open: the owner's late-day entries
SLOTS = tuple(range(SLOT_MINUTES, 361, SLOT_MINUTES))     # candle closes, minutes after the open, 09:30 to 15:15: every 15, 30, 45 and 60 minute close
HORIZONS = ("same_day", "next_open", "1", "2", "3", "5")  # sessions after the entry day; "1" = next session's close
HOLD_WORDS = {"same_day": "same day's close", "next_open": "next open", "1": "1 session", "2": "2 sessions", "3": "3 sessions", "5": "5 sessions"}
EXPIRIES = ("near", "far")                                # see expiry_choice
FAR_DAYS = 15
SIDES = ((1, "CE"), (-1, "PE"))
LINES = {"EMA9/20": ("EMA", 9, 20), "DEMA9/20": ("DEMA", 9, 20), "EMA20/50": ("EMA", 20, 50), "DEMA5/13": ("DEMA", 5, 13)}
TFS = (15, 30, 45, 60)
NO_CANDLE = -32768
N_SHUFFLES = 200
MIN_TRAIN, MIN_TEST, MIN_SPLITS = 100, 30, 3
MIN_ENTRY_PREMIUM = 1.0
AGES = (0, 5, 10, 20, 40, 80)
WINDOWS = {"any time": (0, 400), "09:45-11:30": (30, 135), "11:30-13:30": (135, 255), "13:30-15:30": (255, 375), "14:30-15:30": (315, 375)}
UP_YEAR, DOWN_YEAR = 8.0, -5.0     # % over the year held, for reporting only
UP_QUARTER, DOWN_QUARTER = 5.0, -5.0
INDEXES = ("NIFTY_50", "NIFTY_BANK", "NIFTY_FIN_SERVICE", "NIFTY_MID_SELECT", "NIFTY_NEXT_50")
SYMBOL_ROOT = {spot.replace(" ", "_"): name for name, spot in INDEX_SPOT_NAMES.items()}
PRESETS = {
    "P1": {"line": "DEMA9/20", "tf": 45, "rule": ("within", 20), "st": True, "rsi": None, "window": (255, 375), "words": "Index calls late in the day: 45 min, DEMA 9/20 crossed within 20 candles, both Supertrends, 13:30 to 15:30"},
    "P2": {"line": "DEMA9/20", "tf": 45, "rule": ("within", 20), "st": True, "rsi": 60.0, "window": (0, 400), "words": "Strong running trend: 45 min, DEMA 9/20 crossed within 20 candles, both Supertrends, RSI 60+"},
    "P3": {"line": "EMA9/20", "tf": 60, "rule": ("within", 20), "st": True, "rsi": None, "window": (0, 400), "words": "Owner's rule on a slower clock: 60 min, EMA 9/20 crossed within 20 candles, both Supertrends"},
    "R1": {"line": "EMA9/20", "tf": 60, "rule": ("running", 10), "st": True, "rsi": None, "window": (255, 375), "words": "Trend already running, no age limit: 60 min, EMA 9/20 on the trade's side for 10+ candles, both Supertrends, 13:30 to 15:30"},
}


# ------------------------------------------------------------------------------------------------- pure parts

def signed_age(fast: np.ndarray, slow: np.ndarray) -> np.ndarray:
    """Per candle: +(a + 1) when the fast average has been above the slow for a candles before this one, -(a + 1) below, 0 unknown or level.
    The array form of ``setup_evaluator.trend_age``: age = abs(value) - 1."""
    with np.errstate(invalid="ignore"):
        sign = np.sign(fast - slow)
    sign[np.isnan(sign)] = 0
    out = np.zeros(len(sign), dtype=np.int64)
    run = 0
    for i, s in enumerate(sign):
        run = (run + 1) if i and s != 0 and s == sign[i - 1] else (1 if s != 0 else 0)
        out[i] = run * int(s)
    return out


def slot_index(minutes_after_open: np.ndarray) -> np.ndarray:
    """The slot of a candle close, -1 when it closes off the grid or past the last slot."""
    good = (minutes_after_open % SLOT_MINUTES == 0) & (minutes_after_open >= SLOTS[0]) & (minutes_after_open <= SLOTS[-1])
    return np.where(good, minutes_after_open // SLOT_MINUTES - 1, -1)


def exit_of(day_index: int, horizon: str) -> tuple[int, str]:
    """(day index of the exit, "open" or "close")."""
    if horizon == "same_day":
        return day_index, "close"
    if horizon == "next_open":
        return day_index + 1, "open"
    return day_index + int(horizon), "close"


def hold_setting(horizon: str) -> dict:
    """The ``alert_filter`` hold block of a study horizon: the one meaning of each."""
    if horizon in ("same_day", "next_open"):
        return {"horizon": horizon}
    if horizon == "1":
        return {"horizon": "next_close"}
    return {"horizon": "sessions", "sessions": int(horizon)}


def side_mask(data: dict, cfg: dict, side: int) -> np.ndarray:
    """Days x slots: every condition of ``cfg`` holds on the candle closing at that slot, on ``side``."""
    age = data[f"age:{cfg['line']}:{cfg['tf']}"]
    run = age * side             # positive: on the side; NO_CANDLE stays apart below
    have = age != NO_CANDLE
    kind, value = cfg["rule"]
    with np.errstate(invalid="ignore"):
        mask = have & (run > 0) & ((run - 1 < value) if kind == "within" else (run - 1 >= value))
    if cfg.get("st"):
        mask &= data[f"st:{cfg['tf']}"] == side
    if cfg.get("rsi") is not None:
        rsi = data[f"rsi:{cfg['tf']}"]
        with np.errstate(invalid="ignore"):
            mask &= (rsi >= cfg["rsi"]) if side > 0 else (rsi <= 100.0 - cfg["rsi"])
    low, high = cfg["window"]
    offsets = np.array(SLOTS)
    mask[:, (offsets < low) | (offsets > high)] = False
    return mask


def picks(data: dict, cfg: dict, side: int) -> tuple[np.ndarray, np.ndarray]:
    """(day index, slot index) of one entry a day: the first slot where every condition holds."""
    mask = side_mask(data, cfg, side)
    days = np.nonzero(mask.any(axis=1))[0]
    return days, mask[days].argmax(axis=1)


def day_perms(n: int, count: int, seed: int) -> np.ndarray:
    """``count`` permutations of the days: the luck test's map from a day to the day whose outcomes it reads."""
    rng = np.random.default_rng(seed)
    return np.array([rng.permutation(n) for _ in range(count)], dtype=np.int32)


def day_shifts(n: int, count: int, seed: int) -> np.ndarray:
    """``count`` random circular shifts of the days: keeps runs of days together, so a trend's clustering survives (the harsher reading)."""
    rng = np.random.default_rng(seed)
    offsets = rng.integers(max(20, n // 50), n - max(20, n // 50), count) if n > 100 else rng.integers(1, max(n, 2), count)
    return np.array([(np.arange(n) + k) % n for k in offsets], dtype=np.int32)


def luck_means(y: np.ndarray, days: np.ndarray, slots: np.ndarray, maps: np.ndarray) -> np.ndarray:
    """The mean of ``y`` over the picks when each day reads another day's outcome at the same slot, one figure per map."""
    values = y[maps[:, days], slots]
    return np.nanmean(values, axis=1) if values.size else np.full(len(maps), np.nan)


def walk_scores(sums: np.ndarray, counts: np.ndarray, years: np.ndarray, splits=SPLITS, min_train=MIN_TRAIN, min_test=MIN_TEST, min_splits=MIN_SPLITS) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(score, trades, splits chosen) per row of ``sums`` / ``counts`` (rows x years). Chosen on the earlier years when net above zero on enough trades,
    scored on the next years; NaN unless chosen in ``min_splits`` splits."""
    oos_sum, oos_n, chosen = np.zeros(len(sums)), np.zeros(len(sums)), np.zeros(len(sums), dtype=int)
    for train, test in splits:
        tr, te = np.isin(years, train), np.isin(years, test)
        tn, ts, xn, xs = counts[:, tr].sum(1), sums[:, tr].sum(1), counts[:, te].sum(1), sums[:, te].sum(1)
        pick = (tn >= min_train) & (xn >= min_test) & (ts > 0)
        oos_sum += np.where(pick, xs, 0.0)
        oos_n += np.where(pick, xn, 0.0)
        chosen += pick
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(chosen >= min_splits, oos_sum / np.maximum(oos_n, 1), np.nan), oos_n, chosen


def block_ci(y: np.ndarray, day: np.ndarray, block: int = 20, draws: int = 500, seed: int = 3154) -> list[float] | None:
    """95 % interval of the mean, resampling runs of ``block`` trades in order: overlapping holds and trending markets are not independent."""
    n = len(y)
    if n < 2 * block:
        return None
    order = np.argsort(day, kind="stable")
    ys = y[order]
    rng = np.random.default_rng(seed)
    count = int(np.ceil(n / block))
    starts = rng.integers(0, n - block + 1, (draws, count))
    means = np.array([np.concatenate([ys[s:s + block] for s in row])[:n].mean() for row in starts])
    return [round(float(np.quantile(means, 0.025)), 2), round(float(np.quantile(means, 0.975)), 2)]


def not_overlapping(days: np.ndarray, horizon: str) -> np.ndarray:
    """Indices of the picks one position at a time: the next entry only after the last exit's day."""
    keep, free = [], -1
    for i, d in enumerate(days):
        if d > free or (d == free and horizon == "same_day"):
            keep.append(i)
            free = exit_of(int(d), horizon)[0]
    return np.array(keep, dtype=np.int64)


def drawdown(y: np.ndarray) -> dict:
    """Same money in each trade, in order: the worst fall of the running total, in % of the money of ONE trade; longest run of losses."""
    if not len(y):
        return {"worst_fall": None, "longest_losing_run": 0, "total": 0}
    total = np.cumsum(y)
    peak = np.maximum.accumulate(np.concatenate(([0.0], total)))[1:]
    run = best = 0
    for v in y:
        run = run + 1 if v <= 0 else 0
        best = max(best, run)
    return {"worst_fall": round(float((total - peak).min()), 1), "longest_losing_run": best, "total": round(float(total[-1]), 1)}


def year_labels(years_return: dict[int, float]) -> dict[int, str]:
    return {y: "up" if r >= UP_YEAR else "down" if r <= DOWN_YEAR else "sideways" for y, r in years_return.items()}


# ------------------------------------------------------------------------------------------------- pricing

def root_expiry_at(expiry: date, root: str) -> datetime:
    """T-3597: the expiry instant (IST) of ``root``'s option: the index or the stock option one (shared.session)."""
    return shared.session.option_expiry_at(expiry, index=is_index(root)).astimezone(IST)


@dataclass
class Pricing:
    """What pricing one symbol's option needs."""
    root: str
    model: dict
    rate: float
    costs: dict
    table: dict
    lot: int

    def __post_init__(self) -> None:
        self._side: dict = {}
        self._schedule: dict = {}
        self.excess = oc.execution_excess_pct(True, self.table)   # T-3369: the one reader of the measured excess

    def expiry_at(self, expiry: date) -> datetime:
        """This symbol's option expiry instant (``root_expiry_at``, T-3597)."""
        return root_expiry_at(expiry, self.root)

    def side_cost(self, premium: float, at: datetime, strike: float, spot: float, kind: str) -> tuple[float, float] | None:
        """(mean, p90) % of premium one side pays, from the measured table."""
        key = (oc.premium_band(premium, self.table), oc.time_band(at, self.table), oc.moneyness_band(kind, strike, spot))
        if key not in self._side:
            cell = oc.friction_for(self.root, premium, at, key[2], self.table)
            self._side[key] = (cell["pct"], cell["p90"]) if cell else None
        return self._side[key]

    def schedule(self, day: date) -> dict:
        if day not in self._schedule:
            self._schedule[day] = oc.schedule_for(self.costs, day)[0]
        return self._schedule[day]

    def net(self, entry: float, exit_price: float, day: date, at_in: datetime, at_out: datetime, strike: float, spot_in: float, spot_out: float, kind: str, lot: int) -> tuple[float, float, float, float] | None:
        """(net % of the money in, net rupees a lot, money in, stressed net %). Long premium, friction on both sides, dated charges."""
        side_in, side_out = self.side_cost(entry, at_in, strike, spot_in, kind), self.side_cost(max(exit_price, 0.05), at_out, strike, spot_out, kind)
        if side_in is None or side_out is None:
            return None
        paid, got = entry * (1 + side_in[0] / 100), exit_price * (1 - side_out[0] / 100)
        charges = oc.round_trip(paid, got, lot, self.schedule(day), symbol=self.root)
        if charges is None:
            return None
        money = paid * lot
        rupees = (got - paid) * lot - charges
        extra = entry * (side_in[1] - side_in[0] + self.excess) / 100 + exit_price * (side_out[1] - side_out[0] + self.excess) / 100
        return rupees / money * 100, rupees, money, (rupees - extra * lot) / money * 100


def sigma_at(iv, spot: float) -> float:
    return iv(spot) if callable(iv) else iv


def years_between(expiry_at: datetime, at: datetime) -> float:
    return max((expiry_at - at).total_seconds() / (365 * 86400), 1e-6)


def expiry_choice(expiries: list[date], day: date, exit_day: date, which: str) -> date | None:
    """near: the first expiry on or after the exit day and after the entry day (no entry on the contract's last day: a premium that small makes
    % of premium meaningless, and it is not this method). far: the first at least FAR_DAYS after the entry day and on or after the exit day.
    monthly (T-3165): the last expiry of its calendar month, after the exit day."""
    if which == "monthly":
        last = {(e.year, e.month): e for e in sorted(expiries)}
        return next((e for e in sorted(last.values()) if e > exit_day), None)
    floor = max(exit_day, day + timedelta(days=1 if which == "near" else FAR_DAYS))
    return next((e for e in expiries if e >= floor), None)


@lru_cache(maxsize=None)
def session_minutes(day: date) -> int:
    """The session's length, from the session owner: its contracts' expiry moment is the close (T-3597: the index
    option instant, one session clock for every symbol of a study)."""
    return int((shared.session.option_expiry_at(day, index=True) - shared.session.fetch_start(day)).total_seconds() // 60)


def session_open_minute(day: str) -> int:
    start = at_clock(date.fromisoformat(day), 0)
    return start.hour * 60 + start.minute


def at_clock(day: date, minutes_after_open: int) -> datetime:
    return shared.session.fetch_start(day).astimezone(IST) + timedelta(minutes=minutes_after_open)


# ------------------------------------------------------------------------------------------------- building one symbol's tables

def signal_tables(bars: list, days: np.ndarray, open_minutes: np.ndarray, lines: dict, tfs: tuple) -> dict:
    """age:<line>:<tf>, st:<tf> and rsi:<tf>, days x slots, read on closed candles only. A slot with no candle closing is NO_CANDLE."""
    out: dict[str, np.ndarray] = {}
    positions = {int(d): i for i, d in enumerate(days)}
    opens = dict(zip((int(d) for d in days), (int(m) for m in open_minutes)))
    for tf in tfs:
        fr = ec.build_frame(bars, tf)
        d_idx = np.array([positions[int(d)] for d in fr.day])
        minute = ec.clock(fr.close_at) - np.array([opens[int(d)] for d in fr.day])
        slots = slot_index(minute)
        keep = slots >= 0
        st = np.full((len(days), len(SLOTS)), -9, dtype=np.int8)
        both = np.where((fr.st7 > 0) & (fr.st10 > 0), 1, np.where((fr.st7 < 0) & (fr.st10 < 0), -1, 0)).astype(np.int8)
        st[d_idx[keep], slots[keep]] = both[keep]
        rsi = np.full((len(days), len(SLOTS)), np.nan, dtype=np.float32)
        rsi[d_idx[keep], slots[keep]] = fr.rsi[keep]
        out[f"st:{tf}"], out[f"rsi:{tf}"] = st, rsi
        for name, (kind, fast, slow) in lines.items():
            view = line_view(fr, kind, fast, slow)
            age = np.full((len(days), len(SLOTS)), NO_CANDLE, dtype=np.int32)
            age[d_idx[keep], slots[keep]] = signed_age(view.fast, view.slow)[keep]
            out[f"age:{name}:{tf}"] = age
    return out


def entry_table(base: ec.Base, days: np.ndarray, open_minutes: np.ndarray) -> np.ndarray:
    """Days x slots: the open of the first 5-minute bar at or after each candle close, same session; NaN when none."""
    out = np.full((len(days), len(SLOTS)), np.nan)
    for i, (d, minute) in enumerate(zip(days, open_minutes)):
        start = int(d) * 1440 - ec.IST_OFFSET_MINUTES + int(minute)
        at = np.searchsorted(base.ts, start + np.array(SLOTS), "left")
        good = at < len(base.ts)
        same = np.zeros(len(SLOTS), dtype=bool)
        same[good] = base.day[at[good]] == d
        out[i, same] = base.o[at[same]]
    return out


def outcome_tables(symbol_days: list[date], entry: np.ndarray, day_open: np.ndarray, day_close: np.ndarray, ivs: list, expiries: list[list[date]], steps: list, pricing: Pricing,
                   lot_of, slots: tuple = SLOTS) -> dict:
    """The UNDERLYING and MODELLED result of every (side, expiry, day, slot, horizon). No result where the horizon runs past the sessions held."""
    D, S, H = len(symbol_days), len(SLOTS), len(HORIZONS)
    wanted = [SLOTS.index(m) for m in slots]
    shape = (2, 2, D, S, H)
    net, rupees, money, stress = (np.full(shape, np.nan, dtype=np.float32) for _ in range(4))
    move = np.full((D, S, H), np.nan, dtype=np.float32)
    decay = np.full((2, 2, D, H), np.nan, dtype=np.float32)
    rate = pricing.rate
    late = SLOTS.index(255)
    for di, day in enumerate(symbol_days):
        iv = ivs[di]
        for si in wanted:
            spot = entry[di, si]
            if not np.isfinite(spot):
                continue
            at_in = at_clock(day, SLOTS[si])
            for hi, horizon in enumerate(HORIZONS):
                xi, kind = exit_of(di, horizon)
                if xi >= D:
                    continue
                out_spot = day_open[xi] if kind == "open" else day_close[xi]
                if not np.isfinite(out_spot):
                    continue
                move[di, si, hi] = (out_spot / spot - 1) * 100
                x_day = symbol_days[xi]
                at_out = at_clock(x_day, 0 if kind == "open" else session_minutes(x_day))
                if iv is None or ivs[xi] is None or steps[di] is None:
                    continue
                strike = atm_strike(float(spot), steps[di])
                sigma_in, sigma_out = sigma_at(iv, float(spot)), sigma_at(ivs[xi], float(out_spot))
                for ei, which in enumerate(EXPIRIES):
                    expiry = expiry_choice(expiries[di], day, x_day, which)
                    if expiry is None:
                        continue
                    expiry_at = pricing.expiry_at(expiry)
                    if at_out > expiry_at:
                        at_out_used = expiry_at
                    else:
                        at_out_used = at_out
                    t_in, t_out = years_between(expiry_at, at_in), years_between(expiry_at, at_out_used)
                    lot = lot_of(day, expiry)
                    for sd, (_, cp) in enumerate(SIDES):
                        p_in = bs_price(float(spot), strike, t_in, sigma_in, rate, cp)
                        if p_in < MIN_ENTRY_PREMIUM:
                            continue
                        p_out = bs_price(float(out_spot), strike, t_out, sigma_out, rate, cp)
                        got = pricing.net(p_in, p_out, day, at_in, at_out_used, strike, float(spot), float(out_spot), cp, lot)
                        if got is None:
                            continue
                        net[sd, ei, di, si, hi], rupees[sd, ei, di, si, hi], money[sd, ei, di, si, hi], stress[sd, ei, di, si, hi] = got
                        if si == late:
                            decay[sd, ei, di, hi] = (bs_price(float(spot), strike, t_out, sigma_in, rate, cp) / p_in - 1) * 100
    return {"net": net, "rupees": rupees, "money": money, "stress": stress, "move": move, "decay": decay}


def model_inputs(ctx, cache, root_name: str, group: int, symbol_days: list[date], daily: list, daily_days: list, day_open: np.ndarray) -> tuple:
    """Per session: the modelled IV, the expiries and the strike step, known before that session; and the pricing and dated lot of the root."""
    from bisect import bisect_left
    from backtest.core import engine
    catalogue = cache.contracts().get(root_name, [])
    current_lot = catalogue[0].lot_size if catalogue else 1
    ivs, expiries, steps = [], [], []
    for k, day in enumerate(symbol_days):
        before = daily[:bisect_left(daily_days, day)]
        member = True
        if group == 0:
            member = engine.fo_member(ctx, root_name, day)[0]
        found = engine.modelled_iv(before, *engine.iv_inputs(ctx, day), ctx.model) if member and before else None
        ivs.append(found[0] if found else None)
        expiries.append(engine.modelled_expiries(root_name, day, ctx.model) if member else [])
        steps.append(engine.strike_step(root_name, day, before[-1].close, float(day_open[k]), ctx.model)[0] if member and before else None)
    pricing = Pricing(root_name, ctx.model, ctx.rate, ctx.costs, oc.load_friction(), current_lot)
    lots = engine.model_lots(ctx.model)   # T-3607: the lot known that day, read once (this runs per day, slot and horizon)
    return ivs, expiries, steps, pricing, lambda day, expiry: engine.session_lot(root_name, day, expiry, ctx.model, current_lot, lots)[0]


def build_symbol(symbol: str, root_name: str, group: int, ctx, cache, windows: dict, target: Path, full: bool) -> None:
    """One symbol's tables to ``target``. ``full``: every line and slot; a stock keeps 45 and 60 minutes and their closes (labelled in the report)."""
    from backtest.core import engine
    bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
    if len(bars) < 2000:
        return
    base, facts = ec.build_base(bars), ec.build_days(bars)
    days = facts.days
    symbol_days = [ec.from_day(int(d)) for d in days]
    first = np.searchsorted(base.day, days, "left")
    last = np.append(first[1:], len(base.day)) - 1
    day_open, day_close = base.o[first], base.c[last]
    tfs, lines = (TFS, LINES) if full else ((45, 60), {k: LINES[k] for k in ("EMA9/20", "DEMA9/20")})
    slots = SLOTS if full else tuple(m for m in SLOTS if m % 45 == 0 or m % 60 == 0 or m == 255)
    tables = signal_tables(bars, days, facts.open_minute, lines, tfs)
    entry = entry_table(base, days, facts.open_minute)
    daily = cache.daily(symbol.replace("_", " ") if group == 0 else symbol)
    daily_days = [b.session for b in daily]
    ivs, expiries, steps, pricing, lot_of = model_inputs(ctx, cache, root_name, group, symbol_days, daily, daily_days, day_open)
    tables.update(outcome_tables(symbol_days, entry, day_open, day_close, ivs, expiries, steps, pricing, lot_of, slots))
    gap = np.full(len(days), np.nan, dtype=np.float32)
    gap[1:] = (day_open[1:] / day_close[:-1] - 1) * 100
    tables.update({"days": days, "day_open": day_open, "day_close": day_close, "gap": gap, "basis": np.array([type(i).__name__ for i in ivs[:1]])})
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, **tables)
    temp.replace(target)


def load_context(data: Path | None):
    if data:
        os.environ["MIA_BACKTEST_DATA_DIR"] = str(data / "replay-data" / "data")
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    config = load_config()
    root = data_root(config)
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    windows = study.study_windows(cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"]))
    return ctx, cache, windows, root


def run_build(data: Path, work: Path, symbols: list[str] | None, group: str | None, shard: str | None) -> None:
    ctx, cache, windows, root = load_context(data)
    names = study.universe(cache, root)
    from backtest.core import file_name
    target = work / "t"
    target.mkdir(parents=True, exist_ok=True)
    if symbols:
        wanted = [n for n in names if file_name(n[0]) in symbols]
    else:
        wanted = [n for n in names if (n[2] == 1) == (group == "stock")]
    for symbol, root_name, kind in study.shard_of(wanted, shard):
        path = target / f"{file_name(symbol)}.npz"
        if path.exists():
            continue
        wait_for_memory()
        build_symbol(symbol, root_name, kind, ctx, cache, windows, path, kind == 0)
        print(symbol, flush=True)
    (work / "windows.json").write_text(json.dumps({"range": windows["range"], "holdout_from": windows["holdout_from"], "short_left_out": windows["short_sessions_left_out"]}), encoding="utf-8")


def load_symbol(work: Path, name: str) -> dict:
    with np.load(work / "t" / f"{name}.npz") as held:
        out = {k: held[k] for k in held.files}
    out["year"] = np.array([ec.from_day(int(d)).year for d in out["days"]])
    return out


# ------------------------------------------------------------------------------------------------- reading one setup

def line_of(y: np.ndarray, day: np.ndarray) -> dict:
    good = np.isfinite(y)
    y, day = y[good], day[good]
    if not len(y):
        return {"n": 0}
    wins = y > 0
    return {"n": int(len(y)), "mean": round(float(y.mean()), 2), "median": round(float(np.median(y)), 2), "win_pct": round(float(wins.mean()) * 100, 1),
            "avg_win": round(float(y[wins].mean()), 2) if wins.any() else None, "avg_loss": round(float(y[~wins].mean()), 2) if (~wins).any() else None, "ci95": block_ci(y, day)}


def market_labels(data: dict) -> tuple[dict[int, str], dict[int, float], np.ndarray, dict]:
    """Up, down and sideways for reporting, read after the fact from the symbol's own closes: years and quarters."""
    closes, years, days = data["day_close"], data["year"], data["days"]
    returns = {}
    for year in np.unique(years):
        c = closes[years == year]
        returns[int(year)] = float((c[-1] / c[0] - 1) * 100)
    labels = year_labels(returns)
    quarter = np.array([(ec.from_day(int(d)).year, (ec.from_day(int(d)).month - 1) // 3) for d in days])
    codes = quarter[:, 0] * 4 + quarter[:, 1]
    q_label = np.empty(len(days), dtype=object)
    counts: dict[str, int] = defaultdict(int)
    for code in np.unique(codes):
        at = codes == code
        c = closes[at]
        r = (c[-1] / c[0] - 1) * 100
        word = "up" if r >= UP_QUARTER else "down" if r <= DOWN_QUARTER else "sideways"
        q_label[at] = word
        counts[word] += 1
    return labels, returns, q_label, dict(counts)


def read_setup(data: dict, cfg: dict, side_index: int, horizon: str, expiry: str, maps: np.ndarray | None = None, shifts: np.ndarray | None = None, bench: float | None = None, seed: int = 3154) -> dict:
    """Everything the report says of one setup on one symbol: both figures, the controls, the markets, drawdown, the gap, the luck test."""
    side = SIDES[side_index][0]
    hi, ei = HORIZONS.index(horizon), EXPIRIES.index(expiry)
    days, slots = picks(data, cfg, side)
    y_all = data["net"][side_index, ei, :, :, hi]
    move_all = data["move"][:, :, hi] * side
    y, moved, stress = y_all[days, slots], move_all[days, slots], data["stress"][side_index, ei, :, :, hi][days, slots]
    rupees, money = data["rupees"][side_index, ei, :, :, hi][days, slots], data["money"][side_index, ei, :, :, hi][days, slots]
    day_no = data["days"][days]
    out: dict = {"modelled": line_of(y, day_no), "underlying": line_of(moved, day_no), "modelled_stress_mean": _mean(stress), "rupees_a_lot": _mean(rupees), "money_a_lot": _mean(money),
                 "sessions_passing_pct": round(len(days) / max(len(data["days"]), 1) * 100, 1)}
    if bench is not None and np.isfinite(money).any():
        out["modelled_less_benchmark_mean"] = _mean(y - bench / money * 100)
    rng = np.random.default_rng(seed)
    valid = np.isfinite(y_all)
    if len(days):
        draws, later = [], []
        for _ in range(100):
            rs = rng.integers(0, len(SLOTS), len(days))
            draws.append(np.nanmean(y_all[days, rs]) if np.isfinite(y_all[days, rs]).any() else np.nan)
            rs = rng.integers(slots, len(SLOTS))
            later.append(np.nanmean(y_all[days, rs]) if np.isfinite(y_all[days, rs]).any() else np.nan)
        draws, later = np.array(draws, dtype=float), np.array(later, dtype=float)
        common = int(np.bincount(slots, minlength=len(SLOTS)).argmax())
        every = np.nonzero(valid[:, common])[0]
        other = np.setdiff1d(every, days)
        out["controls"] = {
            # any time: an earlier time on a day the setup picked already holds the rise that made the setup pass, so this one leans high; read it with the next
            "random_times_same_days": {"mean": _mean(draws), "p5": _quant(draws, 0.05), "p95": _quant(draws, 0.95), "share_at_least_setup": round(float((draws >= np.nanmean(y)).mean()), 3) if np.isfinite(y).any() else None},
            "random_times_at_or_after_signal": {"mean": _mean(later), "p5": _quant(later, 0.05), "p95": _quant(later, 0.95), "share_at_least_setup": round(float((later >= np.nanmean(y)).mean()), 3) if np.isfinite(y).any() else None},
            "same_rule_other_windows": {w: _window_mean(data, cfg, side, y_all, span) for w, span in WINDOWS.items()},
            "every_day_same_clock": {"clock": _clock(SLOTS[common]), **line_of(y_all[every, common], data["days"][every])},
            "other_days_same_clock": line_of(y_all[other, common], data["days"][other]),
            "underlying_every_day_same_clock": line_of(move_all[every, common], data["days"][every]),
        }
        keep = not_overlapping(days, horizon)
        kept = y[keep]
        kept = kept[np.isfinite(kept)]
        out["one_at_a_time"] = {"n": int(len(kept)), "mean": _mean(kept), **drawdown(kept)}
        years = data["year"][days]
        labels, returns, q_label, q_counts = market_labels(data)
        out["years"] = {str(a): {"market_pct": round(returns[int(a)], 1), "market": labels[int(a)], **{k: v for k, v in line_of(y[years == a], day_no[years == a]).items() if k in ("n", "mean", "win_pct")},
                                 "underlying_mean": _mean(moved[years == a])} for a in np.unique(years)}
        out["by_year_kind"] = {w: _kind(y, day_no, np.array([labels[int(a)] == w for a in years])) for w in ("up", "sideways", "down")}
        out["by_quarter_kind"] = {w: {**_kind(y, day_no, q_label[days] == w), "every_day": _kind(y_all[every, common], data["days"][every], q_label[every] == w)} for w in ("up", "sideways", "down")}
        out["quarters_held"] = q_counts
        if hi != 0:
            gap_y = data["net"][side_index, ei, :, :, HORIZONS.index("next_open")][days, slots]
            nxt = np.minimum(days + 1, len(data["days"]) - 1)
            gaps = data["gap"][nxt] * side
            finite = np.isfinite(gap_y)
            if finite.any():
                worst = int(np.nanargmin(np.where(finite, gap_y, np.nan)))
                out["gap"] = {"worst_loss_held_to_next_open_pct_of_premium": round(float(gap_y[worst]), 1), "on": ec.from_day(int(data["days"][nxt[worst]])).isoformat(), "gap_against_pct": round(float(gaps[worst]), 2),
                              "worst_gap_against_pct": round(float(np.nanmin(gaps)), 2), "gap_mean_pct": _mean(gaps), "share_gap_against": round(float((gaps[np.isfinite(gaps)] < 0).mean()) * 100, 1)}
        finite = np.isfinite(y)
        if finite.any():
            worst = int(np.nanargmin(np.where(finite, y, np.nan)))
            out["largest_loss"] = {"pct_of_premium": round(float(y[worst]), 1), "entered": ec.from_day(int(day_no[worst])).isoformat(), "underlying_pct": round(float(moved[worst]), 2)}
        mask = np.isfinite(data["decay"][side_index, ei, :, hi])
        if mask.any():
            out["time_decay_with_no_move_pct_of_premium_from_1330"] = _mean(data["decay"][side_index, ei, :, hi][mask])
        for name, table in (("luck_days", maps), ("luck_shift", shifts)):
            if table is not None and len(days):
                means = luck_means(y_all, days, slots, table)
                real = float(np.nanmean(y)) if np.isfinite(y).any() else np.nan
                out[name] = {"typical": _quant(means, 0.5), "p95": _quant(means, 0.95), "share_of_shuffles_below_setup": round(float((means < real).mean()), 3), "beats_95": bool(real > np.nanquantile(means, 0.95))}
        chosen = {}
        for train, test in SPLITS:
            tr, te = np.isin(years, train), np.isin(years, test)
            chosen["-".join(map(str, test))] = {"earlier_mean": _mean(y[tr]), "earlier_n": int(np.isfinite(y[tr]).sum()), "later_mean": _mean(y[te]), "later_n": int(np.isfinite(y[te]).sum())}
        out["walk_forward"] = chosen
    return out


def _window_mean(data: dict, cfg: dict, side: int, y_all: np.ndarray, span: tuple) -> dict:
    """The same rule entered in another part of the day: does the late clock add anything?"""
    days, slots = picks(data, {**cfg, "window": span}, side)
    return {"n": int(np.isfinite(y_all[days, slots]).sum()), "mean": _mean(y_all[days, slots])}


def _kind(y: np.ndarray, day: np.ndarray, mask: np.ndarray) -> dict:
    good = mask & np.isfinite(y)
    return {"n": int(good.sum()), "mean": _mean(y[good]), "win_pct": round(float((y[good] > 0).mean()) * 100, 1) if good.any() else None}


def _mean(x) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(x.mean()), 2) if len(x) else None


def _quant(x, q: float) -> float | None:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return round(float(np.quantile(x, q)), 2) if len(x) else None


def _clock(minutes_after_open: int) -> str:
    return at_clock(date(2024, 1, 2), minutes_after_open).strftime("%H:%M")


# ------------------------------------------------------------------------------------------------- the search

def grid(lines=LINES, tfs=TFS) -> list[dict]:
    """The picks to try; every one reads all horizons and expiries. Rule: a fresh-ish cross (within 20) or running for at least N candles."""
    rules = [("within", 20)] + [("running", a) for a in AGES]
    out = []
    for line, tf, rule, st, rsi, (window, span) in product(lines, tfs, rules, (False, True), (None, 60.0), WINDOWS.items()):
        out.append({"line": line, "tf": tf, "rule": rule, "st": st, "rsi": rsi, "window": span, "window_words": window})
    return out


def search_symbol(data: dict, side_index: int, shuffles: int, seed: int = 3154, expiries: tuple = EXPIRIES) -> dict:
    """The walk-forward over the grid and the same search with outcomes moved across days, ``shuffles`` times. ``expiries``: "far" alone is the
    reading to trust: a near contract's premium is small and the model has no weekly term structure, so its % results lean on a modelled tail."""
    side = SIDES[side_index][0]
    table = data["net"][side_index][[EXPIRIES.index(e) for e in expiries]]     # expiries x days x slots x horizons
    Y = np.moveaxis(table, (0, 3), (0, 1)).reshape(len(expiries) * len(HORIZONS), len(data["days"]), len(SLOTS))
    labels = list(product(expiries, HORIZONS))
    years = np.unique(data["year"])
    onehot = (data["year"][:, None] == years[None, :]).astype(np.float64)
    maps = day_perms(len(data["days"]), shuffles, seed + side_index)
    configs = grid()
    best_luck = np.full(shuffles, -np.inf)
    rows: list[dict] = []
    tried = 0
    for cfg in configs:
        days, slots = picks(data, cfg, side)
        if len(days) < MIN_TRAIN + MIN_TEST:
            continue
        v = Y[:, days, slots].astype(np.float64)
        ok = np.isfinite(v)
        f = onehot[days]
        sums, counts = np.nan_to_num(v) @ f, ok.astype(np.float64) @ f
        score, oos_n, chosen = walk_scores(sums, counts, years)
        tried += int(((counts.sum(1)) >= MIN_TRAIN + MIN_TEST).sum())
        for k in np.nonzero(np.isfinite(score))[0]:
            mean = float(np.nansum(v[k]) / max(ok[k].sum(), 1))
            rows.append({"line": cfg["line"], "tf": cfg["tf"], "rule": cfg["rule"], "st": cfg["st"], "rsi": cfg["rsi"], "window": cfg["window"], "window_words": cfg["window_words"],
                         "expiry": labels[k][0], "horizon": labels[k][1], "oos": round(float(score[k]), 3), "oos_n": int(oos_n[k]), "splits": int(chosen[k]), "all_mean": round(mean, 3), "n": int(ok[k].sum())})
        for s in range(shuffles):
            shuffled = Y[:, maps[s][days], slots].astype(np.float64)
            good = np.isfinite(shuffled)
            lucky = walk_scores(np.nan_to_num(shuffled) @ f, good.astype(np.float64) @ f, years)[0]
            if np.isfinite(lucky).any():
                best_luck[s] = max(best_luck[s], float(np.nanmax(lucky)))
    rows.sort(key=lambda r: -r["oos"])
    finite = best_luck[np.isfinite(best_luck)]
    real_best = rows[0]["oos"] if rows else None
    return {"side": SIDES[side_index][1], "tried": tried, "rows_scored": len(rows), "best": real_best, "top": rows[:300], "shuffles": shuffles,
            "luck_typical": _quant(finite, 0.5), "luck_95": _quant(finite, 0.95), "luck_max": _quant(finite, 1.0),
            "beats_luck_95": bool(real_best is not None and len(finite) and real_best > np.quantile(finite, 0.95))}


def stable_pick(rows: list[dict]) -> dict | None:
    """Of the top rows, the one whose close neighbours (other age, Supertrend or RSI on the same clock, window, hold and expiry) score best at their median:
    a lone peak loses to a broad hill. Chosen after seeing the whole search, so it is a value to test, not a result."""
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        groups[(r["line"], r["tf"], tuple(r["window"]), r["expiry"], r["horizon"])].append(r)
    best, best_score = None, -np.inf
    for members in groups.values():
        if len(members) < 3:
            continue
        median = float(np.median([m["oos"] for m in members]))
        if median > best_score:
            best_score, best = median, sorted(members, key=lambda m: abs(m["oos"] - median))[0]
    return {**best, "neighbours_median": round(best_score, 3)} if best else None


def run_search(work: Path, symbols: list[str], shuffles: int, far_only: bool = False) -> None:
    target = work / ("s_far" if far_only else "s")
    target.mkdir(parents=True, exist_ok=True)
    for name in symbols:
        data = load_symbol(work, name)
        for side_index in range(2):
            path = target / f"{name}_{SIDES[side_index][1]}.json"
            if path.exists():
                continue
            wait_for_memory()
            got = search_symbol(data, side_index, shuffles, expiries=("far",) if far_only else EXPIRIES)
            path.write_text(json.dumps(got, default=str), encoding="utf-8")
            print(name, SIDES[side_index][1], got["tried"], got["best"], got["luck_95"], flush=True)


# ------------------------------------------------------------------------------------------------- plans: stop, target, add on strength, on the engine's own walk

PLANS = {"held only": {}, "add once at +1 candle ATR": {"add_on_strength": {"enabled": True, "after_atr": 1.0, "max_adds": 1}},
         "stop 3 ATR": {"stop_atr": 3.0}, "stop 3 ATR, target 6 ATR": {"stop_atr": 3.0, "target_atr": 6.0},
         "stop and target only, 3 and 6 ATR": {"horizon": "stop_target", "stop_atr": 3.0, "target_atr": 6.0}}


def run_plans(data_dir: Path, work: Path, symbols: list[str], cases: list[dict]) -> None:
    """Each plan through ``setup_evaluator.held_exit``, priced with the same premium model, on the given setups. Adds are their own lots at their own price."""
    from backtest.core import engine, file_name
    ctx, cache, windows, root = load_context(data_dir)
    names = {file_name(n[0]): n for n in study.universe(cache, root)}
    out = []
    for name in symbols:
        symbol, root_name, kind = names[name]
        data = load_symbol(work, name)
        bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
        by_day = {int(d): i for i, d in enumerate(data["days"])}
        sessions = [ec.from_day(int(d)) for d in data["days"]]
        daily = cache.daily(symbol.replace("_", " "))
        daily_days = [b.session for b in daily]
        from bisect import bisect_left
        lot0 = cache.contracts()[root_name][0].lot_size
        lots = engine.model_lots(ctx.model)
        pricing = Pricing(root_name, ctx.model, ctx.rate, ctx.costs, oc.load_friction(), lot0)
        iv_memo: dict[date, object] = {}

        def iv_of(day: date):
            if day not in iv_memo:
                found = engine.modelled_iv(daily[:bisect_left(daily_days, day)], *engine.iv_inputs(ctx, day), ctx.model)
                iv_memo[day] = found[0] if found else None
            return iv_memo[day]
        for case in [c for c in cases if c["symbol"] == name]:
            cfg, side_index, horizon, expiry = case["cfg"], case["side"], case["horizon"], case["expiry"]
            side, cp = SIDES[side_index]
            days, slots = picks(data, cfg, side)
            fr = ec.build_frame(bars, cfg["tf"])
            atr_at = {int(c): a for c, a in zip(fr.close_at, fr.atr)}
            starts = np.array([int(b.ts.timestamp()) // 60 for b in bars])
            results = {}
            for plan_name, plan in PLANS.items():
                hold = af.validate_config({"hold": {**hold_setting(horizon), **plan}})["hold"]
                rows = []
                for di, si in zip(days, slots):
                    day = sessions[di]
                    at = at_clock(day, SLOTS[si])
                    atr = atr_at.get(int(at.timestamp()) // 60)
                    k = int(np.searchsorted(starts, int(at.timestamp()) // 60, "left"))
                    if k >= len(bars) or bars[k].session != day or atr is None or not np.isfinite(atr):
                        continue
                    last = min(di + 25, len(sessions) - 1)
                    stop_at = int(np.searchsorted(starts, (int(data["days"][last]) + 1) * 1440 - ec.IST_OFFSET_MINUTES, "left"))
                    spot = bars[k].open
                    expiries = engine.modelled_expiries(root_name, day, ctx.model)
                    far_floor = horizon_day(sessions, di, horizon)
                    if far_floor is None:
                        continue
                    expiry_day = expiry_choice(expiries, day, far_floor, expiry) if hold["horizon"] != "stop_target" else expiry_choice(expiries, day, day, "far")
                    if expiry_day is None:
                        continue
                    done = af.held_exit(spot, side, float(atr), at, bars[k:stop_at], hold, expiry_day)
                    if not done["complete"]:
                        continue
                    step = engine.strike_step(root_name, day, float(data["day_close"][max(di - 1, 0)]), float(data["day_open"][di]), ctx.model)[0]
                    lot = engine.session_lot(root_name, day, expiry_day, ctx.model, lot0, lots)[0]   # T-3607
                    expiry_at = root_expiry_at(expiry_day, root_name)
                    exit_at = min(done["exit_at"].astimezone(IST) + timedelta(minutes=5) if done["reason"] == "HORIZON" and horizon != "next_open" else done["exit_at"].astimezone(IST), expiry_at)
                    exit_iv = iv_of(done["exit_at"].astimezone(IST).date())
                    if iv_of(day) is None or exit_iv is None:
                        continue
                    rupees = money = 0.0
                    bad = False
                    strike = atm_strike(float(spot), step)     # an add buys more of the same contract, as the owner's legs do
                    add_pct = []
                    for when, price in [(at, spot)] + [(a["at"].astimezone(IST), a["price"]) for a in done["adds"]]:
                        when_day = when.date()
                        when_iv = iv_of(when_day)
                        if when_iv is None:
                            bad = True
                            break
                        p_in = bs_price(float(price), strike, years_between(expiry_at, when), sigma_at(when_iv, float(price)), ctx.rate, cp)
                        p_out = bs_price(float(done["price"]), strike, years_between(expiry_at, exit_at), sigma_at(exit_iv, float(done["price"])), ctx.rate, cp)
                        got = pricing.net(p_in, p_out, when_day, when, exit_at, strike, float(price), float(done["price"]), cp, lot) if p_in >= MIN_ENTRY_PREMIUM else None
                        if got is None:
                            bad = True
                            break
                        rupees += got[1]
                        money += got[2]
                        if when is not at:
                            add_pct.append(got[0])
                    if not bad and money > 0:
                        rows.append((rupees / money * 100, int(data["days"][di]), done["reason"], side * (float(done["price"]) / spot - 1) * 100, add_pct, rupees, money))
                y = np.array([r[0] for r in rows], dtype=float)
                d = np.array([r[1] for r in rows])
                added = [v for r in rows for v in r[4]]
                # an add dilutes a winner's % of the money in while adding rupees, so plans compare on rupees and on all rupees over all money, never on the mean %
                results[plan_name] = {**line_of(y, d), "rupees_a_trade": _mean([r[5] for r in rows]), "all_rupees_over_all_money_pct": round(sum(r[5] for r in rows) / max(sum(r[6] for r in rows), 1) * 100, 2), "underlying_mean": _mean([r[3] for r in rows]), "exits": {k: sum(1 for r in rows if r[2] == k) for k in {r[2] for r in rows}},
                                      "added_lots": len(added), "added_lot_mean_pct": _mean(added), "trades_with_an_add_first_lot_mean_pct": _mean([r[0] for r in rows if r[4]]) if added else None}
            out.append({**{k: v for k, v in case.items() if k != "cfg"}, "cfg": cfg.get("name"), "plans": results})
            print(name, case["cfg"].get("name"), cp, flush=True)
    (work / "plans.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")


def horizon_day(sessions: list[date], di: int, horizon: str) -> date | None:
    xi = exit_of(di, horizon)[0]
    return sessions[xi] if xi < len(sessions) else None


# ------------------------------------------------------------------------------------------------- Layer A: real recorded premiums

A_ENTRY_MINUTES = 315   # minutes after the open: the middle of the owner's late-day window, a fixed clock so no outcome chooses it
A_STALE_MINUTES = 15
A_HOLDS = ("next_open", "1", "2", "3")
A_CONDITION = {"timeframe_minutes": 60, "ema": {"mode": "running", "min_age_bars": 10}, "volume": {"enabled": False}}


def layer_a_candles(path: Path, first: str, last: str) -> dict | None:
    """One recorded contract: {day: [(minute after open, open, close), ...]} inside the window; None when no candle is inside."""
    body = json.loads(path.read_text(encoding="utf-8"))
    days: dict[str, list] = defaultdict(list)
    for c in body.get("candles") or []:
        day = c[0][:10]
        if first <= day <= last:
            minute = int(c[0][11:13]) * 60 + int(c[0][14:16]) - session_open_minute(day)
            if 0 <= minute < session_minutes(date.fromisoformat(day)):     # the file also holds candles of the closing session after the close
                days[day].append((minute, float(c[1]), float(c[4])))
    if not days:
        return None
    return {"symbol": body["symbol"], "underlying": body["underlying"], "expiry": str(body["expiry"])[:10], "strike": float(body["strike"]), "kind": body["option_type"], "lot": int(body["lot_size"]), "days": days}


def layer_a_trade(contract: dict, day: str, sessions: list[str], hold: str, costs: dict) -> dict | None:
    """Buy at the recorded price at the fixed clock, sell at the recorded open or close of the later session. None when either side was not traded."""
    rows = contract["days"].get(day) or []
    fill = next((r for r in rows if A_ENTRY_MINUTES <= r[0] <= A_ENTRY_MINUTES + A_STALE_MINUTES), None)
    if fill is None or day not in sessions:
        return None
    k = sessions.index(day) + (1 if hold == "next_open" else int(hold))
    if k >= len(sessions) or sessions[k] > contract["expiry"]:
        return None
    later = contract["days"].get(sessions[k]) or []
    if not later:
        return None
    if hold == "next_open":
        if later[0][0] > A_STALE_MINUTES:
            return None
        exit_price, exit_minute = later[0][1], later[0][0]
    else:
        if later[-1][0] < 340:
            return None
        exit_price, exit_minute = later[-1][2], later[-1][0]
    at_in = at_clock(date.fromisoformat(day), fill[0])
    at_out = at_clock(date.fromisoformat(sessions[k]), exit_minute)
    got = oc.trade_net(fill[1], exit_price, contract["lot"], costs, symbol=contract["symbol"], at_entry=at_in, at_exit=at_out)
    net = got.get("net_rupees")
    if net is None:
        return None
    return {"pct": net / (fill[1] * contract["lot"]) * 100, "rs": net, "session": day}


def owner_sample(review: Path) -> dict:
    """The owner's own record: aggregates only, labelled. Overnight = closed on a later session, or still open and bought before the last session."""
    body = json.loads(review.read_text(encoding="utf-8"))
    last = max(leg["entry_session"] for leg in body["legs"])
    groups: dict[str, list] = defaultdict(list)
    for leg in body["legs"]:
        closed = (leg.get("closed_at") or "")[:10]
        over = (closed > leg["entry_session"]) if closed else (leg["entry_session"] < last)
        who = "index" if leg["is_index"] else "stock"
        day = leg["at"][:10]
        late = int(leg["at"][11:13]) * 60 + int(leg["at"][14:16]) - session_open_minute(day) >= LATE_FROM
        money = (leg.get("avg") or 0) * (leg.get("max_qty") or 0)
        pct = leg["net"] / money * 100 if money else None
        for key in (f"{who} {leg['opt']} {'overnight' if over else 'same day'}", f"{who} {leg['opt']} {'overnight' if over else 'same day'}, from 13:30" if late else None):
            if key:
                groups[key].append((leg["net"], pct, leg["session"]))
    out = {}
    for key, rows in sorted(groups.items()):
        nets = [r[0] for r in rows]
        pcts = [r[1] for r in rows if r[1] is not None]
        out[key] = {"n": len(rows), "sessions": len({r[2] for r in rows}), "wins": sum(n > 0 for n in nets), "net_rs": round(sum(nets)), "mean_pct_of_money": round(float(np.mean(pcts)), 1) if pcts else None,
                    "largest_win_rs": round(max(nets)), "largest_loss_rs": round(min(nets)), "net_without_best_rs": round(sum(nets) - max(nets))}
    return out


def run_layer_a(data: Path, work: Path) -> None:
    """Every recorded contract near the money at the fixed clock, by group, held to the later sessions: real premiums. Also with the running-trend condition met on the underlying at that clock."""
    ctx, cache, windows, root = load_context(data)
    from backtest.tools import alert_filter_lab as lab
    sessions = lab.idea_sessions(data, study.A_FROM, study.A_TO)

    class CachedBars(lab.RecordedBars):
        """Candle files only: a session held only in the live parquet recorder is left out, and such a session fails the condition as no data."""

        def _recorded(self, name: str, day: str):
            return None
    bars = CachedBars(data, sessions)
    costs = oc.backtest_costs(oc.load_costs())
    cfg = af.validate_config(A_CONDITION)
    memo: dict = {}
    folder = Path(root) / "backtest" / "options_minute"
    rows: dict[tuple, list] = defaultdict(list)
    seen_files = kept_files = 0
    best: dict[tuple, tuple] = {}
    contracts: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")):
        seen_files += 1
        wait_for_memory()
        got = layer_a_candles(path, study.A_FROM, study.A_TO)
        if got is None:
            continue
        kept_files += 1
        contracts[got["symbol"]] = got
    for name, contract in contracts.items():
        under = contract["underlying"]
        try:
            held = bars.underlying(under)
        except (OSError, ValueError):
            continue
        if not held:
            continue
        for day in contract["days"]:
            if day not in sessions:
                continue
            at = at_clock(date.fromisoformat(day), A_ENTRY_MINUTES)
            k = np.searchsorted([b.ts for b in held], at)
            if k == 0 or k >= len(held) or held[k].session.isoformat() != day:
                continue
            spot = held[k].open
            distance = abs(contract["strike"] / spot - 1) * 100
            if distance > (1.0 if under in INDEX_SPOT_NAMES else 2.0):
                continue
            tenor = "15+ days" if (date.fromisoformat(contract["expiry"]) - date.fromisoformat(day)).days >= FAR_DAYS else "under 15 days"
            key = (under, day, contract["kind"], tenor)
            if key not in best or distance < best[key][0]:
                best[key] = (distance, name)
    trend: dict[tuple, bool] = {}
    for (under, day, kind, tenor), (_, name) in best.items():
        contract = contracts[name]
        who = "index" if under in INDEX_SPOT_NAMES else "stock"
        at = at_clock(date.fromisoformat(day), A_ENTRY_MINUTES)
        side = 1 if kind == "CE" else -1
        mark = (under, day, side)
        if mark not in trend:
            fact = af.IdeaFacts(f"{under}{day}", under, side, at, is_index=who == "index")
            trend[mark] = af.evaluate_idea(fact, bars.underlying(under), cfg, None, memo)["verdict"] == af.QUALIFIES
        for hold in A_HOLDS:
            trade = layer_a_trade(contract, day, sessions, hold, costs)
            if trade is None:
                continue
            rows[(who, kind, tenor, hold, "all")].append(trade)
            if trend[mark]:
                rows[(who, kind, tenor, hold, "trend running")].append(trade)
    out = {"label": "LAYER A: real recorded premiums (Kite minute candles, last traded), 16 sessions, one rising market. Contracts are those recorded because the system or owner looked at them, so the sample leans; fills are recorded prices plus the measured friction. Not comparable with Layer B.",
           "files": seen_files, "files_in_window": kept_files, "entry_clock": _clock(A_ENTRY_MINUTES), "condition": A_CONDITION, "groups": {}}
    for key, trades in sorted(rows.items()):
        y = np.array([t["pct"] for t in trades], dtype=float)
        out["groups"][" | ".join(key)] = {"n": len(y), "sessions": len({t["session"] for t in trades}), "win_pct": round(float((y > 0).mean()) * 100, 1), "mean_pct_of_premium": round(float(y.mean()), 1), "median": round(float(np.median(y)), 1), "worst": round(float(y.min()), 1), "best": round(float(y.max()), 1)}
    review = data.parent.parent / "reviews" / "2026-11-06-alert-review" / "owner-trades-match.json"
    if review.exists():
        out["owner_record"] = owner_sample(review)
    (work / "layer_a.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")


# ------------------------------------------------------------------------------------------------- report

def engine_settings(cfg: dict, side: str | None, horizon: str, who: str = "index") -> dict:
    """The ``my_strategies.yaml`` settings of a study setup; ``validate_config`` checks it in the tests."""
    kind, value = cfg["rule"]
    average, fast, slow = LINES[cfg["line"]]
    ema = {"average": average, "fast": fast, "slow": slow, **({"cross_within_bars": value} if kind == "within" else {"mode": "running", "min_age_bars": value})}
    extras: dict = {"who": {"enabled": True, "kind": who}}
    if side:
        extras["direction"] = {"enabled": True, "side": side}
    low, high = cfg["window"]
    if (low, high) != (0, 400):
        extras["time_window"] = {"enabled": True, "from_minutes_after_open": low, "to_minutes_after_open": high}
    if cfg.get("rsi") is not None:
        extras["rsi"] = {"enabled": True, "min": cfg["rsi"], "max": 100.0}
    return {"timeframe_minutes": cfg["tf"], "ema": ema, "volume": {"enabled": False}, "supertrend": {"require_green": bool(cfg.get("st"))}, "hold": hold_setting(horizon), "extras": extras}


# ------------------------------------------------------------------------------------------------- T-3165: the owner's index rule

INDEX_TICKET = "T-3165"
RULE_ROOTS = ("NIFTY", "BANKNIFTY")
INDEX_ROOTS = {name: root for name, root in SYMBOL_ROOT.items() if root in RULE_ROOTS}
# Every value is a PARAMETER UNDER TEST and every combination is counted in the record. EMA 9/20 is the owner's starting value, the others are neighbours.
TREND_TRIES = {"EMA9/20": ("EMA", 9, 20), "EMA5/13": ("EMA", 5, 13), "EMA20/50": ("EMA", 20, 50), "DEMA9/20": ("DEMA", 9, 20)}
FIRST_TREND = "EMA9/20"
ENTRY_MINUTES = (15, 315)     # minutes after the open: the candle close the day's decision is taken at; the fill is the next 5-minute open
INDEX_PLANS = (("same_day", "near"), ("next_open", "near"), ("1", "near"), ("2", "near"), ("next_open", "monthly"), ("1", "monthly"), ("2", "monthly"), ("3", "monthly"))
ALWAYS = {"always calls": 1, "always puts": -1}   # no trend: what the same plan earns taken on any day


def plan_name(horizon: str, expiry: str) -> str:
    return f"{HOLD_WORDS[horizon]} on {'the nearest expiry' if expiry == 'near' else 'the monthly'}"


def trend_signal(closes: list[tuple[date, float]], days: list[date], trend: tuple) -> np.ndarray:
    """Per session: +1, -1, 0 from the closed day and closed week, known before that session opened (the live rule itself)."""
    kind, fast, slow = trend
    setting = {"average": kind, "fast": fast, "slow": slow}
    return np.array([af.closed_day_week_trend(closes, day, setting) or 0 for day in days], dtype=np.int8)


def price_index_plans(days: list[date], entry: np.ndarray, day_open: np.ndarray, day_close: np.ndarray, ivs: list, expiries: list, steps: list, pricing: Pricing, lot_of) -> dict:
    """{(clock, horizon, expiry): rows}, rows sides x days x (net %, rupees, money, stress %, exit day index): one lot on any session, chosen by no signal."""
    tables: dict = {}
    for minutes in ENTRY_MINUTES:
        clock = _clock(minutes)
        si = SLOTS.index(minutes)
        for horizon, which in INDEX_PLANS:
            rows = np.full((2, len(days), 5), np.nan)
            for di, day in enumerate(days):
                spot = entry[di, si]
                xi, kind = exit_of(di, horizon)
                if xi >= len(days) or not np.isfinite(spot) or ivs[di] is None or ivs[xi] is None or steps[di] is None:
                    continue
                out_spot = day_open[xi] if kind == "open" else day_close[xi]
                expiry = expiry_choice(expiries[di], day, days[xi], which)
                if not np.isfinite(out_spot) or expiry is None:
                    continue
                expiry_at = pricing.expiry_at(expiry)
                at_in, at_out = at_clock(day, minutes), min(at_clock(days[xi], 0 if kind == "open" else session_minutes(days[xi])), expiry_at)
                strike = atm_strike(float(spot), steps[di])
                t_in, t_out = years_between(expiry_at, at_in), years_between(expiry_at, at_out)
                sigma_in, sigma_out = sigma_at(ivs[di], float(spot)), sigma_at(ivs[xi], float(out_spot))
                for sd, (_, cp) in enumerate(SIDES):
                    p_in = bs_price(float(spot), strike, t_in, sigma_in, pricing.rate, cp)
                    if p_in < MIN_ENTRY_PREMIUM:
                        continue
                    got = pricing.net(p_in, bs_price(float(out_spot), strike, t_out, sigma_out, pricing.rate, cp), day, at_in, at_out, strike, float(spot), float(out_spot), cp, lot_of(day, expiry))
                    if got is not None:
                        rows[sd, di] = (got[0], got[1], got[2], got[3], xi)
            tables[(clock, horizon, which)] = rows
    return tables


def walk_trades(signal: np.ndarray, rows: np.ndarray, horizon: str, new_contract: bool) -> list[tuple[int, int]]:
    """(day index, side index) of the trades, one position at a time. ``new_contract``: after the exit a new contract on the next session the signal
    still agrees; otherwise the signal must first go away (or turn) before the next trade. A close exit frees the next session, an open exit that session."""
    out: list[tuple[int, int]] = []
    free, ready = 0, {1: True, -1: True}
    for di, value in enumerate(signal):
        value = int(value)
        for side in (1, -1):
            if value != side:
                ready[side] = True
        if value == 0 or di < free or not (new_contract or ready[value]):
            continue
        sd = 0 if value == 1 else 1
        if not np.isfinite(rows[sd, di, 1]):
            continue
        out.append((di, sd))
        ready[value] = False
        xi = int(rows[sd, di, 4])
        free = xi if exit_of(di, horizon)[1] == "open" else xi + 1
    return out


def quarter_words(closes: np.ndarray, days: list[date]) -> np.ndarray:
    """Per session, its quarter's word from that quarter's own closes: reporting after the fact, never a signal."""
    codes = np.array([d.year * 4 + (d.month - 1) // 3 for d in days])
    words = np.empty(len(days), dtype=object)
    for code in np.unique(codes):
        at = codes == code
        move = (closes[at][-1] / closes[at][0] - 1) * 100
        words[at] = "up" if move >= UP_QUARTER else "down" if move <= DOWN_QUARTER else "sideways"
    return words


def read_trades(trades: list[tuple[int, int]], rows: np.ndarray, days: list[date], words: np.ndarray, bench: float | None) -> dict:
    """Rupees a lot first: total, mean, worst trade, the worst fall of the running total, each kind of quarter, each year."""
    if not trades:
        return {"n": 0}
    at = np.array(trades)
    picked = rows[at[:, 1], at[:, 0]]
    rupees, net = picked[:, 1], picked[:, 0]
    total = np.cumsum(rupees)
    worst = int(rupees.argmin())
    wins = rupees > 0
    out = {"n": len(trades), "calls": int((at[:, 1] == 0).sum()), "puts": int((at[:, 1] == 1).sum()), "rupees_mean": round(float(rupees.mean())), "rupees_median": round(float(np.median(rupees))),
           "rupees_total": round(float(total[-1])), "pct_mean": round(float(net.mean()), 2), "pct_stressed": round(float(picked[:, 3].mean()), 2), "money_mean": round(float(picked[:, 2].mean())),
           "win_pct": round(float(wins.mean()) * 100, 1), "avg_win": round(float(rupees[wins].mean())) if wins.any() else None, "avg_loss": round(float(rupees[~wins].mean())) if (~wins).any() else None,
           "worst_trade": {"rupees": round(float(rupees[worst])), "pct": round(float(net[worst]), 1), "entered": days[int(at[worst, 0])].isoformat(), "side": SIDES[int(at[worst, 1])][1]},
           "worst_fall_rupees": round(float((total - np.maximum.accumulate(np.concatenate(([0.0], total)))[1:]).min()))}
    if bench is not None:
        out["rupees_mean_less_benchmark"] = round(float(rupees.mean()) - bench)
    by_side = {}
    for sd, (_, cp) in enumerate(SIDES):
        mine = at[:, 1] == sd
        by_side[cp] = {"n": int(mine.sum()), "rupees_mean": round(float(rupees[mine].mean())) if mine.any() else None, "pct_mean": round(float(net[mine].mean()), 2) if mine.any() else None}
    out["by_side"] = by_side
    picked_words = words[at[:, 0]]
    out["quarters"] = {w: {"n": int((picked_words == w).sum()), "rupees_mean": round(float(rupees[picked_words == w].mean())) if (picked_words == w).any() else None} for w in ("up", "sideways", "down")}
    years = np.array([days[int(d)].year for d in at[:, 0]])
    out["years"] = {int(y): {"n": int((years == y).sum()), "rupees": round(float(rupees[years == y].sum()))} for y in np.unique(years)}
    return out


def shifted_means(signal: np.ndarray, rows: np.ndarray, horizon: str, new_contract: bool, offsets: np.ndarray) -> np.ndarray:
    """The mean rupees a lot when the signal is slid along the days by each offset: runs of trend stay runs, the market's drift stays, the dates no longer fit."""
    out = np.full(len(offsets), np.nan)
    for k, offset in enumerate(offsets):
        trades = walk_trades(np.roll(signal, int(offset)), rows, horizon, new_contract)
        if trades:
            at = np.array(trades)
            out[k] = rows[at[:, 1], at[:, 0], 1].mean()
    return out


def study_index_symbol(name: str, root: str, ctx, cache, windows: dict, bench: float | None, shuffles: int) -> tuple[dict, dict]:
    """One index: every trend, clock, plan, with and without a new contract, its no-trend controls and its luck test. -> (report block, {try: slid means})."""
    symbol = name.replace("_", " ")
    bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
    base, facts = ec.build_base(bars), ec.build_days(bars)
    days = [ec.from_day(int(d)) for d in facts.days]
    first = np.searchsorted(base.day, facts.days, "left")
    last = np.append(first[1:], len(base.day)) - 1
    day_open, day_close = base.o[first], base.c[last]
    entry = entry_table(base, facts.days, facts.open_minute)
    daily = cache.daily(symbol)
    closes = [(b.session, float(b.close)) for b in daily]
    ivs, expiries, steps, pricing, lot_of = model_inputs(ctx, cache, root, 0, days, daily, [b.session for b in daily], day_open)
    tables = price_index_plans(days, entry, day_open, day_close, ivs, expiries, steps, pricing, lot_of)
    words = quarter_words(day_close, days)
    offsets = np.random.default_rng(3165).integers(40, len(days) - 40, shuffles)
    signals = {k: trend_signal(closes, days, t) for k, t in TREND_TRIES.items()}
    quarters = {(d.year, (d.month - 1) // 3): w for d, w in zip(days, words)}
    block: dict = {"sessions": len(days), "first": days[0].isoformat(), "last": days[-1].isoformat(), "quarters": {w: sum(1 for x in quarters.values() if x == w) for w in ("up", "sideways", "down")},
                   "days_aligned": {k: {"up": int((v == 1).sum()), "down": int((v == -1).sum()), "none": int((v == 0).sum())} for k, v in signals.items()}, "rows": {}}
    luck: dict = {}
    for (clock, horizon, which), rows in tables.items():
        plan = plan_name(horizon, which)
        for word, value in ALWAYS.items():
            block["rows"][f"no trend|{word}|{clock}|{plan}"] = read_trades(walk_trades(np.full(len(days), value, dtype=np.int8), rows, horizon, True), rows, days, words, bench)
        for trend, signal in signals.items():
            for new_contract in (False, True):
                key = f"{trend}|{'new contract if still aligned' if new_contract else 'one trade a trend'}|{clock}|{plan}"
                line = read_trades(walk_trades(signal, rows, horizon, new_contract), rows, days, words, bench)
                means = shifted_means(signal, rows, horizon, new_contract, offsets)
                if line["n"]:
                    line["luck"] = {"typical": _quant(means, 0.5), "p95": _quant(means, 0.95), "beats_95": bool(line["rupees_mean"] > np.nanquantile(means, 0.95))}
                block["rows"][key] = line
                luck[key] = means
    return block, luck


def index_rule_text(report: dict) -> str:
    def line(key: str, r: dict) -> str:
        if not r.get("n"):
            return f"  {key}: no trades"
        q, w, luck, side = r["quarters"], r["worst_trade"], r.get("luck") or {}, r["by_side"]
        return (f"  {key}: {r['n']} trades, calls {side['CE']['n']} at Rs {side['CE']['rupees_mean']}, puts {side['PE']['n']} at Rs {side['PE']['rupees_mean']}; Rs {r['rupees_mean']} a lot (median {r['rupees_median']}, less benchmark {r.get('rupees_mean_less_benchmark')}), total Rs {r['rupees_total']}, "
                f"{r['pct_mean']} % of Rs {r['money_mean']} (stressed {r['pct_stressed']} %), wins {r['win_pct']} %; falling quarters Rs {q['down']['rupees_mean']} on {q['down']['n']}, rising Rs {q['up']['rupees_mean']} on {q['up']['n']}; "
                f"worst trade Rs {w['rupees']} ({w['pct']} %, {w['side']} {w['entered']}), worst fall Rs {r['worst_fall_rupees']}" + (f"; luck typical Rs {luck['typical']}, 95 % Rs {luck['p95']}, {'beats it' if luck['beats_95'] else 'does not beat it'}" if luck else ""))
    search = report["search"]
    out = [report["label"], f"Friction: {report['friction_source']}", f"Benchmark taken off: Rs {report['benchmark_rs_per_trade']} a trade", f"Combinations tried: {report['tried']}; luck: {report['shuffles']} slides of the signal along the days",
           f"The best try, mean of the two indexes: Rs {search['best_real']} a lot; the best try on slid dates: typical Rs {search['best_slid_typical']}, 95 % Rs {search['best_slid_p95']}", ""]
    for name, block in report["symbols"].items():
        out += [f"== {name}: {block['sessions']} sessions {block['first']} to {block['last']}, quarters {block['quarters']}, days aligned {block['days_aligned']}", "-- The first value, EMA 9/20:"]
        out += [line(k, r) for k, r in block["rows"].items() if k.startswith(FIRST_TREND + "|")]
        out += ["-- No trend, the same plans, one at a time:"] + [line(k, r) for k, r in block["rows"].items() if k.startswith("no trend|")]
        out += ["-- The other trend values tried:"] + [line(k, r) for k, r in block["rows"].items() if not k.startswith((FIRST_TREND + "|", "no trend|"))] + [""]
    out += ["Existing no-trend figures (owner-method-test, T-3154), for the record:"] + [f"  {k}: {v}" for k, v in (report.get("existing") or {}).items()]
    return "\n".join(out) + "\n"


def existing_figures(path: Path) -> dict:
    """The T-3154 late-day figures the owner's rule is compared with: that setup's own next open on both contracts."""
    held = _read(path)
    if not held:
        return {}
    out = {}
    for name, block in held["symbols"].items():
        if name in INDEX_ROOTS:
            for expiry in EXPIRIES:
                r = block["setups"].get(f"P1|CE|next_open|{expiry}") or {}
                out[f"{name} late-day calls, next open, {expiry}"] = {"n": (r.get("modelled") or {}).get("n"), "pct": (r.get("modelled") or {}).get("mean"), "rupees": r.get("rupees_a_lot"), "falling_quarters_pct": ((r.get("by_quarter_kind") or {}).get("down") or {}).get("mean")}
    return out


def run_index_rule(data: Path, out: Path, txt: Path, record: bool, shuffles: int, existing: Path | None) -> None:
    ctx, cache, windows, _ = load_context(data)
    bench = (model_bound.benchmark() or {}).get("model_gain_rs_per_trade")
    report: dict = {"label": LABEL, "friction_source": oc.friction_source(), "benchmark_rs_per_trade": bench, "shuffles": shuffles, "windows": {k: windows[k] for k in ("range", "holdout_from")}, "symbols": {}}
    real, slid = {}, []
    for name, root in INDEX_ROOTS.items():
        wait_for_memory()
        block, luck = study_index_symbol(name, root, ctx, cache, windows, bench, shuffles)
        report["symbols"][name] = block
        tries = [k for k in block["rows"] if not k.startswith("no trend|")]
        real[name] = max(block["rows"][k].get("rupees_mean", -np.inf) for k in tries)
        slid.append(np.nanmax(np.array([luck[k] for k in tries]), axis=0))
        print(name, flush=True)
    both = np.nanmean(np.array(slid), axis=0)
    report["tried"] = sum(1 for b in report["symbols"].values() for k in b["rows"] if not k.startswith("no trend|"))
    report["search"] = {"best_real": round(float(np.mean(list(real.values())))), "best_slid_typical": _quant(both, 0.5), "best_slid_p95": _quant(both, 0.95)}
    report["existing"] = existing_figures(existing) if existing else {}
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(index_rule_text(report), encoding="utf-8")
    if record:
        from backtest import trial_ledger
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl",
                                  [{"ticket": INDEX_TICKET, "study": "backtest.tools.owner_method_study --index-rule", "exploratory": True, "evaluated_at": "2026-11-07", "combinations_tried": report["tried"], "shuffles": shuffles,
                                    "note": "the owner's index rule on closed day and week trends; any candidate promoted later carries this total; on top of the T-3121 and T-3154 totals"}])


def run_report(work: Path, out: Path, txt: Path, summary: Path | None, record: bool, shuffles: int) -> None:
    bench_rs = (model_bound.benchmark() or {}).get("model_gain_rs_per_trade")
    report: dict = {"label": LABEL, "friction_source": oc.friction_source(), "benchmark_rs_per_trade": bench_rs, "windows": _read(work / "windows.json"), "symbols": {}, "search": {}, "search_all_contracts": {}, "shuffles": shuffles}
    files = sorted((work / "t").glob("*.npz"))
    indexes = [p.stem for p in files if p.stem in INDEXES]
    for name in indexes:
        data = load_symbol(work, name)
        maps, shifts = day_perms(len(data["days"]), shuffles, 54), day_shifts(len(data["days"]), shuffles, 55)
        block: dict = {"sessions": len(data["days"]), "first": ec.from_day(int(data["days"][0])).isoformat(), "last": ec.from_day(int(data["days"][-1])).isoformat(), "setups": {}, "drift": drift_table(data)}
        for key, cfg in PRESETS.items():
            for side_index in range(2):
                for horizon, expiry in product(HORIZONS, EXPIRIES):
                    block["setups"][f"{key}|{SIDES[side_index][1]}|{horizon}|{expiry}"] = read_setup(data, cfg, side_index, horizon, expiry, maps, shifts, bench_rs)
        for side_index in range(2):
            everything = _read(work / "s" / f"{name}_{SIDES[side_index][1]}.json")
            if everything:
                report["search_all_contracts"][f"{name}|{SIDES[side_index][1]}"] = {k: v for k, v in everything.items() if k != "top"} | {"top_5": everything["top"][:5]}
            found = _read(work / "s_far" / f"{name}_{SIDES[side_index][1]}.json")
            if found:
                pick = stable_pick(found["top"])
                report["search"][f"{name}|{SIDES[side_index][1]}"] = {k: v for k, v in found.items() if k != "top"} | {"top_10": found["top"][:10], "stable": pick}
                if pick:
                    cfg = {"line": pick["line"], "tf": pick["tf"], "rule": tuple(pick["rule"]), "st": pick["st"], "rsi": pick["rsi"], "window": tuple(pick["window"])}
                    block["setups"][f"TUNED|{SIDES[side_index][1]}|{pick['horizon']}|{pick['expiry']}"] = read_setup(data, cfg, side_index, pick["horizon"], pick["expiry"], maps, shifts, bench_rs)
        report["symbols"][name] = block
        print(name, flush=True)
    report["stocks"] = stock_pool(work, [p.stem for p in files if p.stem not in INDEXES], bench_rs)
    report["layer_a"] = _read(work / "layer_a.json")
    report["plans"] = _read(work / "plans.json")
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(text_of(report, summary), encoding="utf-8")
    if record:
        write_record(report)


def drift_table(data: dict) -> dict:
    """Every day regardless of trend: the market's drift by hold and clock. Does the clock alone add anything?"""
    out = {}
    for side_index, (side, cp) in enumerate(SIDES):
        for hi, horizon in enumerate(HORIZONS):
            for ei, expiry in enumerate(EXPIRIES):
                y = data["net"][side_index, ei, :, :, hi]
                out[f"{cp}|{horizon}|{expiry}"] = {w: _mean(y[:, (np.array(SLOTS) >= span[0]) & (np.array(SLOTS) <= span[1])]) for w, span in WINDOWS.items()}
            m = data["move"][:, :, hi] * side
            out[f"{cp}|{horizon}|underlying"] = {w: _mean(m[:, (np.array(SLOTS) >= span[0]) & (np.array(SLOTS) <= span[1])]) for w, span in WINDOWS.items()}
    return out


def stock_pool(work: Path, names: list[str], bench_rs) -> dict:
    """Stocks pooled: today's F&O list (survivorship), far contract is the monthly, 45 and 60 minute setups only."""
    if not names:
        return {}
    pool: dict[str, dict] = defaultdict(lambda: {"y": [], "day": [], "every": [], "every_day": []})
    for name in names:
        wait_for_memory()
        data = load_symbol(work, name)
        for key, cfg in PRESETS.items():
            for side_index in range(2):
                days, slots = picks(data, cfg, SIDES[side_index][0])
                for horizon in ("same_day", "1", "2", "3", "5"):
                    hi = HORIZONS.index(horizon)
                    y = data["net"][side_index, 1, :, :, hi]
                    row = pool[f"{key}|{SIDES[side_index][1]}|{horizon}"]
                    row["y"].append(y[days, slots])
                    row["day"].append(data["days"][days])
                    if len(days):
                        common = int(np.bincount(slots, minlength=len(SLOTS)).argmax())
                        row["every"].append(y[:, common])
                        row["every_day"].append(data["days"])
    out = {"label": "today's F&O list (survivorship), every stock pooled, monthly-style contract, one per stock per day", "stocks": len(names), "setups": {}}
    for key, row in pool.items():
        y = np.concatenate(row["y"])
        day = np.concatenate(row["day"])
        every = np.concatenate(row["every"]) if row["every"] else np.array([])
        out["setups"][key] = {**line_of(y, day), "every_day_same_clock_mean": _mean(every)}
    return out


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write_record(report: dict) -> None:
    """One row for the whole search, in its own file, never in the study register (T-3123)."""
    from backtest import trial_ledger
    path = Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl"
    tried = sum((v or {}).get("tried") or 0 for v in report["search_all_contracts"].values())     # the far-only search is a part of these
    trial_ledger.append_jsonl(path, [{"ticket": TICKET, "study": "backtest.tools.owner_method_study", "exploratory": True, "evaluated_at": "2026-11-07", "layer_b_combinations_tried": tried,
                                      "shuffles": report["shuffles"], "note": "any candidate promoted later carries this total; on top of the T-3121 total"}])


def _setup_line(name: str, r: dict) -> str:
    m, u = r.get("modelled") or {}, r.get("underlying") or {}
    c = r.get("controls") or {}
    every, rand = c.get("every_day_same_clock") or {}, c.get("random_times_same_days") or {}
    luck, shift = r.get("luck_days") or {}, r.get("luck_shift") or {}
    kinds = r.get("by_quarter_kind") or {}
    one = r.get("one_at_a_time") or {}
    gap = r.get("gap") or {}
    return (f"  {name}: MODELLED {m.get('mean')} % of premium {m.get('ci95')}, median {m.get('median')}, win {m.get('win_pct')} %, n {m.get('n')}, less benchmark {r.get('modelled_less_benchmark_mean')}; UNDERLYING {u.get('mean')} %. "
            f"Every day same clock {every.get('mean')}, random times same days {rand.get('mean')}. Luck 95 % {luck.get('p95')} (beats {luck.get('beats_95')}), time-shift 95 % {shift.get('p95')} (beats {shift.get('beats_95')}). "
            f"Quarters up {(kinds.get('up') or {}).get('mean')}, sideways {(kinds.get('sideways') or {}).get('mean')}, down {(kinds.get('down') or {}).get('mean')}. "
            f"Worst fall {one.get('worst_fall')} % of one trade's money, losing run {one.get('longest_losing_run')}. Worst next-open {gap.get('worst_loss_held_to_next_open_pct_of_premium')} % on {gap.get('on')}.")


def text_of(report: dict, summary: Path | None) -> str:
    lines = [summary.read_text(encoding="utf-8").rstrip(), ""] if summary and summary.exists() else []
    lines += [report["label"], report["friction_source"], f"Holdout: {report['windows']}", ""]
    for name, block in report["symbols"].items():
        lines.append(f"== {name}: {block['sessions']} sessions, {block['first']} to {block['last']}")
        for key, r in block["setups"].items():
            lines.append(_setup_line(key, r))
        lines.append("")
    lines.append("== THE SEARCH, 15+ day contract (walk-forward, best of the grid against the same search on outcomes moved across days)")
    for key, s in report["search"].items():
        lines.append(f"  {key}: tried {s['tried']}, best {s['best']}, luck typical {s['luck_typical']}, luck 95 % {s['luck_95']}, beats {s['beats_luck_95']}; stable {s['stable']}")
    lines += ["", "== THE SAME SEARCH WITH NEAR CONTRACTS TOO (a small premium and no weekly term structure in the model: leans on a modelled tail, not to be trusted)"]
    for key, s in report["search_all_contracts"].items():
        lines.append(f"  {key}: tried {s['tried']}, best {s['best']}, luck typical {s['luck_typical']}, luck 95 % {s['luck_95']}, beats {s['beats_luck_95']}; top {s['top_5'][:1]}")
    stocks = report.get("stocks") or {}
    if stocks:
        lines += ["", f"== STOCKS: {stocks['label']}, {stocks['stocks']} stocks"]
        lines += [f"  {key}: {row}" for key, row in stocks["setups"].items()]
    plans = report.get("plans") or []
    if plans:
        lines += ["", "== PLANS through the engine's held_exit, MODELLED net % of the money in, 15+ day contract"]
        for case in plans:
            lines.append(f"  {case['symbol']} {case['cfg']} hold {case['horizon']}: " + "; ".join(f"{name} Rs {row.get('rupees_a_trade')} a trade, {row.get('all_rupees_over_all_money_pct')} % of all money (median trade {row.get('median')} %, win {row.get('win_pct')} %, added lots {row.get('added_lots')}, their mean {row.get('added_lot_mean_pct')} %)" for name, row in case["plans"].items()))
    layer_a = report.get("layer_a") or {}
    if layer_a:
        lines += ["", "== " + layer_a["label"], f"  Entry at {layer_a['entry_clock']}, nearest contract near the money per underlying, side and tenor. % of premium, net."]
        lines += [f"  {key}: {row}" for key, row in layer_a["groups"].items()]
        lines += ["", "== THE OWNER'S OWN RECORD, the sample itself, aggregates: 226 legs, 16 sessions, one rising market, chosen by one trader; proves nothing about the future"]
        lines += [f"  {key}: {row}" for key, row in (layer_a.get("owner_record") or {}).items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--build", "--search", "--layer-a", "--plans", "--report", "--record", "--far-only", "--index-rule"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--symbols")
    parser.add_argument("--group")
    parser.add_argument("--shard")
    parser.add_argument("--shuffles", type=int, default=N_SHUFFLES)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--existing", type=Path)
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    symbols = args.symbols.split(",") if args.symbols else None
    if args.build:
        run_build(args.data, args.work, symbols, args.group, args.shard)
    elif args.search:
        run_search(args.work, symbols, args.shuffles, args.far_only)
    elif args.layer_a:
        run_layer_a(args.data, args.work)
    elif args.plans:
        run_plans(args.data, args.work, symbols, json.loads(args.cases.read_text(encoding="utf-8")))
    elif args.index_rule:
        run_index_rule(args.data, args.out, args.txt, args.record, args.shuffles, args.existing)
    elif args.report:
        run_report(args.work, args.out, args.txt, args.summary, args.record, args.shuffles)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
