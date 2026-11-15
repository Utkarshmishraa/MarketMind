"""T-3227 (owner, 8 Nov 2026): the cup with handle on day candles, and Bulkowski's inverted cup with handle for puts. RESEARCH ONLY, EXPLORATORY:
no Kite, read-only on an after-close copy, nothing here changes a live rule. Development sessions only: a day bar at or past the development's last
session is refused before any reading is built, so no holdout is spent.

Everything below was declared in ``core/backtest/studies/t3227_cup_handle_preregistration.json`` before the first run (its digest is the config version
in the research record). Sources: O'Neil, How to Make Money in Stocks (4th ed., 2009, ch. 2); Bulkowski, thepatternsite.com/cup.html and icup.html
(retrieved 8 Nov 2026); the Groww trader's method (coordinator's summary of a video, a trader's opinion, not a primary source).

Detection (``breakouts``): day t closes above the pivot, the highest high r of the 25 sessions before t with r at least 5 sessions back (the handle);
a left lip a is a bar that is the highest of 10 sessions either side, with every high between a and r under both lips and the rims within 5 %; the
cup is read between a and r. The inverse is the same code on the reciprocal series (high' = 1/low ...), so a rounded top and a close below the
handle's low are found without a second copy of the rules.

Outcomes: the share's move after the futures fee (``tomorrow_watchlist_stretch_study.fee_pct``) at holds of 2, 3, 5, 10, 20 sessions, entered at the
next open (THE VERDICT) or at the breakout close (a best case); three stop/target plans; the MODELLED monthly ATM option (``owner_method_study``
pricing via ``momentum_continuation_study.price_one``; the live roll), an UPPER BOUND. Controls on the same days: every stock, and the honest one,
stocks within 5 % of their 52-week high (puts: of their 52-week low).

The universe is today's F&O stocks: SURVIVORSHIP IS IN EVERY FIGURE.

    python -m backtest.tools.cup_handle_study --data <copy> --work <dir> --build [--shard k/n]
    python -m backtest.tools.cup_handle_study --data <copy> --work <dir> --price [--shard k/n]
    python -m backtest.tools.cup_handle_study --data <copy> --work <dir> --report --out <json> --txt <txt> [--record]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pickle
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

TICKET = "T-3227"
STUDY = "backtest.tools.cup_handle_study"
FAMILY = "CUP_HANDLE"
PREREG_FILE = Path(__file__).resolve().parents[1] / "studies" / "t3227_cup_handle_preregistration.json"
LABEL = ("EXPLORATORY, paper, not advice. Development sessions only, no holdout spent. Day candles. Universe: today's F&O stocks, so survivorship is in "
         "every figure. Share moves are after the futures fee of config/costs.yaml. MODELLED option = Black-Scholes premium at the engine's IV, an UPPER "
         "BOUND, never a recorded price. Every value is a PARAMETER UNDER TEST.")

HANDLE = (5, 25)            # sessions from the right lip to the day before the breakout
LIP_SIDE = 10               # a lip is the highest high of this many sessions either side
RIM_TOL = 0.05
CUP_MAX = 325               # 65 weeks
CUP_MIN = 35                # 7 weeks
PRIOR_LOOKBACK = 130
VOLUME_LOOKBACK = 50
BREAKOUT_VOLUME = 1.4
HIGH_LOOKBACK = 252
NEAR_HIGH = 0.05
HOLDS = (2, 3, 5, 10, 20)
PLAN_CAP = 40
PLANS = ("oneil", "bulkowski", "groww")
ENTRIES = ("open", "close")
ATR_PERIOD = 14
NOTIONAL = 1_500_000.0
INDEX_POOL_ROOTS = ("NIFTY", "BANKNIFTY")
MONTH_SIDE = 2
MONTHLY_NEAR = 0.10

R0 = {"prior": 0.30, "cup": (CUP_MIN, CUP_MAX), "depth": (0.12, 0.33), "share": 0.40, "place": (0.2, 0.8), "handle_depth": 0.12, "upper_half": True,
      "drift": True, "volume": True, "total": None, "monthly": False}
B = {"prior": None, "cup": (CUP_MIN, CUP_MAX), "depth": (0.05, 1.0), "share": 0.40, "place": (0.2, 0.8), "handle_depth": None, "upper_half": True,
     "drift": False, "volume": False, "total": None, "monthly": False}
READINGS = {
    "R0 O'Neil": (1, R0),
    "N1 depth 12-35": (1, {**R0, "depth": (0.12, 0.35)}),
    "N2 depth 10-40": (1, {**R0, "depth": (0.10, 0.40)}),
    "N3 prior 20": (1, {**R0, "prior": 0.20}),
    "N4 no prior": (1, {**R0, "prior": None}),
    "N5 no volume": (1, {**R0, "volume": False}),
    "N6 handle 8": (1, {**R0, "handle_depth": 0.08}),
    "N7 round 30": (1, {**R0, "share": 0.30}),
    "N8 round 50": (1, {**R0, "share": 0.50}),
    "B Bulkowski": (1, B),
    "G 50 candles": (1, {**R0, "total": (40, 60)}),
    "R0 + monthly": (1, {**R0, "monthly": True}),
    "B + monthly": (1, {**B, "monthly": True}),
    "I0 inverted": (-1, {**R0, "volume": False}),
    "I1 inverted Bulkowski": (-1, B),
}
NEIGHBOURS = {1: ("N1 depth 12-35", "N3 prior 20", "N5 no volume"), -1: ("I0 inverted", "I1 inverted Bulkowski")}
PRIMARY = {1: "R0 O'Neil", -1: "I0 inverted"}
OUTCOMES = [f"{e}|{h}" for e in ENTRIES for h in HOLDS] + [f"plan|{p}" for p in PLANS] + [f"option|{h}" for h in HOLDS]
VARIANTS = ["(none: the study has no live baseline)"] + list(READINGS)


def config_version() -> str:
    return hashlib.sha256(PREREG_FILE.read_bytes()).hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- pure detection

@dataclass(frozen=True)
class Cup:
    a: int
    b: int
    r: int
    t: int
    depth: float           # (high a - low b) / high a
    share: float           # cup closes in the bottom third of its range
    place: float           # (b - a) / (r - a)
    prior: float | None    # high a over the lowest low of the PRIOR_LOOKBACK sessions before a, - 1
    upper_half: bool       # handle low >= low b + half of (min lip - low b)
    height: float          # right lip - low b


@dataclass(frozen=True)
class Breakout:
    t: int
    r: int
    pivot: float
    handle_low: float
    handle_depth: float
    drift_down: bool
    dry_up: bool | None    # None: no volume
    loud: bool | None
    cups: tuple


def _slope(y: np.ndarray) -> float:
    x = np.arange(len(y), dtype=float)
    return float(np.polyfit(x, y, 1)[0]) if len(y) >= 2 else 0.0


def cups_at(high, low, close, r: int, t: int, handle_low: float) -> list[Cup]:
    """Every left lip that makes a cup with the right lip r, nearest first. Stops once an interior high reaches the right lip."""
    out, inner = [], -np.inf
    for a in range(r - 1, max(-1, r - CUP_MAX - 1), -1):
        if inner >= high[r]:          # every lip further back has an interior high at or over the right lip
            break
        lip = high[a]
        if r - a >= CUP_MIN and min(lip, high[r]) > inner and abs(high[r] / lip - 1) <= RIM_TOL \
                and lip >= high[max(0, a - LIP_SIDE):a + LIP_SIDE + 1].max():
            b = a + 1 + int(np.argmin(low[a + 1:r]))
            bottom = low[b]
            third = bottom + (lip - bottom) / 3
            span = close[a:r + 1]
            prior = None
            if a >= PRIOR_LOOKBACK:
                prior = float(lip / low[a - PRIOR_LOOKBACK:a].min() - 1)
            out.append(Cup(a, b, r, t, float((lip - bottom) / lip), float((span <= third).mean()), float((b - a) / (r - a)), prior,
                           bool(handle_low >= bottom + 0.5 * (min(lip, high[r]) - bottom)), float(high[r] - bottom)))
        inner = max(inner, lip)
    return out


def breakouts(high, low, close, volume, has_volume: bool) -> list[Breakout]:
    """Every day t whose close is the first above a handle's pivot, with the cups behind it."""
    high, low, close, volume = (np.asarray(x, dtype=float) for x in (high, low, close, volume))
    n, out = len(close), []
    for t in range(HANDLE[1], n):
        window = high[t - HANDLE[1]:t]
        r = t - HANDLE[1] + int(np.argmax(window))
        if close[t] <= high[r] or t - r < HANDLE[0]:
            continue
        handle = slice(r + 1, t)
        handle_low = float(low[handle].min())
        dry = loud = None
        if has_volume and r >= VOLUME_LOOKBACK and t >= VOLUME_LOOKBACK:
            dry = bool(volume[handle].mean() < volume[r - VOLUME_LOOKBACK:r].mean())
            loud = bool(volume[t] >= BREAKOUT_VOLUME * volume[t - VOLUME_LOOKBACK:t].mean())
        found = cups_at(high, low, close, r, t, handle_low)
        if found:
            out.append(Breakout(t, r, float(high[r]), handle_low, float((high[r] - handle_low) / high[r]), _slope(close[r:t]) <= 0, dry, loud, tuple(found)))
    return out


