"""Owner 7 Nov 2026: the EMA 9/20 45-minute breakout on stocks, held 2 and 3 sessions on the monthly, against the same signal closed the same day; and
does the daily turn (daily SuperTrend 7,3 up and daily EMA 9/20 up, read on closed days) help. RESEARCH ONLY, EXPLORATORY: no Kite; read-only on an
after-close copy; development sessions only, cut before any candle exists (``ema_cross_timeframes_study.development_bars``), so no holdout is spent.

The methods are ``owner_method_study``'s (T-3154, T-3165): the premium is MODELLED (``bs_price`` at the engine's modelled IV), an UPPER BOUND
(``backtest.model_bound``, whose benchmark found the model turns stock losses into gains); net of the measured friction table per side and the dated charges;
rupees are per one lot of TODAY's catalogue lot (no dated lots for stocks), so read them with the % of the money. One position at a time per stock, as live.

The universe is today's F&O stocks: stocks that left the list are not here, and no point-in-time list reaches back this far, so SURVIVORSHIP IS IN EVERY
FIGURE; nothing here claims otherwise. A stock is priced on sessions before it had options too.

Two readings of the stock-option expiry week (``ideas.ideas.options.same_day_exit_due``: the E-4 window, physical-settlement delivery margin):
* roll: the first monthly whose E-4 is not before the exit session, so the whole hold is kept (the live rule, ``my_strategies.contracts_for``);
* cut: T-3165's monthly (its last expiry after the exit), closed at the close of the first session inside E-4, so a hold can end early.

The luck test moves whole days with ONE map per shuffle over the shared calendar, so the stocks' common market days stay together; drift stays in the shuffled
figures. A circular time-shift (keeps runs of days) is the harsher reading. The best of all tries is compared with the best of all tries on each shuffle.

    python -m backtest.tools.stock_ema45_hold_study --data <copy> --work <dir> --calendar
    python -m backtest.tools.stock_ema45_hold_study --data <copy> --work <dir> --build --shard k/n
    python -m backtest.tools.stock_ema45_hold_study --work <dir> --report --out <json> --txt <txt> [--summary <txt>] [--record] [--shuffles 200]
"""
from __future__ import annotations

import argparse
import json
import sys
from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from pathlib import Path

import numpy as np

import option_charges as oc
from backtest import ema_cross_cuts as ec
from backtest import model_bound
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import owner_method_study as o
from backtest.tools.setup_search import wait_for_memory
from shared.contracts import indicators as ind
from shared.contracts.option_facts import bs_price
from shared.contracts.strikes import atm_strike

TICKET = "T-3165"     # the owner's follow-up to the index rule; its own ticket number is given when the lead files it
LABEL = ("EXPLORATORY, paper, not advice. Development sessions only, no holdout spent. MODELLED = Black-Scholes premium at the engine's IV, an UPPER BOUND, never a recorded price. "
         "Friction: measured table, 16 sessions of one rising market, not a spread of any earlier year. Universe: today's F&O stocks, so survivorship is in every figure. Rupees: one lot of today's lot size. Every value is a PARAMETER UNDER TEST.")
SIGNAL = {"line": "EMA9/20", "tf": 45, "rule": ("within", 1), "st": False, "rsi": None, "window": (0, 400)}     # the live row: a cross on the last closed 45-minute candle, no volume or Supertrend rule
SLOTS45 = tuple(m for m in o.SLOTS if m % 45 == 0)
PLANS = ("same day", "2 sessions, roll", "3 sessions, roll", "2 sessions, cut", "3 sessions, cut", "2 sessions, roll, first OTM", "3 sessions, roll, first OTM")
HOLDS = {"same day": 0, "2 sessions, roll": 2, "3 sessions, roll": 3, "2 sessions, cut": 2, "3 sessions, cut": 3, "2 sessions, roll, first OTM": 2, "3 sessions, roll, first OTM": 3}
FILTERS = ("no daily rule", "daily up", "daily turned within 3 sessions", "daily turned within 5 sessions", "daily turned within 10 sessions", "daily turned within 5 sessions, 2x volume on the cross day", "daily not up yet")
EVERY_DAY = "control: every session at 11:30, no signal"
EVERY_DAY_SLOT = SLOTS45.index(135)
TURN_VOLUME_LOOKBACK = 20
TURN_VOLUME_MIN = 2.0
ROLLED, CUT = 1, 2      # per cell: the contract is not the first monthly after the entry; the expiry week ended the hold early
EXPIRY_WEEK_SESSIONS = 4     # the E-4 window, ideas.ideas.options.EXPIRY_WEEK_SESSIONS (ideas/tests/test_stock_ema45_hold_rows.py holds the two equal)


