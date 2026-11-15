"""T-3226 (owner 8 Nov 2026): the flag and pole pattern, bull and bear flags. The 7 Nov momentum study found plain runs of 3-4 big candles stall; a
flag adds a pause and a breakout of the pause, which is what this tests. RESEARCH ONLY, EXPLORATORY: no Kite, nothing here changes a live rule, alert or
service; read-only on an after-close copy.

Every reading, rule, control and the pass bar come from the pre-registration ``backtest/studies/t3226_flag_pole_preregistration.json`` (committed before
any event or outcome was computed; its sha256 is the config version). Definition sources: Bulkowski, "Bulkowski on Flags" (thepatternsite.com/flags.html)
and StockCharts ChartSchool "Flag, Pennant", both retrieved 2026-11-08 (URLs in the file).

Development sessions only (``ema_cross_timeframes_study.study_windows`` / ``development_bars``); the holdout is never read. The one exception is
``--illustrate``: after the readings are frozen it reads one named stock's bars of a named recent window to say on which days they fire; it scores nothing.

Two figures, never mixed: UNDERLYING (the share's or index's move, after one futures round trip from costs.yaml) and MODELLED premium (Black-Scholes at
the engine's IV, an UPPER BOUND, ``momentum_continuation_study.price_one``). Universe: today's F&O stocks (SURVIVORSHIP in every figure) and NIFTY 50,
NIFTY BANK.

    python -m backtest.tools.flag_pole_study --data <copy> --work <dir> --events [--workers 6]
    python -m backtest.tools.flag_pole_study --data <copy> --work <dir> --premium [--workers 6]
    python -m backtest.tools.flag_pole_study --data <copy> --work <dir> --report --out <json> --txt <txt> [--record]
    python -m backtest.tools.flag_pole_study --data <copy> --work <dir> --illustrate --symbol M&M --since 2026-09-01 --out <json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import random
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from backtest import ema_cross_cuts as ec
from backtest.tools import study_resources
from backtest.core.data import resample
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import momentum_continuation_study as mc
from backtest.tools import owner_method_study as o
from backtest.tools import stock_ema45_hold_study as hold
from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
from shared.contracts import indicators as ind

TICKET = "T-3226"
STUDY = "backtest.tools.flag_pole_study"
PREREG_PATH = Path(__file__).resolve().parents[1] / "studies" / "t3226_flag_pole_preregistration.json"
PREREG = json.loads(PREREG_PATH.read_text(encoding="utf-8"))
TFS = ("day", "15minute", "video", "video_trend")      # video: the owner's video set (day candles, bull only); video_trend: with his monthly trend filter
SIDES = ((1, "CE", "bull"), (-1, "PE", "bear"))
READINGS = tuple((k, r) for k in PREREG["readings"]["K_atr"] for r in PREREG["readings"]["R_max_retracement"])
CENTRAL = (PREREG["readings"]["central"]["K_atr"], PREREG["readings"]["central"]["R_max_retracement"])
PREMIUM_HOLDS = (1, 2, 3)
CONTROL_HOLDS = (1, 2, 3, 4)                     # day controls: next open to the close +h (4: the video set's time exit)
TRADE_HOLD = {"day": 3, "15minute": 1, "video": 4, "video_trend": 4}     # time exit, sessions after the breakout day (pre-registration)
VIDEO = PREREG["video_set"]
VIDEO_FLAG_BARS, VIDEO_SPAN = (2, 15), 20       # flag bars; breakout bar - the pole's low bar at most this many candles
PIVOT_STRENGTH, NEAR_HIGH = 2, 0.90             # months each side of a monthly pivot high; close at least this share of the stored-history high
INDEX_ROOTS = ("NIFTY", "BANKNIFTY")
SEED = 3226
MIN_T, MIN_EXCESS_T = 3.0, 2.0
LABEL = ("EXPLORATORY, paper, not advice. Development sessions only, no holdout spent. UNDERLYING after one futures round trip (costs.yaml); MODELLED = "
         "Black-Scholes premium at the engine's IV, an UPPER BOUND, never a recorded price. Universe: today's F&O stocks, so survivorship is in every figure. "
         "Every value is a PARAMETER UNDER TEST.")


def config_version() -> str:
    return hashlib.sha256(PREREG_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- pure: the pattern and the trade

def slope(y) -> float:
    """Least-squares slope of ``y`` against 0..n-1."""
    y = np.asarray(y, dtype=float)
    x = np.arange(len(y), dtype=float)
    x -= x.mean()
    return float((x * (y - y.mean())).sum() / (x * x).sum())


def find_flags(highs, lows, closes, atr, pole_bars: int, flag_min: int, flag_max: int, k_atr: float, r_max: float) -> list[dict]:
    """Bull flags on one series (a bear flag: call with the mirrored series, see ``mirrored``). One row per breakout bar ``k``: the pole top bar ``p``,
    the pole height ``H``, the flag's high (the breakout level) and low (the stop). Reads only bars up to ``k``."""
    h, l, c, a = (np.asarray(x, dtype=float) for x in (highs, lows, closes, atr))
    n, found = len(h), {}
    for p in range(pole_bars, n - 1):
        w0 = p - pole_bars + 1
        top = h[p]
        if not np.isfinite(a[w0 - 1]) or top < h[w0:p + 1].max():
            continue
        j = w0 + int(np.argmin(l[w0:p + 1]))
        height = top - l[j]
        if j >= p or height < k_atr * a[w0 - 1]:
            continue
        floor = top - r_max * height
        for k in range(p + 1, min(n, p + flag_max + 2)):
            length = k - p - 1
            if length >= 1:
                flag_high = h[p + 1:k].max()
                if c[k] > flag_high:
                    if length >= flag_min and slope(c[p + 1:k]) <= 0:
                        found[k] = {"k": k, "p": p, "j": j, "H": float(height), "flag_high": float(flag_high), "flag_low": float(l[p + 1:k].min()), "length": length}
                    break
            if h[k] > top or l[k] < floor:
                break
    return [found[k] for k in sorted(found)]


def mirrored(opens, highs, lows, closes):
    """The bear side as a bull series: prices negated, highs and lows swapped."""
    return -np.asarray(opens, float), -np.asarray(lows, float), -np.asarray(highs, float), -np.asarray(closes, float)