def cup_ok(c: Cup, rule: dict) -> bool:
    if not rule["cup"][0] <= c.r - c.a <= rule["cup"][1] or not rule["depth"][0] <= c.depth <= rule["depth"][1]:
        return False
    if c.share < rule["share"] or not rule["place"][0] <= c.place <= rule["place"][1]:
        return False
    if rule["prior"] is not None and (c.prior is None or c.prior < rule["prior"]):
        return False
    if rule["upper_half"] and not c.upper_half:
        return False
    return rule["total"] is None or rule["total"][0] <= c.t - c.a <= rule["total"][1]


def reading_cup(bo: Breakout, rule: dict, has_volume: bool, monthly_ok: bool) -> Cup | None:
    """The nearest cup behind ``bo`` that meets every rule of the reading, or None. Without volume (indexes) the volume rules are skipped."""
    if rule["handle_depth"] is not None and bo.handle_depth > rule["handle_depth"]:
        return None
    if rule["drift"] and not bo.drift_down:
        return None
    if rule["volume"] and has_volume and not (bo.dry_up and bo.loud):
        return None
    if rule["monthly"] and not monthly_ok:
        return None
    return next((c for c in bo.cups if cup_ok(c, rule)), None)


def mirror(opens, highs, lows, closes):
    """The reciprocal series: a top becomes a bottom, a fall a rise; the same detection then finds the inverted pattern."""
    o, h, lo, c = (np.asarray(x, dtype=float) for x in (opens, highs, lows, closes))
    return 1 / o, 1 / lo, 1 / h, 1 / c