# ------------------------------------------------------------------------------------------------- pure parts

def monthlies(expiries: list[date]) -> list[date]:
    """The last expiry of each calendar month."""
    last = {(e.year, e.month): e for e in sorted(expiries)}
    return sorted(last.values())


def sessions_left(calendar: list[date], day: date, expiry: date) -> int:
    """Sessions after ``day`` up to and including ``expiry`` (``options.sessions_to_expiry``'s count); past the calendar's end, weekdays."""
    held = bisect_right(calendar, expiry) - bisect_right(calendar, day)
    if expiry > calendar[-1]:
        held += int(np.busday_count(calendar[-1] + timedelta(days=1), expiry + timedelta(days=1)))
    return held


def roll_plan(days: list[date], i: int, hold: int, expiries: list[date], left) -> tuple[date, int] | None:
    """(contract, exit day index): the first monthly after the exit whose E-4 is not before the exit session, so the whole hold is kept."""
    t = i + hold
    if t >= len(days):
        return None
    expiry = next((e for e in monthlies(expiries) if e > days[t] and left(days[t], e) >= EXPIRY_WEEK_SESSIONS), None)
    return (expiry, t) if expiry else None


def cut_plan(days: list[date], i: int, hold: int, expiries: list[date], left) -> tuple[date, int] | None:
    """(contract, exit day index): the month's last expiry after the exit (T-3165), closed at the first session inside its expiry week (T-1610)."""
    t = i + hold
    if t >= len(days):
        return None
    expiry = o.expiry_choice(expiries, days[i], days[t], "monthly")
    if expiry is None:
        return None
    return expiry, next((j for j in range(i, t + 1) if left(days[j], expiry) <= EXPIRY_WEEK_SESSIONS), t)


def same_day_plan(days: list[date], i: int, expiries: list[date], left, minimum: int) -> tuple[date, int] | None:
    """(contract, exit day index): the route's choice for a same-day idea on a stock: the nearest monthly with ``minimum`` sessions left."""
    expiry = next((e for e in monthlies(expiries) if e >= days[i] and left(days[i], e) >= minimum), None)
    return (expiry, i) if expiry else None


def first_otm(spot: float, step: float) -> float:
    """The call the route buys: the first strike above the spot (``options.choose_contract``)."""
    strike = atm_strike(spot, step)
    return strike if strike > spot else strike + step


def daily_facts(highs, lows, closes, volumes) -> dict[str, np.ndarray]:
    """Per closed day: SuperTrend(7,3) up, EMA 9 above EMA 20, sessions since each turned up, and the volume of the EMA's cross day over its usual."""
    n = len(closes)
    st = ec._floats(ind.supertrend(list(highs), list(lows), list(closes), 7, 3.0)[1])
    fast, slow = ec._floats(ind.ema(list(closes), 9)), ec._floats(ind.ema(list(closes), 20))
    with np.errstate(invalid="ignore"):
        st_up, ema_up = st > 0, fast > slow
    known = np.isfinite(st) & np.isfinite(fast) & np.isfinite(slow)
    volumes = np.asarray(volumes, dtype=float)
    since_st, since_ema, ratio = np.full(n, 99999), np.full(n, 99999), np.full(n, np.nan)
    run_st, run_ema, at_cross = 99999, 99999, np.nan
    for k in range(n):
        run_st = 0 if st_up[k] and (k == 0 or not st_up[k - 1]) else run_st + 1
        if ema_up[k] and (k == 0 or not ema_up[k - 1]):
            run_ema = 0
            usual = volumes[max(0, k - TURN_VOLUME_LOOKBACK):k]
            at_cross = float(volumes[k] / usual.mean()) if len(usual) and usual.mean() > 0 else np.nan
        else:
            run_ema += 1
        since_st[k], since_ema[k], ratio[k] = run_st, run_ema, at_cross
    return {"known": known, "up": known & st_up & ema_up, "since": np.maximum(since_st, since_ema), "ratio": ratio}