def walk_trade(opens, highs, lows, closes, start: int, last: int, stop: float, target: float) -> tuple[float, int, str] | None:
    """A long from ``opens[start]`` (a bear trade: the mirrored series): (exit price, exit bar, STOP / TARGET / TIME). Stop first on a bar that reaches
    both; a later bar opening through a level exits at that open; an entry already through the stop or the target is no trade (None)."""
    entry = opens[start]
    if not (stop < entry < target):
        return None
    for t in range(start, last + 1):
        if t > start:
            if opens[t] <= stop:
                return float(opens[t]), t, "STOP"
            if opens[t] >= target:
                return float(opens[t]), t, "TARGET"
        if lows[t] <= stop:
            return float(stop), t, "STOP"
        if highs[t] >= target:
            return float(target), t, "TARGET"
    return float(closes[last]), last, "TIME"


def monthly_trend_up(sessions: list[date], highs, closes, strength: int = PIVOT_STRENGTH, near: float = NEAR_HIGH) -> np.ndarray:
    """The video's filter per day: the last CONFIRMED monthly pivot high (above the highs of ``strength`` months each side, the later ones complete before
    this day's month) is the highest month high of all months up to it, and this day's close is at least ``near`` x the highest day high so far."""
    keys = [(d.year, d.month) for d in sessions]
    order = list(dict.fromkeys(keys))
    m_of = {k: i for i, k in enumerate(order)}
    mh = np.full(len(order), -np.inf)
    for k, h in zip(keys, highs):
        mh[m_of[k]] = max(mh[m_of[k]], h)
    pivot = [s0 >= strength and s0 + strength < len(order) and all(mh[s0] > mh[x] for x in range(s0 - strength, s0 + strength + 1) if x != s0)
             for s0 in range(len(order))]
    best_so_far = np.maximum.accumulate(mh)
    running = np.maximum.accumulate(np.asarray(highs, dtype=float))
    out = np.zeros(len(sessions), dtype=bool)
    for i, k in enumerate(keys):
        mi = m_of[k]
        last = next((m for m in range(mi - strength - 1, -1, -1) if pivot[m]), None)
        out[i] = last is not None and mh[last] >= best_so_far[last] and closes[i] >= near * running[i]
    return out


def market_word(day_sign: float, week_sign: float) -> str:
    if day_sign == week_sign == 1:
        return "up"
    if day_sign == week_sign == -1:
        return "down"
    return "mixed"


def consecutive(cal_pos: dict[int, int], days, i: int, h: int) -> bool:
    """days[i + h] is the h-th calendar session after days[i]."""
    if i + h >= len(days):
        return False
    a, b = cal_pos.get(int(days[i])), cal_pos.get(int(days[i + h]))
    return a is not None and b is not None and b - a == h


# ------------------------------------------------------------------------------------------------- events of one symbol

def day_events(sym: str, daily: list, cal_pos: dict[int, int], banded: np.ndarray | None) -> tuple[list[dict], dict]:
    """Day-candle flags of one symbol (every reading, both sides) and the per-day moves its controls need."""
    tf = PREREG["timeframes"]["day"]
    days = np.array([ec.to_day(b.session) for b in daily])
    op, hi, lo, cl = (np.array([getattr(b, f) for b in daily], dtype=float) for f in ("open", "high", "low", "close"))
    atr = mc._floats(ind.atr(list(hi), list(lo), list(cl), tf["atr_period"]))
    n = len(days)
    moves = np.full((len(CONTROL_HOLDS), n), np.nan, dtype=np.float32)      # gross % long, next open to close +h, keyed by the signal day
    for i in range(n - 1):
        if not consecutive(cal_pos, days, i, 1) or (banded is not None and (banded[i] or banded[i + 1])):
            continue
        for hk, h in enumerate(CONTROL_HOLDS):
            if consecutive(cal_pos, days, i, h):
                moves[hk, i] = (cl[i + h] / op[i + 1] - 1) * 100
    events = []
    for side, cp, word in SIDES:
        so, sh, sl, sc = (op, hi, lo, cl) if side == 1 else mirrored(op, hi, lo, cl)
        for k_atr, r_max in READINGS:
            for f in find_flags(sh, sl, sc, atr, tf["pole_bars"], tf["flag_bars"][0], tf["flag_bars"][1], k_atr, r_max):
                k = f["k"]
                hold_n = TRADE_HOLD["day"]
                if not consecutive(cal_pos, days, k, hold_n) or (banded is not None and (banded[k] or banded[k + 1])):
                    continue
                target = f["flag_high"] + f["H"]
                got = walk_trade(so, sh, sl, sc, k + 1, k + hold_n, f["flag_low"], target)
                ev = {"tf": "day", "side": side, "cp": cp, "reading": (k_atr, r_max), "sym": sym, "day": int(days[k]), "entry_day": int(days[k + 1]),
                      "minute": 0, "spot": float(op[k + 1]), "H_pct": f["H"] / abs(sc[k]) * 100, "length": f["length"],
                      "moves": {h: side * float(moves[hk, k]) for hk, h in enumerate(PREMIUM_HOLDS)},
                      "exits": {h: (int(days[k + h]), float(cl[k + h])) for h in PREMIUM_HOLDS if consecutive(cal_pos, days, k, h)}}
                if got is None:
                    ev["trade"] = None
                else:
                    price, t, outcome = got
                    ev["trade"] = side * (price / so[k + 1] - 1) * 100     # mirrored prices divide to the real ratio
                    ev["outcome"], ev["exit_day"] = outcome, int(days[t])
                events.append(ev)
    trend = monthly_trend_up([b.session for b in daily], hi, cl)
    hold_n = TRADE_HOLD["video"]
    for k_atr, r_max in READINGS:          # the video set: bull only, flag up to 15 bars, all within 20 candles, stop 1 ATR under the flag low, 4 sessions
        for f in find_flags(hi, lo, cl, atr, tf["pole_bars"], VIDEO_FLAG_BARS[0], VIDEO_FLAG_BARS[1], k_atr, r_max):
            k = f["k"]
            if k - f["j"] > VIDEO_SPAN or not np.isfinite(atr[k]) or not consecutive(cal_pos, days, k, hold_n) or (banded is not None and (banded[k] or banded[k + 1])):
                continue
            got = walk_trade(op, hi, lo, cl, k + 1, k + hold_n, f["flag_low"] - atr[k], f["flag_high"] + f["H"])
            for tf_name in ("video", "video_trend") if trend[k] else ("video",):
                ev = {"tf": tf_name, "side": 1, "cp": "CE", "reading": (k_atr, r_max), "sym": sym, "day": int(days[k]), "entry_day": int(days[k + 1]),
                      "minute": 0, "spot": float(op[k + 1]), "H_pct": f["H"] / cl[k] * 100, "length": f["length"],
                      "moves": {h: float(moves[hk, k]) for hk, h in enumerate(PREMIUM_HOLDS)},
                      "exits": {h: (int(days[k + h]), float(cl[k + h])) for h in PREMIUM_HOLDS}, "trade": None}
                if got is not None:
                    ev["trade"], ev["outcome"], ev["exit_day"] = (got[0] / op[k + 1] - 1) * 100, got[2], int(days[got[1]])
                events.append(ev)
    return events, {"days": days, "open": op, "close": cl, "moves": moves}