def monthly_structure(sessions: list[date], highs, closes) -> np.ndarray:
    """Per day: the latest monthly pivot high (a month's high above the MONTH_SIDE months either side, all of them closed before this day's month)
    is the highest high since the data starts, and the close is within MONTHLY_NEAR of it."""
    highs, closes = np.asarray(highs, dtype=float), np.asarray(closes, dtype=float)
    keys = [(d.year, d.month) for d in sessions]
    months = sorted(set(keys))
    at = {m: i for i, m in enumerate(months)}
    m_high = np.full(len(months), -np.inf)
    first_day = {}
    for k, (m, h) in enumerate(zip(keys, highs)):
        m_high[at[m]] = max(m_high[at[m]], h)
        first_day.setdefault(m, k)
    out = np.zeros(len(sessions), dtype=bool)
    for mi, m in enumerate(months):
        best = None
        for p in range(mi - 1 - MONTH_SIDE, MONTH_SIDE - 1, -1):     # the pivot and its MONTH_SIDE months after it closed before month mi
            near = np.r_[m_high[p - MONTH_SIDE:p], m_high[p + 1:p + MONTH_SIDE + 1]]
            if (m_high[p] > near).all():
                best = p
                break
        if best is None:
            continue
        start = first_day[m]
        life = highs[:start].max()
        if m_high[best] < life:
            continue
        days = np.array([k for k in range(start, len(sessions)) if keys[k] == m])
        out[days] = closes[days] >= (1 - MONTHLY_NEAR) * m_high[best]
    return out


def market_types(closes) -> np.ndarray:
    """Per day of NIFTY: 1 UP (close above its 50-session average, the average above its value 20 sessions earlier), -1 DOWN (both below), 0 SIDEWAYS."""
    c = np.asarray(closes, dtype=float)
    avg = np.full(len(c), np.nan)
    if len(c) >= 50:
        cs = np.cumsum(np.r_[0.0, c])
        avg[49:] = (cs[50:] - cs[:-50]) / 50
    before = np.r_[np.full(20, np.nan), avg[:-20]] if len(c) > 20 else np.full(len(c), np.nan)
    with np.errstate(invalid="ignore"):
        up, down = (c > avg) & (avg > before), (c < avg) & (avg < before)
    return np.where(up, 1, np.where(down, -1, 0))


def plan_exit(side: int, opens, highs, lows, closes, entry_i: int, entry: float, stop: float, target: float, cap_i: int) -> tuple[int, float]:
    """(exit index, exit price) of a stop / target / time plan entered at ``entry`` on the open of ``entry_i``. A level crossed at the open fills at
    the open; a day that reaches both counts the stop first; else out at the close of ``cap_i``."""
    for k in range(entry_i, cap_i + 1):
        o, h, lo = opens[k], highs[k], lows[k]
        if side > 0:
            if o <= stop:
                return k, o
            if lo <= stop:
                return k, stop
            if o >= target:
                return k, o
            if h >= target:
                return k, target
        else:
            if o >= stop:
                return k, o
            if h >= stop:
                return k, stop
            if o <= target:
                return k, o
            if lo <= target:
                return k, target
    return cap_i, closes[cap_i]


def side_move(side: int, entry: float, exit_price: float) -> float:
    return (exit_price / entry - 1) * 100 * side


def near_extreme(highs, lows, closes, side: int) -> tuple[np.ndarray, np.ndarray]:
    """(near: close within NEAR_HIGH of the 252-session high, new: the 252-session highest close); the mirror for side -1."""
    h, lo, c = (np.asarray(x, dtype=float) for x in (highs, lows, closes))
    n = len(c)
    near, new = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    for t in range(HIGH_LOOKBACK - 1, n):
        w = slice(t - HIGH_LOOKBACK + 1, t + 1)
        if side > 0:
            near[t], new[t] = c[t] >= (1 - NEAR_HIGH) * h[w].max(), c[t] >= c[w].max()
        else:
            near[t], new[t] = c[t] <= (1 + NEAR_HIGH) * lo[w].min(), c[t] <= c[w].min()
    return near, new


def atr_at(highs, lows, closes, t: int, period: int = ATR_PERIOD) -> float | None:
    """Wilder's ATR on day t, through the one indicator owner."""
    from shared.contracts import indicators as ind
    found = ind.atr(list(highs[:t + 1]), list(lows[:t + 1]), list(closes[:t + 1]), period)
    v = found[-1] if found else None
    return float(v) if v is not None and np.isfinite(v) else None


def clustered_t(values, days) -> float | None:
    from backtest.tools.momentum_continuation_study import clustered_t as ct
    return ct(np.asarray(values, dtype=float), np.asarray(days))


# ------------------------------------------------------------------------------------------------- build: per symbol rows

def _daily(cache, symbol: str, last: date, holdout_from: date) -> list:
    bars = cache.daily(symbol) or cache.daily(symbol.replace("_", " "))
    kept = [b for b in bars if b.session <= last]
    if kept and kept[-1].session >= holdout_from:
        raise RuntimeError(f"{symbol}: a day bar at or past the holdout start {holdout_from} reached the study")
    return kept