def filter_masks(facts: dict[str, np.ndarray], daily_days: list[date], days: list[date]) -> dict[str, np.ndarray]:
    """Per session, each daily rule read on the last day closed before it: nothing of the session itself."""
    at = np.array([bisect_left(daily_days, d) - 1 for d in days])
    good = at >= 0
    pick = lambda name, empty: np.where(good, facts[name][np.maximum(at, 0)], empty)
    known, up, since, ratio = pick("known", False).astype(bool), pick("up", False).astype(bool), pick("since", 99999), pick("ratio", np.nan)
    with np.errstate(invalid="ignore"):
        loud = ratio >= TURN_VOLUME_MIN
    return {FILTERS[0]: np.ones(len(days), dtype=bool), FILTERS[1]: up, FILTERS[2]: up & (since < 3), FILTERS[3]: up & (since < 5), FILTERS[4]: up & (since < 10),
            FILTERS[5]: up & (since < 5) & loud, FILTERS[6]: known & ~up}


def one_at_a_time(days: np.ndarray, slots: np.ndarray, exits: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Indices of the picks taken one position at a time per stock, as live (``family_holds``): the next entry only after the last exit's day. A pick that could
    not be priced takes no position."""
    keep, free = [], -1
    for k, (d, s) in enumerate(zip(days, slots)):
        if d > free and valid[d, s]:
            keep.append(k)
            free = int(exits[d, s])
    return np.array(keep, dtype=np.int64)


def luck_reads(y: np.ndarray, where: np.ndarray, days: np.ndarray, slots: np.ndarray, maps: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(sums, counts) per map: each pick's day, as a shared-calendar position ``where[day]``, is moved by the map and the stock's outcome of that day and slot is read."""
    position = np.full(maps.shape[1] + 1, len(y), dtype=np.int64)     # the shared calendar -> this stock's day; a day it did not trade reads the NaN row
    position[where] = np.arange(len(y))
    padded = np.vstack([y, np.full((1, y.shape[1]), np.nan, dtype=y.dtype)])
    read = padded[position[maps[:, where[days]]], slots]
    good = np.isfinite(read)
    return np.where(good, read, 0.0).sum(axis=1), good.sum(axis=1)


# ------------------------------------------------------------------------------------------------- build

def run_calendar(data: Path, work: Path) -> None:
    ctx, cache, windows, _ = o.load_context(data)
    bars = study.development_bars(cache.bars("5minute", o.INDEX_SPOT_NAMES["NIFTY"]), windows["development"], windows["holdout_from"])
    base, facts = ec.build_base(bars), ec.build_days(bars)
    first = np.searchsorted(base.day, facts.days, "left")
    last = np.append(first[1:], len(base.day)) - 1
    work.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(work / "calendar.npz", days=facts.days, close=base.c[last])
    (work / "windows.json").write_text(json.dumps({"range": windows["range"], "holdout_from": windows["holdout_from"], "short_left_out": windows["short_sessions_left_out"]}), encoding="utf-8")


def build_stock(symbol: str, root: str, ctx, cache, windows: dict, calendar: list[date], target: Path) -> str:
    bars = study.development_bars(cache.bars("5minute", symbol), windows["development"], windows["holdout_from"])
    if len(bars) < 2000:
        return "too few bars"
    base, facts = ec.build_base(bars), ec.build_days(bars)
    day_no = facts.days
    days = [ec.from_day(int(d)) for d in day_no]
    first = np.searchsorted(base.day, day_no, "left")
    last = np.append(first[1:], len(base.day)) - 1
    day_open, day_close = base.o[first], base.c[last]
    tables = o.signal_tables(bars, day_no, facts.open_minute, {SIGNAL["line"]: o.LINES[SIGNAL["line"]]}, (SIGNAL["tf"],))
    cross = o.side_mask(tables, SIGNAL, 1)
    entry = o.entry_table(base, day_no, facts.open_minute)
    holdout = date.fromisoformat(windows["holdout_from"])
    daily = [b for b in cache.daily(symbol) if b.session < holdout]
    daily_days = [b.session for b in daily]
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root, 1, days, daily, daily_days, day_open)
    daily_read = daily_facts([b.high for b in daily], [b.low for b in daily], [b.close for b in daily], [b.volume or 0 for b in daily])
    masks = filter_masks(daily_read, daily_days, days)
    from backtest.core import engine
    minimum = int(engine.load_params()["options"]["min_sessions_to_expiry"])
    left = lambda day, expiry: sessions_left(calendar, day, expiry)
    shape = (len(PLANS), len(days), len(SLOTS45))
    rupees, money, net, stress = (np.full(shape, np.nan, dtype=np.float32) for _ in range(4))
    exits = np.full(shape, -1, dtype=np.int32)
    notes = np.zeros(shape, dtype=np.int8)
    for di, day in enumerate(days):
        if ivs[di] is None or steps[di] is None:
            continue
        months = monthlies(expiries[di])
        plans = [same_day_plan(days, di, expiries[di], left, minimum), roll_plan(days, di, 2, expiries[di], left), roll_plan(days, di, 3, expiries[di], left),
                 cut_plan(days, di, 2, expiries[di], left), cut_plan(days, di, 3, expiries[di], left), roll_plan(days, di, 2, expiries[di], left), roll_plan(days, di, 3, expiries[di], left)]
        for si, minutes in enumerate(SLOTS45):
            spot = entry[di, o.SLOTS.index(minutes)]
            if not np.isfinite(spot):
                continue
            at_in = o.at_clock(day, minutes)
            for pi, name in enumerate(PLANS):
                plan = plans[pi]
                if plan is None:
                    continue
                expiry, xi = plan
                out_spot = day_close[xi]
                if not np.isfinite(out_spot) or ivs[xi] is None:
                    continue
                expiry_at = pricing.expiry_at(expiry)   # T-3597: the stock option instant
                at_out = min(o.at_clock(days[xi], o.session_minutes(days[xi])), expiry_at)
                strike = first_otm(float(spot), steps[di]) if name.endswith("OTM") else atm_strike(float(spot), steps[di])
                p_in = bs_price(float(spot), strike, o.years_between(expiry_at, at_in), o.sigma_at(ivs[di], float(spot)), pricing.rate, "CE")
                if p_in < o.MIN_ENTRY_PREMIUM:
                    continue
                p_out = bs_price(float(out_spot), strike, o.years_between(expiry_at, at_out), o.sigma_at(ivs[xi], float(out_spot)), pricing.rate, "CE")
                got = pricing.net(p_in, p_out, day, at_in, at_out, strike, float(spot), float(out_spot), "CE", lot_of(day, expiry))   # T-3607: the lot known at entry
                if got is None:
                    continue
                net[pi, di, si], rupees[pi, di, si], money[pi, di, si], stress[pi, di, si] = got
                exits[pi, di, si] = xi
                first_month = next((e for e in months if e > day), None)
                notes[pi, di, si] = (ROLLED if expiry != first_month else 0) + (CUT if xi < di + HOLDS[name] else 0)
    temp = target.with_suffix(".tmp.npz")
    np.savez_compressed(temp, days=day_no, close=day_close, cross=cross[:, [o.SLOTS.index(m) for m in SLOTS45]], rupees=rupees, money=money, net=net, stress=stress, exits=exits, notes=notes,
                        **{f"f{k}": masks[name] for k, name in enumerate(FILTERS)})
    temp.replace(target)
    return "built"