def intraday_events(sym: str, bars5: list, cal_pos: dict[int, int], banded_days: set[int]) -> list[dict]:
    """15-minute flags of one symbol (every reading, both sides), entered at the next 5-minute open of the same session, with the same name's every-clock
    control of that day."""
    tf = PREREG["timeframes"]["15minute"]
    base, facts = ec.build_base(bars5), ec.build_days(bars5)
    day_no = facts.days
    first = np.searchsorted(base.day, day_no, "left")
    last_of = np.append(first[1:], len(base.day)) - 1
    day_close = base.c[last_of]
    grid = o.entry_table(base, day_no, facts.open_minute)
    pos_of = {int(d): i for i, d in enumerate(day_no)}
    rows = resample(bars5, 15)
    ts, day15 = ec.stamps(rows)
    op, hi, lo, cl = (np.array([getattr(b, f) for b in rows], dtype=float) for f in ("open", "high", "low", "close"))
    atr = mc._floats(ind.atr(list(hi), list(lo), list(cl), tf["atr_period"]))
    m_o, m_h, m_l, m_c = base.o, base.h, base.l, base.c
    holds = tf["fixed_horizons_sessions"]
    events = []
    for side, cp, word in SIDES:
        so, sh, sl, sc = (op, hi, lo, cl) if side == 1 else mirrored(op, hi, lo, cl)
        bo, bh, bl, bc = (m_o, m_h, m_l, m_c) if side == 1 else mirrored(m_o, m_h, m_l, m_c)
        for k_atr, r_max in READINGS:
            for f in find_flags(sh, sl, sc, atr, tf["pole_bars"], tf["flag_bars"][0], tf["flag_bars"][1], k_atr, r_max):
                k = f["k"]
                d = int(day15[k])
                if d in banded_days or d not in pos_of:
                    continue
                e = int(np.searchsorted(base.ts, ts[k] + 15, "left"))
                if e >= len(base.ts) or base.day[e] != d:
                    events.append({"tf": "15minute", "side": side, "cp": cp, "reading": (k_atr, r_max), "sym": sym, "day": d, "dropped": "last candle"})
                    continue
                di = pos_of[d]
                entry = float(m_o[e])
                ev = {"tf": "15minute", "side": side, "cp": cp, "reading": (k_atr, r_max), "sym": sym, "day": d, "entry_day": d,
                      "minute": int(ec.clock(base.ts[e]) - facts.open_minute[di]), "spot": entry, "H_pct": f["H"] / abs(sc[k]) * 100, "length": f["length"],
                      "moves": {}, "control": {}, "exits": {}, "slots": [float(x) for x in grid[di]]}
                for h in holds:
                    if h == 0 or consecutive(cal_pos, day_no, di, h):
                        out = float(day_close[di + h])
                        ev["moves"][h] = side * (out / entry - 1) * 100
                        with np.errstate(invalid="ignore"):
                            ev["control"][h] = side * float(np.nanmean(out / grid[di] - 1)) * 100
                        if h:
                            ev["exits"][h] = (int(day_no[di + h]), out)
                hold_n = TRADE_HOLD["15minute"]
                if consecutive(cal_pos, day_no, di, hold_n):
                    got = walk_trade(bo, bh, bl, bc, e, int(last_of[di + hold_n]), f["flag_low"], f["flag_high"] + f["H"])
                    ev["trade"] = None if got is None else side * ((side * got[0]) / entry - 1) * 100
                    if got is not None:
                        ev["outcome"] = got[2]
                    ev["trade_control"] = ev["control"].get(hold_n)
                events.append(ev)
    return events


# ------------------------------------------------------------------------------------------------- workers

_CTX: dict = {}


def _init(data: str) -> None:
    study.lower_priority()
    ctx, cache, windows, root = o.load_context(Path(data))
    dev = sorted(windows["development"])
    _CTX.update(ctx=ctx, cache=cache, windows=windows, root=root, cal_pos={ec.to_day(date.fromisoformat(s)): i for i, s in enumerate(dev)},
                calendar=[date.fromisoformat(s) for s in dev])


def _dev_daily(symbol: str) -> list:
    w = _CTX["windows"]
    holdout = date.fromisoformat(w["holdout_from"])
    return [b for b in _CTX["cache"].daily(symbol) if b.session < holdout and b.session.isoformat() in w["development"]]


def _events_job(job: tuple) -> str:
    symbol, root_name, group, target = job
    from backtest.tools.setup_search import wait_for_memory
    wait_for_memory()
    daily = _dev_daily(symbol)
    if len(daily) < 60:
        return f"{symbol} too few days"
    banded = None if group == 0 else mc.price_banded([b.high for b in daily], [b.low for b in daily], [b.close for b in daily])
    d_events, d_table = day_events(symbol, daily, _CTX["cal_pos"], banded)
    banded_days = set() if banded is None else {ec.to_day(b.session) for b, x in zip(daily, banded) if x}
    w = _CTX["windows"]
    bars5 = study.development_bars(_CTX["cache"].bars("5minute", symbol), w["development"], w["holdout_from"])
    i_events = intraday_events(symbol, bars5, _CTX["cal_pos"], banded_days) if len(bars5) >= 2000 else []
    tmp = Path(target).with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps({"symbol": symbol, "root": root_name, "group": group, "events": d_events + i_events, "daily": d_table}))
    tmp.replace(target)
    return f"{symbol} {len(d_events)} day, {len(i_events)} 15-minute"