def symbol_rows(symbol: str, daily: list, dev: set[str], fee_of, nifty_type: dict) -> dict:
    """Every reading's breakouts of one symbol with their share outcomes, and the control rows of every development day."""
    sessions = [b.session for b in daily]
    o, h, lo, c = (np.array([getattr(b, k) for b in daily], dtype=float) for k in ("open", "high", "low", "close"))
    v = np.array([b.volume or 0 for b in daily], dtype=float)
    has_volume = bool((v > 0).mean() > 0.9)
    n = len(c)
    ok_day = np.array([d.isoformat() in dev for d in sessions])
    monthly = monthly_structure(sessions, h, c)
    fee = np.array([fee_of(d) for d in sessions])
    out = {"symbol": symbol, "sessions": [d.isoformat() for d in sessions], "events": [], "control": {}}
    for side in (1, -1):
        near, new = near_extreme(h, lo, c, side)
        moves = {}
        for e in ENTRIES:
            for hold in HOLDS:
                m = np.full(n, np.nan)
                for t in range(n - hold):
                    entry = o[t + 1] if e == "open" else c[t]
                    m[t] = side_move(side, entry, c[t + hold]) - fee[min(t + 1, n - 1)]
                moves[f"{e}|{hold}"] = m
        out["control"][side] = {"near": near & ok_day, "new": new & ok_day, "ok": ok_day, **moves}
        so, sh, sl, sc = (o, h, lo, c) if side > 0 else mirror(o, h, lo, c)
        found = breakouts(sh, sl, sc, v, has_volume)
        for bo in found:
            t = bo.t
            if not ok_day[t]:
                continue
            row = {"t": t, "day": sessions[t].isoformat(), "side": side, "market": int(nifty_type.get(sessions[t], 0)), "readings": {}, "out": {}}
            for name, (rside, rule) in READINGS.items():
                if rside != side:
                    continue
                cup = reading_cup(bo, rule, has_volume, bool(monthly[t]) if side > 0 else False)
                if cup is not None:
                    row["readings"][name] = {"a": cup.a, "depth": round(cup.depth, 4), "height": cup.height}
            if not row["readings"]:
                continue
            for key, m in moves.items():
                row["out"][key] = None if not np.isfinite(m[t]) else float(m[t])
            if t + 1 < n:
                real_entry = o[t + 1]
                # levels in the series' own space, back to real prices for the fills
                handle_low_real = bo.handle_low if side > 0 else 1 / bo.handle_low
                atr = atr_at(h, lo, c, t)
                entry_s = so[t + 1]
                height = (row["readings"].get(PRIMARY[side]) or next(iter(row["readings"].values())))["height"]     # the primary reading's cup, else the first
                levels = {"oneil": (bo.handle_low, entry_s * 1.20), "bulkowski": (bo.handle_low, bo.pivot + 0.61 * height),
                          "groww": (None if atr is None else (handle_low_real - atr if side > 0 else 1 / (handle_low_real + atr)), entry_s * 1.20)}
                cap = t + PLAN_CAP
                for plan, (stop_s, target_s) in levels.items():
                    if stop_s is None or cap >= n:
                        row["out"][f"plan|{plan}"] = None
                        continue
                    stop, target = (stop_s, target_s) if side > 0 else (1 / stop_s, 1 / target_s)
                    k, px = plan_exit(side, o, h, lo, c, t + 1, real_entry, stop, target, cap)
                    row["out"][f"plan|{plan}"] = side_move(side, real_entry, px) - fee[t + 1]
                    row["out"][f"plan|{plan}|days"] = k - t
            out["events"].append(row)
    return out


def _fee_of(costs):
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    memo: dict = {}

    def fee(day: date) -> float:
        if day not in memo:
            memo[day] = fee_pct(costs, day, NOTIONAL)
        return memo[day]
    return fee


def pools(cache, root: Path) -> list[tuple[str, str, int]]:
    from backtest.tools import ema_cross_timeframes_study as study
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    keep = {INDEX_SPOT_NAMES[r] for r in INDEX_POOL_ROOTS}
    return [u for u in study.universe(cache, root) if u[2] == 1 or u[0] in keep]


def run_build(data: Path, work: Path, shard: str | None) -> None:
    from backtest.core import file_name
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as o
    from option_charges import load_costs
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    study.lower_priority()
    ctx, cache, windows, root = o.load_context(data)
    dev = windows["development"]
    last, holdout_from = date.fromisoformat(windows["range"][1]), date.fromisoformat(windows["holdout_from"])
    nifty = _daily(cache, INDEX_SPOT_NAMES["NIFTY"], last, holdout_from)
    nifty_type = dict(zip([b.session for b in nifty], market_types([b.close for b in nifty])))
    fee_of = _fee_of(load_costs())
    target = work / "rows"
    target.mkdir(parents=True, exist_ok=True)
    (work / "windows.json").write_text(json.dumps({"range": windows["range"], "holdout_from": windows["holdout_from"], "dev_sessions": len(dev),
                                                    "calendar": [b.session.isoformat() for b in nifty]}), encoding="utf-8")
    for symbol, root_name, group in study.shard_of(pools(cache, root), shard):
        path = target / f"{file_name(symbol)}.pkl"
        if path.exists():
            continue
        daily = _daily(cache, symbol, last, holdout_from)
        if len(daily) < 400:
            print(symbol, "too few day bars", flush=True)
            continue
        rows = symbol_rows(symbol, daily, dev, fee_of, nifty_type)
        rows.update({"root": root_name, "group": group})
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(rows, protocol=4))
        tmp.replace(path)
        print(symbol, len(rows["events"]), flush=True)