def run_build(data: Path, work: Path, shard: str | None, symbols: list[str] | None) -> None:
    ctx, cache, windows, root = o.load_context(data)
    from backtest.core import file_name
    with np.load(work / "calendar.npz") as held:
        calendar = [ec.from_day(int(d)) for d in held["days"]]
    target = work / "t"
    target.mkdir(parents=True, exist_ok=True)
    wanted = [n for n in study.universe(cache, root) if n[2] == 1 and (not symbols or file_name(n[0]) in symbols)]
    for symbol, root_name, _ in study.shard_of(wanted, shard):
        path = target / f"{file_name(symbol)}.npz"
        if path.exists():
            continue
        wait_for_memory()
        print(symbol, build_stock(symbol, root_name, ctx, cache, windows, calendar, path), flush=True)


# ------------------------------------------------------------------------------------------------- report

def read_pool(rows: dict[str, np.ndarray], market_words: np.ndarray, bench: float | None) -> dict:
    """Rupees a lot first: mean, median, total; % of the money; win %; falling quarters; worst trade; worst fall of the running total; each year."""
    if not len(rows["rupees"]):
        return {"n": 0}
    order = np.argsort(rows["where"], kind="stable")
    rupees, net, money, stress = rows["rupees"][order], rows["net"][order], rows["money"][order], rows["stress"][order]
    where, stock, notes = rows["where"][order], rows["stock"][order], rows["notes"][order]
    own = rows["own_words"][order]
    total = np.cumsum(rupees.astype(np.float64))
    wins = rupees > 0
    worst = int(rupees.argmin())
    calendar = rows["calendar"]
    years = np.array([calendar[int(g)].year for g in where])
    words = market_words[where]
    per_stock = [float(rupees[stock == s].sum()) for s in np.unique(stock)]
    biggest = np.sort(rupees)[::-1]
    out = {"n": int(len(rupees)), "stocks": len(per_stock), "stocks_net_positive_pct": round(100 * float(np.mean(np.array(per_stock) > 0)), 1),
           "rupees_mean": round(float(rupees.mean())), "rupees_median": round(float(np.median(rupees))), "rupees_total": round(float(total[-1])),
           "rupees_mean_without_best_1_pct": round(float(biggest[max(1, len(biggest) // 100):].mean())) if len(biggest) > 1 else None,
           "pct_mean": round(float(net.mean()), 2), "pct_median": round(float(np.median(net)), 2), "pct_stressed": round(float(stress.mean()), 2), "money_mean": round(float(money.mean())),
           "win_pct": round(100 * float(wins.mean()), 1), "avg_win": round(float(rupees[wins].mean())) if wins.any() else None, "avg_loss": round(float(rupees[~wins].mean())) if (~wins).any() else None,
           "worst_trade": {"rupees": round(float(rupees[worst])), "pct": round(float(net[worst]), 1), "stock": rows["names"][int(stock[worst])], "entered": calendar[int(where[worst])].isoformat()},
           "worst_fall_rupees": round(float((total - np.maximum.accumulate(np.concatenate(([0.0], total)))[1:]).min())),
           "rolled_pct": round(100 * float(((notes & ROLLED) > 0).mean()), 1), "cut_short_pct": round(100 * float(((notes & CUT) > 0).mean()), 1),
           "nifty_quarters": {w: {"n": int((words == w).sum()), "rupees_mean": round(float(rupees[words == w].mean())) if (words == w).any() else None, "pct_mean": round(float(net[words == w].mean()), 2) if (words == w).any() else None} for w in ("up", "sideways", "down")},
           "own_quarters": {w: {"n": int((own == w).sum()), "rupees_mean": round(float(rupees[own == w].mean())) if (own == w).any() else None} for w in ("up", "sideways", "down")},
           "years": {int(y): {"n": int((years == y).sum()), "rupees_mean": round(float(rupees[years == y].mean())), "pct_mean": round(float(net[years == y].mean()), 2)} for y in np.unique(years)}}
    if bench is not None:
        out["rupees_mean_less_benchmark"] = round(float(rupees.mean()) - bench)
    return out


def run_report(work: Path, out: Path, txt: Path, summary: Path | None, record: bool, shuffles: int) -> None:
    bench = (model_bound.benchmark() or {}).get("model_gain_rs_per_trade")
    with np.load(work / "calendar.npz") as held:
        cal_no, cal_close = held["days"], held["close"]
    calendar = [ec.from_day(int(d)) for d in cal_no]
    market_words = o.quarter_words(cal_close, calendar)
    maps = o.day_perms(len(cal_no), shuffles, 3187)
    shifts = o.day_shifts(len(cal_no), shuffles, 3188)
    keys = [(f, p) for f in FILTERS + (EVERY_DAY,) for p in range(len(PLANS))]
    gather: dict[tuple, dict[str, list]] = {k: {n: [] for n in ("rupees", "net", "money", "stress", "where", "stock", "notes", "own_words")} for k in keys}
    luck = {k: {"map_sum": np.zeros(shuffles), "map_n": np.zeros(shuffles), "shift_sum": np.zeros(shuffles), "shift_n": np.zeros(shuffles)} for k in keys}
    names: list[str] = []
    cross_days = priced = 0
    for path in sorted((work / "t").glob("*.npz")):
        wait_for_memory()
        with np.load(path) as held:
            data = {k: held[k] for k in held.files}
        stock = len(names)
        names.append(path.stem)
        where = np.searchsorted(cal_no, data["days"])
        inside = (where < len(cal_no)) & (cal_no[np.minimum(where, len(cal_no) - 1)] == data["days"])
        if not inside.all():     # a stock's session the shared calendar left out (a short special session)
            for name in ("days", "close", "cross", *(f"f{k}" for k in range(len(FILTERS)))):
                data[name] = data[name][inside]
            for name in ("rupees", "money", "net", "stress", "exits", "notes"):
                data[name] = data[name][:, inside, :]
            kept = np.nonzero(inside)[0]
            lookup = np.full(len(inside), -1)
            lookup[kept] = np.arange(len(kept))
            data["exits"] = np.where(data["exits"] >= 0, lookup[np.maximum(data["exits"], 0)], -1)
            where = where[inside]
        own_words = o.quarter_words(data["close"], [ec.from_day(int(d)) for d in data["days"]])
        cross_days += int(data["cross"].any(axis=1).sum())
        for key in keys:
            filt, pi = key
            if filt == EVERY_DAY:
                pick_days, pick_slots = np.arange(len(data["days"])), np.full(len(data["days"]), EVERY_DAY_SLOT)
            else:
                mask = data["cross"] & data[f"f{FILTERS.index(filt)}"][:, None]
                pick_days = np.nonzero(mask.any(axis=1))[0]
                pick_slots = mask[pick_days].argmax(axis=1)
            y = data["rupees"][pi]
            keep = one_at_a_time(pick_days, pick_slots, data["exits"][pi], np.isfinite(y))
            if not len(keep):
                continue
            d, s = pick_days[keep], pick_slots[keep]
            row = gather[key]
            for name, table in (("rupees", y), ("net", data["net"][pi]), ("money", data["money"][pi]), ("stress", data["stress"][pi]), ("notes", data["notes"][pi])):
                row[name].append(table[d, s])
            row["where"].append(where[d])
            row["stock"].append(np.full(len(d), stock))
            row["own_words"].append(own_words[d])
            priced += filt == FILTERS[0] and pi == 0 and len(d)
            for prefix, table in (("map", maps), ("shift", shifts)):
                sums, counts = luck_reads(y, where, d, s, table)
                luck[key][f"{prefix}_sum"] += sums
                luck[key][f"{prefix}_n"] += counts
        print(path.stem, flush=True)
    report: dict = {"label": LABEL, "friction_source": oc.friction_source(), "benchmark_rs_per_trade": bench, "shuffles": shuffles, "windows": json.loads((work / "windows.json").read_text(encoding="utf-8")),
                    "stocks": len(names), "sessions": len(cal_no), "days_with_a_cross": cross_days, "rows": {}}
    best_real, best_map, best_shift = -np.inf, np.full(shuffles, -np.inf), np.full(shuffles, -np.inf)
    for key in keys:
        filt, pi = key
        row = gather[key]
        if not row["rupees"]:
            report["rows"][f"{filt} | {PLANS[pi]}"] = {"n": 0}
            continue
        joined = {k: np.concatenate(v) for k, v in row.items()}
        joined.update(names=names, calendar=calendar)
        line = read_pool(joined, market_words, bench)
        with np.errstate(invalid="ignore", divide="ignore"):
            on_map, on_shift = luck[key]["map_sum"] / luck[key]["map_n"], luck[key]["shift_sum"] / luck[key]["shift_n"]
        line["luck_days"] = {"typical": o._quant(on_map, 0.5), "p95": o._quant(on_map, 0.95), "beats_95": bool(line["rupees_mean"] > np.nanquantile(on_map, 0.95))}
        line["luck_shift"] = {"typical": o._quant(on_shift, 0.5), "p95": o._quant(on_shift, 0.95), "beats_95": bool(line["rupees_mean"] > np.nanquantile(on_shift, 0.95))}
        report["rows"][f"{filt} | {PLANS[pi]}"] = line
        if filt != EVERY_DAY:
            best_real = max(best_real, line["rupees_mean"])
            best_map, best_shift = np.fmax(best_map, on_map), np.fmax(best_shift, on_shift)
    report["tried"] = len(FILTERS) * len(PLANS)
    report["search"] = {"best_real": round(float(best_real)), "best_on_moved_days": {"typical": o._quant(best_map, 0.5), "p95": o._quant(best_map, 0.95)}, "best_on_shifted_days": {"typical": o._quant(best_shift, 0.5), "p95": o._quant(best_shift, 0.95)}}
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(text_of(report, summary), encoding="utf-8")
    if record:
        from backtest import trial_ledger
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl",
                                  [{"ticket": TICKET, "study": "backtest.tools.stock_ema45_hold_study", "exploratory": True, "evaluated_at": "2026-11-07", "combinations_tried": report["tried"], "shuffles": shuffles,
                                    "note": "the stock EMA 9/20 45-minute breakout held on the monthly, with and without the daily turn; any candidate promoted later carries this total; on top of the T-3121, T-3154 and T-3165 totals"}])


def line_of(key: str, r: dict) -> str:
    if not r.get("n"):
        return f"  {key}: no trades"
    w, q, a, b = r["worst_trade"], r["nifty_quarters"], r["luck_days"], r["luck_shift"]
    return (f"  {key}: {r['n']} trades on {r['stocks']} stocks; Rs {r['rupees_mean']} a lot (median {r['rupees_median']}; without the best 1 % of trades {r['rupees_mean_without_best_1_pct']}; less benchmark {r.get('rupees_mean_less_benchmark')}), "
            f"{r['pct_mean']} % of Rs {r['money_mean']} (median {r['pct_median']} %, stressed {r['pct_stressed']} %), wins {r['win_pct']} %; NIFTY's falling quarters Rs {q['down']['rupees_mean']} on {q['down']['n']}, rising Rs {q['up']['rupees_mean']} on {q['up']['n']}; "
            f"the stock's own falling quarters Rs {r['own_quarters']['down']['rupees_mean']} on {r['own_quarters']['down']['n']}; worst trade Rs {w['rupees']} ({w['pct']} %, {w['stock']} {w['entered']}), worst fall Rs {r['worst_fall_rupees']}; "
            f"stocks net up {r['stocks_net_positive_pct']} %; next month's contract {r['rolled_pct']} %, cut short {r['cut_short_pct']} %; luck moved days typical Rs {a['typical']}, 95 % Rs {a['p95']}, {'beats it' if a['beats_95'] else 'does not beat it'}; "
            f"time-shift typical Rs {b['typical']}, 95 % Rs {b['p95']}, {'beats it' if b['beats_95'] else 'does not beat it'}")


def text_of(report: dict, summary: Path | None) -> str:
    lines = [summary.read_text(encoding="utf-8").rstrip(), ""] if summary and summary.exists() else []
    search = report["search"]
    lines += [report["label"], f"Friction: {report['friction_source']}", f"Benchmark to take off: Rs {report['benchmark_rs_per_trade']} a trade", f"Sessions {report['windows']['range']}, holdout from {report['windows']['holdout_from']} not read; {report['stocks']} stocks; {report['days_with_a_cross']} stock days with a cross",
              f"Combinations tried: {report['tried']}; luck: {report['shuffles']} maps. Best try Rs {search['best_real']} a lot; best on moved days {search['best_on_moved_days']}; best on shifted days {search['best_on_shifted_days']}", ""]
    for filt in FILTERS + (EVERY_DAY,):
        lines.append(f"== {filt}")
        lines += [line_of(k.split(" | ")[1], r) for k, r in report["rows"].items() if k.split(" | ")[0] == filt]
        lines.append("")
    first = report["rows"].get(f"{FILTERS[0]} | {PLANS[1]}") or {}
    if first.get("n"):
        lines += ["Each year, no daily rule, 2 sessions, roll:"] + [f"  {y}: {v}" for y, v in first["years"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--calendar", "--build", "--report", "--record"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--shard")
    parser.add_argument("--symbols")
    parser.add_argument("--shuffles", type=int, default=o.N_SHUFFLES)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.calendar:
        run_calendar(args.data, args.work)
    elif args.build:
        run_build(args.data, args.work, args.shard, args.symbols.split(",") if args.symbols else None)
    elif args.report:
        run_report(args.work, args.out, args.txt, args.summary, args.record, args.shuffles)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