def _premium_job(job: tuple) -> str:
    """Price one symbol's requests: (key, cp, entry day, minute, spot, {h: (exit day, exit close)})."""
    symbol, root_name, group, requests, target = job
    from backtest.tools.setup_search import wait_for_memory
    wait_for_memory()
    ctx, cache, calendar = _CTX["ctx"], _CTX["cache"], _CTX["calendar"]
    daily = _dev_daily(symbol)
    sessions = [b.session for b in daily]
    open_of = {b.session: b.open for b in daily}
    needed = sorted({ec.from_day(r[2]) for r in requests} | {ec.from_day(x[0]) for r in requests for x in r[5].values()})
    needed = [d for d in needed if d in open_of]
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root_name, group, needed, daily, sessions, np.array([open_of[d] for d in needed]))
    at = {d: i for i, d in enumerate(needed)}
    left = lambda day, expiry: hold.sessions_left(calendar, day, expiry)
    out = {}
    for key, cp, entry_day, minute, spot, exits in requests:
        day = ec.from_day(entry_day)
        if day not in at or ivs[at[day]] is None or steps[at[day]] is None:
            continue
        i = at[day]
        at_in = o.at_clock(day, minute)
        for h, (exit_no, exit_close) in exits.items():
            t_day = ec.from_day(exit_no)
            if t_day not in at or ivs[at[t_day]] is None:
                continue
            span = _hold_days(day, t_day, calendar)
            expiry = mc.contract_of(1, group == 0, span, 0, len(span) - 1, expiries[i], left)
            if expiry is None:
                continue
            got = {}
            mc.price_one(lambda sd, a, b, c_, d: got.__setitem__(sd, (float(a), float(b))), pricing, float(spot), float(exit_close), at_in,
                         o.at_clock(t_day, o.session_minutes(t_day)), expiry, steps[i], ivs[i], ivs[at[t_day]], lot_of(day, expiry))   # T-3607: the lot known at entry
            sd = 0 if cp == "CE" else 1
            if sd in got:
                out[(key, h)] = got[sd]
    tmp = Path(target).with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(out))
    tmp.replace(target)
    return f"{symbol} {len(out)} priced"


def _hold_days(day: date, t_day: date, calendar: list[date]) -> list[date]:
    """The calendar sessions from ``day`` to ``t_day`` (the roll rule reads the exit session as days[i + hold])."""
    from bisect import bisect_left
    a, b = bisect_left(calendar, day), bisect_left(calendar, t_day)
    return calendar[a:b + 1]


def _universe(cache, root) -> list[tuple[str, str, int]]:
    keep = {o.INDEX_SPOT_NAMES[r] for r in INDEX_ROOTS}
    return [n for n in study.universe(cache, root) if n[2] == 1 or n[0] in keep]


def _pool(data: Path, workers: int):
    import multiprocessing as mp
    workers = study_resources.announce(workers, data)   # T-3137: CPUs and free memory
    return mp.get_context("fork" if sys.platform != "win32" else "spawn").Pool(workers, initializer=_init, initargs=(str(data),), maxtasksperchild=20)


def run_events(data: Path, work: Path, workers: int, symbols: list[str] | None = None) -> None:
    from backtest.core import file_name
    _init(str(data))
    target = work / "events"
    target.mkdir(parents=True, exist_ok=True)
    jobs = [(s, r, g, str(target / f"{file_name(s)}.pkl")) for s, r, g in _universe(_CTX["cache"], _CTX["root"])
            if not (target / f"{file_name(s)}.pkl").exists() and (not symbols or s in symbols)]
    w = _CTX["windows"]
    (work / "windows.json").write_text(json.dumps({"range": w["range"], "holdout_from": w["holdout_from"], "short_left_out": w["short_sessions_left_out"],
                                                   "development": sorted(w["development"])}), encoding="utf-8")
    with _pool(data, workers) as pool:
        for line in pool.imap_unordered(_events_job, jobs):
            print(line, flush=True)


def _load_events(work: Path) -> list[dict]:
    return [pickle.loads(p.read_bytes()) for p in sorted((work / "events").glob("*.pkl"))]


def _ukey(ev: dict) -> str:
    return f"{ev['sym']}|{ev['entry_day']}|{ev['minute']}|{ev['cp']}"


def premium_requests(symbols: list[dict]) -> tuple[dict[str, list], dict[str, str]]:
    """Per symbol the unique priced entries: every event's, and its premium control's (day stock: one random other stock of the same day; day index:
    one random other day of the same index; 15-minute: the same name at one random clock of the same day). Returns (requests by symbol, control key of
    each event key)."""
    rng = random.Random(SEED)
    req: dict[str, dict] = defaultdict(dict)
    control_of: dict[str, str] = {}
    by_day_stock: dict[int, list] = defaultdict(list)
    tables = {s["symbol"]: s for s in symbols}
    for s in symbols:
        if s["group"] == 1:
            t = s["daily"]
            for i, d in enumerate(t["days"]):
                if np.isfinite(t["moves"][-1, i]):
                    by_day_stock[int(d)].append((s["symbol"], i))
    for s in symbols:
        t = s["daily"]
        for ev in sorted((e for e in s["events"] if "spot" in e), key=lambda e: (e["tf"], e["day"], e["minute"], e["cp"])):
            key = _ukey(ev)
            req[s["symbol"]][key] = (key, ev["cp"], ev["entry_day"], ev["minute"], ev["spot"], ev["exits"])
            ck = f"{ev['tf']}|{key}"
            if ck in control_of:
                continue
            if ev["tf"] == "15minute":
                good = [k for k, x in enumerate(ev["slots"]) if np.isfinite(x)]
                if not good:
                    continue
                k = rng.choice(good)
                minute = o.SLOTS[k]
                ctl = (f"{s['symbol']}|{ev['entry_day']}|{minute}|{ev['cp']}", ev["cp"], ev["entry_day"], minute, ev["slots"][k], ev["exits"])
                owner = s["symbol"]
            else:
                if s["group"] == 1:
                    peers = [x for x in by_day_stock.get(ev["day"], []) if x[0] != s["symbol"]]
                else:
                    peers = [(s["symbol"], i) for i in range(len(t["days"]) - 1) if np.isfinite(t["moves"][-1, i]) and int(t["days"][i]) != ev["day"]]
                if not peers:
                    continue
                owner, i = rng.choice(peers)
                pt = tables[owner]["daily"]
                exits = {h: (int(pt["days"][i + h]), float(pt["close"][i + h])) for h in PREMIUM_HOLDS}
                ctl = (f"{owner}|{int(pt['days'][i + 1])}|0|{ev['cp']}", ev["cp"], int(pt["days"][i + 1]), 0, float(pt["open"][i + 1]), exits)
            req[owner][ctl[0]] = ctl
            control_of[ck] = ctl[0]
    return {k: list(v.values()) for k, v in req.items()}, control_of