# ------------------------------------------------------------------------------------------------- price: modelled monthly option

def _load_rows(work: Path) -> list[dict]:
    return [pickle.loads(p.read_bytes()) for p in sorted((work / "rows").glob("*.pkl"))]


def signal_days(rows: list[dict]) -> dict:
    """(pool, side) -> the days any reading fired."""
    out: dict = defaultdict(set)
    for r in rows:
        pool = "index" if r["group"] == 0 else "stock"
        for e in r["events"]:
            out[(pool, e["side"])].add(e["day"])
    return out


def run_price(data: Path, work: Path, shard: str | None) -> None:
    """The modelled ATM monthly (calls for the cup, puts for the inverse) for every breakout and every near-extreme control row on a signal day."""
    from backtest.core import file_name
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import momentum_continuation_study as mc
    from backtest.tools import owner_method_study as o
    from backtest.tools import stock_ema45_hold_study as hold
    study.lower_priority()
    ctx, cache, windows, root = o.load_context(data)
    last, holdout_from = date.fromisoformat(windows["range"][1]), date.fromisoformat(windows["holdout_from"])
    calendar = [date.fromisoformat(d) for d in json.loads((work / "windows.json").read_text(encoding="utf-8"))["calendar"]]
    left = lambda day, expiry: hold.sessions_left(calendar, day, expiry)
    rows_all = _load_rows(work)
    fired = signal_days(rows_all)
    target = work / "priced"
    target.mkdir(parents=True, exist_ok=True)
    for r in study.shard_of(rows_all, shard):
        path = target / f"{file_name(r['symbol'])}.pkl"
        if path.exists():
            continue
        pool = "index" if r["group"] == 0 else "stock"
        daily = _daily(cache, r["symbol"], last, holdout_from)
        days = [b.session for b in daily]
        n = len(days)
        wanted: dict = defaultdict(set)            # (t, side) -> kind
        for e in r["events"]:
            wanted[(e["t"], e["side"])].add("event")
        for side in (1, -1):
            ctl = r["control"][side]
            for t in np.flatnonzero(ctl["near"]):
                if days[t].isoformat() in fired[(pool, side)]:
                    wanted[(int(t), side)].add("near")
        need = sorted({t + 1 for t, _ in wanted if t + 1 < n} | {t + h for t, _ in wanted for h in HOLDS if t + h < n})
        if not need:
            path.write_bytes(pickle.dumps({}, protocol=4))
            continue
        need_days = [days[k] for k in need]
        opens = np.array([daily[k].open for k in need])
        ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, r["root"], r["group"], need_days, daily, days, opens)
        at = {k: j for j, k in enumerate(need)}
        priced = {}
        for (t, side) in wanted:
            i = t + 1
            if i >= n or ivs[at[i]] is None or steps[at[i]] is None:
                continue
            spot = float(daily[i].open)
            at_in = o.at_clock(days[i], 0)
            for hd in HOLDS:
                x = t + hd
                if x >= n or ivs[at[x]] is None:
                    continue
                expiry = mc.contract_of(1, r["group"] == 0, days, i, x, expiries[at[i]], left)
                if expiry is None:
                    continue
                got = {}

                def keep(sd, net, rupees, money, stress, got=got):
                    got[sd] = (net, rupees, money, stress)
                mc.price_one(keep, pricing, spot, float(daily[x].close), at_in, o.at_clock(days[x], o.session_minutes(days[x])), expiry, steps[at[i]],
                             ivs[at[i]], ivs[at[x]], lot_of(days[i], expiry))   # T-3607: the lot known at entry
                sd = 0 if side > 0 else 1
                if sd in got:
                    priced[(t, side, hd)] = got[sd]
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(priced, protocol=4))
        tmp.replace(path)
        print(r["symbol"], len(priced), flush=True)


# ------------------------------------------------------------------------------------------------- report

def _stats(vals: list[float], days: list[str]) -> dict:
    v = np.asarray(vals, dtype=float)
    good = np.isfinite(v)
    if good.sum() == 0:
        return {"n": 0}
    v, d = v[good], np.asarray(days)[good]
    return {"n": int(len(v)), "mean": round(float(v.mean()), 3), "median": round(float(np.median(v)), 3), "win": round(float((v > 0).mean() * 100), 1),
            "t": clustered_t(v, d)}


def _halves(vals, days, cut: str) -> tuple[float | None, float | None]:
    v, d = np.asarray(vals, dtype=float), np.asarray(days)
    a, b = v[(d < cut) & np.isfinite(v)], v[(d >= cut) & np.isfinite(v)]
    return (round(float(a.mean()), 3) if len(a) else None, round(float(b.mean()), 3) if len(b) else None)


def one_at_a_time(ts: list[int]) -> int:
    count, free = 0, -1
    for t in sorted(ts):
        if t > free:
            count += 1
            free = t + max(HOLDS)
    return count


def control_means(rows: list[dict], pool: str, side: int, priced: dict) -> dict:
    """day -> outcome -> (all mean, near mean, new mean) over the pool's stocks."""
    acc: dict = defaultdict(lambda: defaultdict(lambda: [[], [], []]))
    for r in rows:
        if ("index" if r["group"] == 0 else "stock") != pool:
            continue
        ctl, sess = r["control"][side], r["sessions"]
        for key in [f"{e}|{h}" for e in ENTRIES for h in HOLDS]:
            m = ctl[key]
            for t in np.flatnonzero(ctl["ok"] & np.isfinite(m)):
                cell = acc[sess[t]][key]
                cell[0].append(m[t])
                if ctl["near"][t]:
                    cell[1].append(m[t])
                if ctl["new"][t]:
                    cell[2].append(m[t])
        p = priced.get(r["symbol"], {})
        for t in np.flatnonzero(ctl["near"]):
            for hd in HOLDS:
                got = p.get((int(t), side, hd))
                if got is not None:
                    acc[sess[t]][f"option|{hd}"][1].append(got[0])
    return {d: {k: tuple(float(np.mean(x)) if x else np.nan for x in cell) for k, cell in per.items()} for d, per in acc.items()}


def read_pool(rows: list[dict], pool: str, priced: dict, cut: str) -> dict:
    out = {}
    for side in (1, -1):
        ctl = control_means(rows, pool, side, priced)
        events = [(r, e) for r in rows if ("index" if r["group"] == 0 else "stock") == pool for e in r["events"] if e["side"] == side]
        for name, (rside, _) in READINGS.items():
            if rside != side:
                continue
            picked = [(r, e) for r, e in events if name in e["readings"]]
            block = {"breakouts": len(picked), "names": len({r["symbol"] for r, _ in picked}),
                     "one_at_a_time": sum(one_at_a_time([e["t"] for r2, e in picked if r2 is r]) for r in {id(r): r for r, _ in picked}.values()),
                     "outcomes": {}}
            years: dict = defaultdict(int)
            for _, e in picked:
                years[e["day"][:4]] += 1
            block["by_year_count"] = dict(sorted(years.items()))
            for key in OUTCOMES:
                vals, days, ex_near, ex_all, ex_new, mk, yr = [], [], [], [], [], [], []
                for r, e in picked:
                    if key.startswith("option|"):
                        got = priced.get(r["symbol"], {}).get((e["t"], side, int(key.split("|")[1])))
                        val = None if got is None else got[0]
                        rup = None if got is None else got[1]
                    else:
                        val, rup = e["out"].get(key), None
                    if val is None:
                        continue
                    c = ctl.get(e["day"], {}).get(key, (np.nan, np.nan, np.nan))
                    vals.append(val)
                    days.append(e["day"])
                    ex_all.append(val - c[0])
                    ex_near.append(val - c[1])
                    ex_new.append(val - c[2])
                    mk.append(e["market"])
                    yr.append(e["day"][:4])
                    if rup is not None:
                        block.setdefault("rupees", {}).setdefault(key, []).append(rup)
                if not vals:
                    block["outcomes"][key] = {"n": 0}
                    continue
                s = _stats(vals, days)
                s["excess_all"] = _stats(ex_all, days)
                s["excess_near"] = _stats(ex_near, days)
                s["excess_new"] = _stats(ex_new, days)
                s["halves"] = _halves(vals, days, cut)
                s["halves_excess_near"] = _halves(ex_near, days, cut)
                s["by_year"] = {y: _stats([v for v, yy in zip(vals, yr) if yy == y], [d for d, yy in zip(days, yr) if yy == y]) for y in sorted(set(yr))}
                s["by_market"] = {w: {**_stats([v for v, m in zip(vals, mk) if m == code], [d for d, m in zip(days, mk) if m == code]),
                                      "excess_near": _stats([v for v, m in zip(ex_near, mk) if m == code], [d for d, m in zip(days, mk) if m == code])}
                                  for code, w in ((1, "up"), (0, "sideways"), (-1, "down"))}
                if key.startswith("plan|"):
                    held = [e["out"].get(f"{key}|days") for _, e in picked if e["out"].get(f"{key}|days") is not None]
                    s["median_sessions_held"] = float(np.median(held)) if held else None
                block["outcomes"][key] = s
            rup = block.pop("rupees", {})
            block["rupees_mean"] = {k: round(float(np.mean(v))) for k, v in rup.items()}
            out[name] = block
        # base rates of the controls (one number per outcome) for the text
        base = {}
        for key in [f"open|{h}" for h in HOLDS]:
            alls = [x[key][0] for x in ctl.values() if key in x and np.isfinite(x[key][0])]
            near = [x[key][1] for x in ctl.values() if key in x and np.isfinite(x[key][1])]
            base[key] = {"all_days_mean": round(float(np.mean(alls)), 3) if alls else None, "near_days_mean": round(float(np.mean(near)), 3) if near else None}
        out[f"_base|{side}"] = base
    return out