def run_premium(data: Path, work: Path, workers: int) -> None:
    from backtest.core import file_name
    symbols = _load_events(work)
    requests, control_of = premium_requests(symbols)
    (work / "premium_controls.json").write_text(json.dumps(control_of), encoding="utf-8")
    target = work / "premium"
    target.mkdir(parents=True, exist_ok=True)
    meta = {s["symbol"]: (s["root"], s["group"]) for s in symbols}
    jobs = [(sym, meta[sym][0], meta[sym][1], reqs, str(target / f"{file_name(sym)}.pkl")) for sym, reqs in requests.items()
            if not (target / f"{file_name(sym)}.pkl").exists()]
    with _pool(data, workers) as pool:
        for line in pool.imap_unordered(_premium_job, jobs):
            print(line, flush=True)


# ------------------------------------------------------------------------------------------------- the report

def _m(x) -> float | None:
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], dtype=float)
    return round(float(x.mean()), 3) if len(x) else None


def line(values: list, days: list) -> dict:
    """n, days, mean, median, win %, day-clustered t."""
    v = np.array([np.nan if x is None else x for x in values], dtype=float)
    d = np.array(days)
    good = np.isfinite(v)
    if not good.any():
        return {"n": 0}
    return {"n": int(good.sum()), "days": int(len(set(d[good].tolist()))), "mean": round(float(v[good].mean()), 3), "median": round(float(np.median(v[good])), 3),
            "win_pct": round(float((v[good] > 0).mean() * 100), 1), "t": mc.clustered_t(v[good], d[good])}


def one_at_a_time(rows: list[dict], hold_sessions: int, cal_pos: dict[int, int]) -> list[dict]:
    """Per name, the next trade only once the last one's time exit has passed."""
    keep, free = [], {}
    for r in sorted(rows, key=lambda r: (r["sym"], r["day"], r["minute"])):
        pos = cal_pos.get(r["day"], -1)
        if pos > free.get(r["sym"], -1):
            keep.append(r)
            free[r["sym"]] = pos + hold_sessions
    return keep


def score(rows: list[dict], halves_at: int, market: dict[int, str], premium: dict, control_of: dict, cal_pos: dict[int, int], tf: str) -> dict:
    """Every number of one reading x side x timeframe x pool. ``rows`` carry 'trade' (net after fee), 'trade_control' (net), 'moves', 'control'."""
    hold_n = TRADE_HOLD[tf]
    traded = [r for r in rows if r.get("trade") is not None and r.get("trade_control") is not None]
    days = [r["day"] for r in traded]
    net = [r["trade"] for r in traded]
    excess = [r["trade"] - r["trade_control"] for r in traded]
    out = {"events": len(rows), "no_trade_entry_beyond": sum(1 for r in rows if r.get("trade") is None and "trade" in r),
           "trade_net": line(net, days), "trade_control_net": line([r["trade_control"] for r in traded], days), "trade_excess": line(excess, days),
           "outcomes": {k: sum(1 for r in traded if r.get("outcome") == k) for k in ("TARGET", "STOP", "TIME")},
           "trade_stressed": line([r["trade"] - r["stress"] for r in traded], days)}
    first = [r for r in traded if r["day"] < halves_at]
    second = [r for r in traded if r["day"] >= halves_at]
    out["halves"] = {name: {"net": line([r["trade"] for r in part], [r["day"] for r in part]),
                            "excess": line([r["trade"] - r["trade_control"] for r in part], [r["day"] for r in part])} for name, part in (("first", first), ("second", second))}
    by_year: dict = defaultdict(list)
    by_market: dict = defaultdict(list)
    for r in traded:
        by_year[ec.from_day(r["day"]).year].append(r)
        by_market[market.get(r["day"], "unknown")].append(r)
    out["years"] = {y: {"net": _m([r["trade"] for r in v]), "excess": _m([r["trade"] - r["trade_control"] for r in v]), "n": len(v)} for y, v in sorted(by_year.items())}
    out["market"] = {k: {"net": line([r["trade"] for r in v], [r["day"] for r in v]), "excess": _m([r["trade"] - r["trade_control"] for r in v])} for k, v in sorted(by_market.items())}
    single = one_at_a_time(traded, hold_n, cal_pos)
    out["one_at_a_time"] = line([r["trade"] for r in single], [r["day"] for r in single])
    out["moves"] = {}
    for h in sorted({h for r in rows for h in r.get("moves", {})}):
        have = [r for r in rows if np.isfinite(r["moves"].get(h, np.nan)) and r.get("control", {}).get(h) is not None and np.isfinite(r["control"][h])]
        dd = [r["day"] for r in have]
        out["moves"][h] = {"gross": line([r["moves"][h] for r in have], dd), "control_gross": line([r["control"][h] for r in have], dd),
                           "excess": line([r["moves"][h] - r["control"][h] for r in have], dd), "net": line([r["moves"][h] - r["fee"] for r in have], dd)}
    out["premium"] = {}
    for h in PREMIUM_HOLDS:
        pr = [(r, premium.get((_ukey(r), h)), premium.get((control_of.get(f"{tf}|{_ukey(r)}"), h))) for r in rows if "spot" in r]
        mine = [(r, p) for r, p, _ in pr if p is not None]
        both = [(r, p, c) for r, p, c in pr if p is not None and c is not None]
        out["premium"][h] = {"net_pct": line([p[0] for _, p in mine], [r["day"] for r, _ in mine]), "rupees_lot": _m([p[1] for _, p in mine]),
                             "control_net_pct": line([c[0] for _, _, c in both], [r["day"] for r, _, _ in both]),
                             "excess": line([p[0] - c[0] for _, p, c in both], [r["day"] for r, _, _ in both])}
    return out


def day_boot_diff(a: list[tuple[int, float]], b: list[tuple[int, float]], draws: int = 1000, seed: int = SEED) -> dict:
    """Mean of a - mean of b, with a t from resampling whole days (rows of one day move together)."""
    if not a or not b:
        return {"n_a": len(a), "n_b": len(b)}
    by_day: dict = defaultdict(lambda: ([], []))
    for d, v in a:
        by_day[d][0].append(v)
    for d, v in b:
        by_day[d][1].append(v)
    keys = list(by_day)
    diff = float(np.mean([v for _, v in a]) - np.mean([v for _, v in b]))
    rng, got = np.random.default_rng(seed), []
    for _ in range(draws):
        pick = rng.integers(0, len(keys), len(keys))
        xa = [v for i in pick for v in by_day[keys[i]][0]]
        xb = [v for i in pick for v in by_day[keys[i]][1]]
        if xa and xb:
            got.append(np.mean(xa) - np.mean(xb))
    sd = float(np.std(got, ddof=1)) if len(got) > 1 else 0.0
    return {"n_a": len(a), "n_b": len(b), "mean_a": round(float(np.mean([v for _, v in a])), 3), "mean_b": round(float(np.mean([v for _, v in b])), 3),
            "diff": round(diff, 3), "t": round(diff / sd, 2) if sd > 0 else None}