def passes(block: dict, neighbours: list[dict], key: str) -> dict:
    s = block["outcomes"].get(key, {"n": 0})
    if not s.get("n"):
        return {"passes": False, "why": "no trades"}
    ex = s["excess_near"]
    h1, h2 = s["halves"]
    e1, e2 = s["halves_excess_near"]
    agree = sum(1 for nb in neighbours if (nb["outcomes"].get(key, {}).get("excess_near", {}).get("mean") or -1) > 0)
    checks = {"net>0,t>=3": bool(s["mean"] > 0 and (s["t"] or 0) >= 3), "excess_near>0,t>=2": bool((ex.get("mean") or -1) > 0 and (ex.get("t") or 0) >= 2),
              "both halves": bool(all(x is not None and x > 0 for x in (h1, h2, e1, e2))), "neighbours agree": agree >= min(2, len(neighbours))}
    return {"passes": all(checks.values()), **checks}


def verdicts(read: dict) -> dict:
    out = {}
    for name, (side, _) in READINGS.items():
        if name not in read:
            continue
        nbs = [read[n] for n in NEIGHBOURS[side] if n != name and n in read]
        out[name] = {key: passes(read[name], nbs, key) for key in OUTCOMES if key.startswith(("open|", "plan|", "option|"))}
    return out


def persistence(rows: list[dict], cut: str, reading: str) -> dict:
    """Stocks with a breakout of ``reading`` in the first half against stocks without: breakouts per stock in the second half and their OPEN 10-session
    excess over the near-high control."""
    stocks = [r for r in rows if r["group"] == 1]
    first, later = set(), defaultdict(list)
    for r in stocks:
        for e in r["events"]:
            if e["side"] == 1 and reading in e["readings"]:
                (first.add(r["symbol"]) if e["day"] < cut else later[r["symbol"]].append(e))
    ctl = control_means(rows, "stock", 1, {})
    def group(names):
        ev = [e for s in names for e in later.get(s, [])]
        vals = [e["out"]["open|10"] - ctl.get(e["day"], {}).get("open|10", (np.nan,) * 3)[1] for e in ev if e["out"].get("open|10") is not None]
        days = [e["day"] for e in ev if e["out"].get("open|10") is not None]
        return {"stocks": len(names), "second_half_breakouts_per_stock": round(len(ev) / len(names), 3) if names else None,
                "excess_near_open10": _stats(vals, days)}
    names = {r["symbol"] for r in stocks}
    return {"had_one_first_half": group(sorted(first)), "had_none_first_half": group(sorted(names - first))}


def run_report(data: Path, work: Path, out: Path, txt: Path, record: bool) -> None:
    rows = _load_rows(work)
    priced = {}
    from backtest.core import file_name
    for r in rows:
        p = work / "priced" / f"{file_name(r['symbol'])}.pkl"
        if p.exists():
            priced[r["symbol"]] = pickle.loads(p.read_bytes())
    win = json.loads((work / "windows.json").read_text(encoding="utf-8"))
    dev_days = sorted({d for r in rows for d, ok in zip(r["sessions"], r["control"][1]["ok"]) if ok})
    cut = dev_days[len(dev_days) // 2]
    report = {"label": LABEL, "ticket": TICKET, "config_version": config_version(), "development": win["range"], "holdout_from_not_read": win["holdout_from"],
              "half_cut": cut, "stocks": sum(1 for r in rows if r["group"] == 1), "indexes": [r["symbol"] for r in rows if r["group"] == 0], "pools": {}}
    from backtest import model_bound
    from backtest.tools.momentum_continuation_study import BENCHMARK_KEY
    report["model_benchmark"] = (model_bound.benchmark() or {}).get(BENCHMARK_KEY)
    for pool in ("stock", "index"):
        read = read_pool(rows, pool, priced, cut)
        report["pools"][pool] = {"readings": read, "verdicts": verdicts(read)}
    report["persistence"] = {k: persistence(rows, cut, k) for k in ("R0 O'Neil", "B Bulkowski")}
    tries = len(READINGS) * len(OUTCOMES) * 2 + 2
    report["tries"] = tries
    out.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8", newline="\n")
    txt.write_text(text_of(report), encoding="utf-8", newline="\n")
    if record:
        from backtest import trial_ledger
        from shared.contracts.session_date import ist_today
        trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl", [{
            "combinations_tried": tries, "config_version": report["config_version"], "evaluated_at": ist_today().isoformat(), "exploratory": True, "study": STUDY,
            "ticket": TICKET, "note": "cup with handle and the inverted cup on day candles, 15 pre-registered readings x 18 outcomes x 2 pools + 2 persistence reads, "
                                      "development sessions only; any rule promoted later carries this total; on top of the earlier totals"}])
        print("trials registered", trial_ledger.register(trial_ledger.study_rows_for(TICKET, STUDY, ["UNDERLYING_REPLAY", "MODELLED"], ist_today().isoformat(),
                                                                                     report["config_version"], FAMILY, list(READINGS))))


def _line(s: dict) -> str:
    if not s or not s.get("n"):
        return "no trades"
    ex = s.get("excess_near", {})
    return (f"{s['n']} trades, mean {s['mean']:+.2f} % (median {s['median']:+.2f}, wins {s['win']:.0f} %, t {s['t']}); over near-52w-high same days "
            f"{(ex.get('mean') or 0):+.2f} (t {ex.get('t')}); over every stock {(s['excess_all'].get('mean') or 0):+.2f} (t {s['excess_all'].get('t')}); halves {s['halves']}")