def persistence(rows: list[dict], stocks: list[str], halves_at: int, second_sessions: int) -> dict:
    """(a) a breakout's trade split by whether the same stock had an earlier breakout of this reading that closed above 0 and exited before this day;
    (b) stocks with such a success in the first half: second-half breakouts per 100 sessions and their mean trade, against the other stocks."""
    traded = sorted((r for r in rows if r.get("trade") is not None), key=lambda r: r["day"])
    wins: dict = defaultdict(list)       # stock -> exit days of its winning trades
    has, not_has = [], []
    for r in traded:
        earlier = any(x < r["day"] for x in wins[r["sym"]])
        (has if earlier else not_has).append((r["day"], r["trade"]))
        if r["trade"] > 0:
            wins[r["sym"]].append(r.get("exit_day", r["day"]))
    good = {s for s, xs in wins.items() if any(x < halves_at for x in xs)}
    late = [r for r in traded if r["day"] >= halves_at]
    count = defaultdict(int)
    for r in late:
        count[r["sym"]] += 1
    rate = lambda group: round(float(np.mean([count[s] * 100 / second_sessions for s in group])), 3) if group else None
    others = [s for s in stocks if s not in good]
    return {"a_after_an_earlier_win": day_boot_diff(has, not_has),
            "b_second_half": {"stocks_with_first_half_win": len(good), "other_stocks": len(others), "rate_per_100_sessions": [rate(sorted(good)), rate(others)],
                              "trade": day_boot_diff([(r["day"], r["trade"]) for r in late if r["sym"] in good], [(r["day"], r["trade"]) for r in late if r["sym"] not in good])}}


def neighbours(reading: tuple) -> list[tuple]:
    ks, rs = PREREG["readings"]["K_atr"], PREREG["readings"]["R_max_retracement"]
    ki, ri = ks.index(reading[0]), rs.index(reading[1])
    out = [(ks[k], reading[1]) for k in (ki - 1, ki + 1) if 0 <= k < len(ks)]
    return out + [(reading[0], rs[r]) for r in (ri - 1, ri + 1) if 0 <= r < len(rs)]


def verdict(cell: dict, others: dict) -> dict:
    net, ex = cell["trade_net"], cell["trade_excess"]
    checks = {"net_t>=3": bool(net.get("n") and net["mean"] > 0 and (net.get("t") or 0) >= MIN_T),
              "excess_t>=2": bool(ex.get("n") and ex["mean"] > 0 and (ex.get("t") or 0) >= MIN_EXCESS_T),
              "both_halves": all(cell["halves"][h][k].get("n") and cell["halves"][h][k]["mean"] > 0 for h in ("first", "second") for k in ("net", "excess")),
              "neighbours_positive": all(o_["trade_net"].get("n") and o_["trade_net"]["mean"] > 0 for o_ in others.values())}
    return {**checks, "passes": all(checks.values())}