def text_of(rep: dict) -> str:
    L = [f"CUP WITH HANDLE, T-3227 (machine summary; the plain-words report is written from it). {rep['label']}",
         f"Development {rep['development']}, holdout from {rep['holdout_from_not_read']} not read; half cut {rep['half_cut']}; config {rep['config_version']}; tries {rep['tries']}",
         f"Stocks {rep['stocks']}, indexes {rep['indexes']}. Modelled-premium benchmark to take off: Rs {rep['model_benchmark']} a trade."]
    for pool, block in rep["pools"].items():
        L.append(f"\n===== {pool.upper()}")
        for side in (1, -1):
            L.append(f"  base (every day): {block['readings'].get(f'_base|{side}')}")
        for name, b in block["readings"].items():
            if name.startswith("_"):
                continue
            L.append(f"\n--- {name}: {b['breakouts']} breakouts on {b['names']} names (one at a time {b['one_at_a_time']}); by year {b['by_year_count']}; rupees a lot {b.get('rupees_mean')}")
            for key in OUTCOMES:
                s = b["outcomes"].get(key, {})
                extra = f"; held median {s.get('median_sessions_held')}" if key.startswith("plan|") and s.get("n") else ""
                L.append(f"  {key}: {_line(s)}{extra}")
            s = b["outcomes"].get("open|10", {})
            if s.get("n"):
                L.append(f"  open|10 by market: " + "; ".join(f"{w} {x.get('n')} {x.get('mean')} (near {x['excess_near'].get('mean')})" for w, x in s["by_market"].items()))
                L.append(f"  open|10 by year: " + "; ".join(f"{y} {x.get('n')} {x.get('mean')}" for y, x in s["by_year"].items()))
            v = block["verdicts"].get(name, {})
            passed = [k for k, x in v.items() if x["passes"]]
            L.append(f"  PASSES: {passed or 'none'}")
    L.append(f"\nPersistence: {json.dumps(rep['persistence'], default=str)}")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------------------------- T-3231: the nightly research rule (backtest/research_rules.py)

def _rule_readings(side: int) -> list[tuple[str, str]]:
    """(name in the research rule, READINGS key): the primary first, then its pre-registered neighbours."""
    return [("primary", PRIMARY[side])] + [(k, k) for k in NEIGHBOURS[side] if k != PRIMARY[side]]


def research_rule(inp) -> list[dict]:
    """The breakout (``breakouts`` + ``reading_cup``) entered at the next OPEN (THE VERDICT entry) and out at the close of the ``params["hold"]``-th
    session (one of the pre-registered holds, default 3), the primary reading and its neighbours; lines "cup" (long) and "inverted" (short). The
    level is the pivot, the stop shown is the handle's low (the hold exit does not use it). A breakout whose hold is past the bars is OPEN."""
    from backtest.research_rules import event
    hold = int((inp.params or {}).get("hold", 3))
    if hold not in HOLDS:
        raise ValueError(f"hold {hold} is not one of the pre-registered holds {HOLDS}")
    daily = inp.daily
    if len(daily) < HANDLE[1] + LIP_SIDE + CUP_MIN:
        return []
    sessions = [b.session for b in daily]
    o, h, lo, c = (np.array([getattr(b, k) for b in daily], dtype=float) for k in ("open", "high", "low", "close"))
    v = np.array([getattr(b, "volume", 0) or 0 for b in daily], dtype=float)
    has_volume = bool((v > 0).mean() > 0.9)
    monthly = monthly_structure(sessions, h, c)
    n, out = len(c), []
    for side, word in ((1, "cup"), (-1, "inverted")):
        names = [(name, key) for name, key in _rule_readings(side) if inp.wants(name)]
        if not names:
            continue
        so, sh, sl, sc = (o, h, lo, c) if side > 0 else mirror(o, h, lo, c)
        for bo in breakouts(sh, sl, sc, v, has_volume):
            t = bo.t
            if not inp.scored(sessions[t]):
                continue
            for name, key in names:
                if reading_cup(bo, READINGS[key][1], has_volume, bool(monthly[t]) if side > 0 else False) is None:
                    continue
                level = bo.pivot if side > 0 else 1 / bo.pivot
                stop = bo.handle_low if side > 0 else 1 / bo.handle_low
                entry_day = sessions[t + 1] if t + 1 < n else None
                if t + hold >= n:
                    out.append(event(word, name, side, sessions[t], entry_day, level, stop, None, None, "OPEN"))
                else:
                    out.append(event(word, name, side, sessions[t], entry_day, level, stop, None, side_move(side, o[t + 1], c[t + hold]), "TIME",
                                     float(o[t + 1]), float(c[t + hold]), exit_day=sessions[t + hold]))
    return out


research_rule.tries = [(word, name) for side, word in ((1, "cup"), (-1, "inverted")) for name, _ in _rule_readings(side)]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--data", type=Path)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--build", action="store_true")
    p.add_argument("--price", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--shard")
    p.add_argument("--out", type=Path)
    p.add_argument("--txt", type=Path)
    p.add_argument("--record", action="store_true")
    a = p.parse_args(argv)
    if a.build:
        run_build(a.data, a.work, a.shard)
    if a.price:
        run_price(a.data, a.work, a.shard)
    if a.report:
        run_report(a.data, a.work, a.out, a.txt, a.record)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