def run_report(data: Path, work: Path, out: Path, txt: Path, record: bool) -> dict:
    from option_charges import load_costs
    costs = load_costs()
    slip = float(costs["equity_intraday"]["slippage_pct_per_side"])
    windows = json.loads((work / "windows.json").read_text(encoding="utf-8"))
    dev = windows["development"]
    cal_pos = {ec.to_day(date.fromisoformat(s)): i for i, s in enumerate(dev)}
    halves_at = ec.to_day(date.fromisoformat(dev[len(dev) // 2]))
    symbols = _load_events(work)
    premium: dict = {}
    for p in (work / "premium").glob("*.pkl"):
        premium.update(pickle.loads(p.read_bytes()))
    control_of = json.loads((work / "premium_controls.json").read_text(encoding="utf-8")) if (work / "premium_controls.json").exists() else {}
    # market type: NIFTY's closed day and week trend at the breakout day's close
    nifty = next(s for s in symbols if s["symbol"] == o.INDEX_SPOT_NAMES["NIFTY"])
    nd = nifty["daily"]
    d_sign, w_sign = mc.closed_trends([ec.from_day(int(d)) for d in nd["days"]], np.asarray(nd["close"], dtype=float))
    market = {int(d): market_word(a, b) for d, a, b in zip(nd["days"], d_sign, w_sign)}
    # day controls: every stock of the same day; an index: its own every-day base rate
    stock_day: dict = defaultdict(lambda: [[] for _ in CONTROL_HOLDS])
    for s in symbols:
        if s["group"] == 1:
            t = s["daily"]
            for i, d in enumerate(t["days"]):
                for hk in range(len(CONTROL_HOLDS)):
                    if np.isfinite(t["moves"][hk, i]):
                        stock_day[int(d)][hk].append(float(t["moves"][hk, i]))
    stock_mean = {d: [float(np.mean(v)) if v else np.nan for v in lists] for d, lists in stock_day.items()}
    fees: dict = {}

    def fee(day_no: int) -> float:
        if day_no not in fees:
            fees[day_no] = fee_pct(costs, ec.from_day(day_no))
        return fees[day_no]

    cells: dict = defaultdict(list)
    dropped: dict = defaultdict(int)
    for s in symbols:
        pool = "stock" if s["group"] == 1 else "index"
        base_rate = None if s["group"] == 1 else [float(np.nanmean(s["daily"]["moves"][hk])) for hk in range(len(CONTROL_HOLDS))]
        for ev in s["events"]:
            if "dropped" in ev:
                dropped[(pool, ev["tf"], ev["cp"], ev["reading"])] += 1
                continue
            r = dict(ev)
            r["fee"] = fee(r["entry_day"])
            r["stress"] = 2 * slip
            if ev["tf"] != "15minute":
                ctl = stock_mean.get(ev["day"]) if s["group"] == 1 else base_rate
                r["control"] = {h: (None if ctl is None or not np.isfinite(ctl[hk]) else ev["side"] * ctl[hk]) for hk, h in enumerate(CONTROL_HOLDS)}
                tc = r["control"].get(TRADE_HOLD[ev["tf"]])
                r["trade_control"] = None if tc is None else tc - r["fee"]
            elif r.get("trade_control") is not None:
                r["trade_control"] = r["trade_control"] - r["fee"]
            if r.get("trade") is not None:
                r["trade"] = r["trade"] - r["fee"]
            cells[(pool, ev["tf"], ev["cp"], tuple(ev["reading"]))].append(r)
    report: dict = {"label": LABEL, "ticket": TICKET, "config_version": config_version(), "prereg": PREREG_PATH.name, "sources": PREREG["sources"],
                    "windows": {k: windows[k] for k in ("range", "holdout_from", "short_left_out")}, "fee_example_pct": round(fee(cal_pos and max(cal_pos)), 4),
                    "stress_extra_pct": 2 * slip, "cells": {}, "names": {"stock": sum(1 for s in symbols if s["group"] == 1), "index": sum(1 for s in symbols if s["group"] == 0)}}
    scored = {}
    for key in sorted(cells):
        pool, tf, cp, reading = key
        scored[key] = score(cells[key], halves_at, market, premium, control_of, cal_pos, tf)
        scored[key]["dropped_last_candle"] = dropped.get(key, 0)
    tries = 0
    for key, cell in scored.items():
        pool, tf, cp, reading = key
        cell["verdict"] = verdict(cell, {n: scored[(pool, tf, cp, n)] for n in neighbours(reading) if (pool, tf, cp, n) in scored})
        tries += 1 + len(cell["moves"]) + len(PREMIUM_HOLDS)
        report["cells"][f"{pool}|{tf}|{cp}|K{reading[0]}|R{reading[1]}"] = cell
    stocks = [s["symbol"] for s in symbols if s["group"] == 1]
    second_sessions = sum(1 for d in cal_pos if d >= halves_at)
    report["persistence"] = {tf: persistence(cells.get(("stock", tf, "CE", CENTRAL), []), stocks, halves_at, second_sessions) for tf in ("day", "video")}
    tries += 2 * len(report["persistence"])
    report["tries"] = tries
    report["passing"] = [k for k, c in report["cells"].items() if c["verdict"]["passes"]]
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    txt.write_text(text_of(report), encoding="utf-8")
    if record:
        from backtest import trial_ledger
        folder = Path(trial_ledger.__file__).resolve().parent
        trial_ledger.append_jsonl(folder / "research_searches.jsonl", [{
            "ticket": TICKET, "study": STUDY, "exploratory": True, "evaluated_at": "2026-11-08", "combinations_tried": tries, "config_version": config_version(),
            "note": "flag and pole (bull and bear flags) on day and 15-minute candles, stocks and NIFTY/BANKNIFTY, 6 pre-registered readings (pole 2.5/3.5/4.5 ATR x "
                    f"flag retracement 0.382/0.5), trade rule (flag stop, pole-height target, time exit), 1-3 session moves and modelled monthly premium, development "
                    f"sessions only; with the owner's video set (day bull flags within 20 candles, stop 1 ATR under the flag, 4-session exit, with and without the "
                    f"monthly life-high trend filter) and 4 persistence tries; passing: {len(report['passing'])}; any candidate promoted later carries this total; on top of the earlier totals"}])
        trial_ledger.register(trial_ledger.study_rows_for(TICKET, STUDY, ["UNDERLYING_REPLAY"], "2026-11-08", config_version(), "FLAG_POLE",
                                                          [k for k in report["cells"]]))
    return report


def _f(x, unit: str = " %") -> str:
    return "-" if x is None else f"{x:+.2f}{unit}"


def _line(d: dict) -> str:
    if not d.get("n"):
        return "none"
    return f"{d['mean']:+.3f} % (median {d['median']:+.3f}, win {d['win_pct']} %, t {d['t']}, n {d['n']} on {d['days']} days)"


def text_of(report: dict) -> str:
    lines = [report["label"], f"Pre-registration {report['prereg']} (config {report['config_version']}); tries counted {report['tries']}; "
             f"sessions {report['windows']['range']}, holdout from {report['windows']['holdout_from']} not read. Names: {report['names']}. "
             f"Futures round trip about {report['fee_example_pct']} %; stress adds {report['stress_extra_pct']} %.", ""]
    for key, c in report["cells"].items():
        lines += [f"=== {key}: {c['events']} breakouts (no trade, entry beyond stop or target: {c['no_trade_entry_beyond']}; dropped, last candle: {c['dropped_last_candle']})",
                  f"  trade rule net: {_line(c['trade_net'])}; control {_line(c['trade_control_net'])}; excess {_line(c['trade_excess'])}; stressed {_line(c['trade_stressed'])}",
                  f"  outcomes {c['outcomes']}; one at a time {_line(c['one_at_a_time'])}",
                  f"  halves: first net {_line(c['halves']['first']['net'])}, excess {_line(c['halves']['first']['excess'])}; second net {_line(c['halves']['second']['net'])}, excess {_line(c['halves']['second']['excess'])}",
                  "  years: " + ", ".join(f"{y} {_f(v['net'])} ({v['n']}, excess {_f(v['excess'])})" for y, v in c["years"].items()),
                  "  market: " + "; ".join(f"{k} {_line(v['net'])} excess {_f(v['excess'])}" for k, v in c["market"].items())]
        for h, m in c["moves"].items():
            lines.append(f"  move to close +{h}: gross {_line(m['gross'])}; control {_line(m['control_gross'])}; excess {_line(m['excess'])}; net {_line(m['net'])}")
        for h, p in c["premium"].items():
            lines.append(f"  MODELLED monthly premium, close +{h}: {_line(p['net_pct'])}, Rs {p['rupees_lot']} a lot; control {_line(p['control_net_pct'])}; excess {_line(p['excess'])}")
        lines += [f"  verdict {c['verdict']}", ""]
    for tf, p in report.get("persistence", {}).items():
        lines.append(f"PERSISTENCE ({tf}, stocks, bull, central reading): {json.dumps(p)}")
    lines.append(f"PASSING: {report['passing'] or 'none'}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------------------------- one named stock, after the readings are frozen

def run_illustrate(data: Path, out: Path, symbol: str, since: str, warmup_from: str) -> dict:
    """Which frozen readings fire on ``symbol`` from ``since``: day and 15-minute candles from ``warmup_from`` on (past the development cut, as the owner
    asked in T-3226). Nothing is scored, nothing chosen."""
    ctx, cache, windows, _ = o.load_context(data)
    start, since_d = date.fromisoformat(warmup_from), date.fromisoformat(since)
    daily = [b for b in cache.daily(symbol) if b.session >= start]
    bars5 = [b for b in cache.bars("5minute", symbol) if b.ts.date() >= start]
    result: dict = {"note": "reads one stock's bars past the development cut to show where the frozen readings fire; nothing scored or chosen; the newest stored day can be pre-auction",
                    "symbol": symbol, "since": since, "last_day": daily[-1].session.isoformat() if daily else None, "day": [], "15minute": []}
    op, hi, lo, cl = (np.array([getattr(b, f) for b in daily], dtype=float) for f in ("open", "high", "low", "close"))
    tf = PREREG["timeframes"]["day"]
    atr = mc._floats(ind.atr(list(hi), list(lo), list(cl), tf["atr_period"]))
    for side, cp, word in SIDES:
        sh, sl, sc = (hi, lo, cl) if side == 1 else mirrored(op, hi, lo, cl)[1:]
        for k_atr, r_max in READINGS:
            for f in find_flags(sh, sl, sc, atr, tf["pole_bars"], tf["flag_bars"][0], tf["flag_bars"][1], k_atr, r_max):
                if daily[f["k"]].session >= since_d:
                    result["day"].append({"side": word, "K": k_atr, "R": r_max, "breakout_day": daily[f["k"]].session.isoformat(), "close": daily[f["k"]].close,
                                          "pole_top_day": daily[f["p"]].session.isoformat(), "pole_pct": round(f["H"] / abs(sc[f["k"]]) * 100, 2), "flag_bars": f["length"],
                                          "stop": side * f["flag_low"], "target": side * (f["flag_high"] + f["H"])})
    trend = monthly_trend_up([b.session for b in daily], hi, cl)
    result["video"] = []
    for k_atr, r_max in READINGS:
        for f in find_flags(hi, lo, cl, atr, tf["pole_bars"], VIDEO_FLAG_BARS[0], VIDEO_FLAG_BARS[1], k_atr, r_max):
            if daily[f["k"]].session >= since_d and f["k"] - f["j"] <= VIDEO_SPAN:
                result["video"].append({"K": k_atr, "R": r_max, "breakout_day": daily[f["k"]].session.isoformat(), "close": daily[f["k"]].close,
                                        "monthly_trend_filter": bool(trend[f["k"]]), "stop": round(f["flag_low"] - atr[f["k"]], 2), "target": f["flag_high"] + f["H"]})
    rows = resample(bars5, 15)
    tf = PREREG["timeframes"]["15minute"]
    op, hi, lo, cl = (np.array([getattr(b, f) for b in rows], dtype=float) for f in ("open", "high", "low", "close"))
    atr = mc._floats(ind.atr(list(hi), list(lo), list(cl), tf["atr_period"]))
    for side, cp, word in SIDES:
        sh, sl, sc = (hi, lo, cl) if side == 1 else mirrored(op, hi, lo, cl)[1:]
        for k_atr, r_max in READINGS:
            for f in find_flags(sh, sl, sc, atr, tf["pole_bars"], tf["flag_bars"][0], tf["flag_bars"][1], k_atr, r_max):
                at = rows[f["k"]].ts.astimezone(o.IST)
                if at.date() >= since_d:
                    result["15minute"].append({"side": word, "K": k_atr, "R": r_max, "breakout_candle": at.isoformat(timespec="minutes"), "close": rows[f["k"]].close,
                                               "pole_pct": round(f["H"] / abs(sc[f["k"]]) * 100, 2), "flag_bars": f["length"]})
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


# ------------------------------------------------------------------------------------------------- T-3231: the nightly research rule (backtest/research_rules.py)

def _reading_name(reading: tuple) -> str:
    return "primary" if tuple(reading) == CENTRAL else f"K{reading[0]} R{reading[1]}"


def research_rule(inp) -> list[dict]:
    """The pre-registered trade rule on day candles (``find_flags`` + ``walk_trade``: flag-low stop, pole-height target, out at the close of the
    ``TRADE_HOLD["day"]``-th session), the central reading and its neighbours, both sides; lines "bull" / "bear". A breakout whose time exit is
    past the bars is OPEN."""
    from backtest.research_rules import event
    tf, hold_n = PREREG["timeframes"]["day"], TRADE_HOLD["day"]
    daily = inp.daily
    if len(daily) < tf["pole_bars"] + 2:
        return []
    op, hi, lo, cl = (np.array([getattr(b, f) for b in daily], dtype=float) for f in ("open", "high", "low", "close"))
    atr = mc._floats(ind.atr(list(hi), list(lo), list(cl), tf["atr_period"]))
    n, out = len(daily), []
    for side, _, word in SIDES:
        so, sh, sl, sc = (op, hi, lo, cl) if side == 1 else mirrored(op, hi, lo, cl)
        for reading in [CENTRAL] + neighbours(CENTRAL):
            name = _reading_name(reading)
            if not inp.wants(name):
                continue
            for f in find_flags(sh, sl, sc, atr, tf["pole_bars"], tf["flag_bars"][0], tf["flag_bars"][1], *reading):
                k = f["k"]
                if not inp.scored(daily[k].session):
                    continue
                stop, target = f["flag_low"], f["flag_high"] + f["H"]
                entry_day = daily[k + 1].session if k + 1 < n else None
                if k + hold_n >= n:
                    out.append(event(word, name, side, daily[k].session, entry_day, side * f["flag_high"], side * stop, side * target, None, "OPEN"))
                    continue
                got = walk_trade(so, sh, sl, sc, k + 1, k + hold_n, stop, target)
                if got is None:
                    continue
                price, exit_i, outcome = got
                out.append(event(word, name, side, daily[k].session, entry_day, side * f["flag_high"], side * stop, side * target,
                                 side * (price / so[k + 1] - 1) * 100, outcome, float(op[k + 1]), abs(price), exit_day=daily[exit_i].session))
    return out


research_rule.tries = [(word, _reading_name(r)) for _, _, word in SIDES for r in [CENTRAL] + neighbours(CENTRAL)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for flag in ("--events", "--premium", "--report", "--record", "--illustrate"):
        parser.add_argument(flag, action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--symbol", default="M&M")
    parser.add_argument("--symbols", help="comma list of cache symbols (a smoke run); default every name")
    parser.add_argument("--since", default="2026-09-01")
    parser.add_argument("--warmup-from", default="2026-05-01")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)
    if args.events:
        run_events(args.data, args.work, args.workers, args.symbols.split(",") if args.symbols else None)
    if args.premium:
        run_premium(args.data, args.work, args.workers)
    if args.report:
        run_report(args.data, args.work, args.out, args.txt, args.record)
    if args.illustrate:
        run_illustrate(args.data, args.out, args.symbol, args.since, args.warmup_from)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
