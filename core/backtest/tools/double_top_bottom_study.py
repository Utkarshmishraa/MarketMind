"""T-3228 (owner 8 Nov 2026): do W (double bottom) and M (double top) patterns hold on NIFTY 50 and NIFTY BANK? RESEARCH ONLY, paper, not advice: no Kite,
read-only on an after-close copy, nothing here changes a live rule. Development sessions only; the S2 holdout and embargo are cut before any candle exists
(``ema_cross_timeframes_study.development_bars``); nothing spends a holdout.

The definition and every reading are fixed in ``backtest/studies/t3228_double_top_bottom_preregistration.json`` (written before any run; its digest is the
config version of the record). Source: Bulkowski, thepatternsite.com (Eve & Eve double bottoms / tops, double bottom types), retrieved 8 Nov 2026.

An M is the W on the mirrored series (``Series.mirror``: highs and lows swapped, signs flipped), so one detector and one walk serve both and every point is on
the trade's side. Two versions: CONFIRMED (a close beyond the neckline, entry on the next bar's open, measured-move target) and SECOND TEST (entry once the
second low is known, before any breakout; target the neckline): "does a second test of a low hold?".

Figures, never mixed: FUTURES, index points after the dated futures charges (``tomorrow_watchlist_stretch_study.fee_pct``, config/costs.yaml) and net R on the
pattern's own risk; MODELLED, an ATM option priced by ``owner_method_study`` (Black-Scholes at the engine's modelled IV, measured friction, dated charges), an
UPPER BOUND (``backtest.model_bound``): the nearest weekly for intraday trades, the monthly for multi-day ones.

    python -m backtest.tools.double_top_bottom_study --data <after-close copy> --out <json> --txt <txt> [--record]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

TICKET = "T-3228"
STUDY = "backtest.tools.double_top_bottom_study"
FAMILY = "DOUBLE_TOP_BOTTOM"
PREREG_PATH = Path(__file__).resolve().parents[1] / "studies" / "t3228_double_top_bottom_preregistration.json"
LABEL = ("RESEARCH ONLY, paper, not advice. Development sessions only (no holdout read). FUTURES = index points after the dated futures charges of config/costs.yaml. "
         "MODELLED = Black-Scholes option premium at the engine's modelled IV, an UPPER BOUND, never a recorded price. Every value is a PARAMETER UNDER TEST.")

TIMEFRAMES = ("day", 15, 5)
SIDES = ((1, "W", "CE"), (-1, "M", "PE"))
VERSIONS = ("confirmed", "second test")
DAILY_HORIZONS, INTRADAY_HORIZONS = (1, 5, 10, 20), (3, 6, 12)
ATR_N = 14
STOP_ATR = 0.25                      # the stop sits this many ATRs of the timeframe beyond the lower low
BULKOWSKI_TARGET = {1: 0.65, -1: 0.43}   # the cited target rates (eedb.html / eedt.html), used as fractions of the height
STRESS_PCT_SIDE = 0.01               # % of price a side on top of the charges: UNMEASURED, stated
MONTH_SMA = 10                       # closed months in the trader's monthly filter (our reading of it)
MIN_T = 3.0
OUTCOMES = ("TARGET", "STOP", "TIME")


@dataclass(frozen=True)
class Reading:
    k: int = 3
    tol_atr: float = 1.0
    tol_pct: float | None = None
    gap: tuple[int, int] = (5, 30)
    depth_atr: float = 2.0
    stop: str = "atr"                # "atr": STOP_ATR of the timeframe; "daily_atr": 1 daily ATR (the trader's)
    target: str = "height"           # "height": 1.0 x H; "bulkowski": the cited fraction
    hold: int = 20                   # sessions, daily only
    monthly: bool = False


PRIMARY = Reading()
READINGS: dict[str, Reading] = {
    "primary": PRIMARY,
    "k2": replace(PRIMARY, k=2), "k5": replace(PRIMARY, k=5),
    "tol0.5": replace(PRIMARY, tol_atr=0.5), "tol1.5": replace(PRIMARY, tol_atr=1.5),
    "tol_pct1": replace(PRIMARY, tol_pct=1.0), "tol_pct2": replace(PRIMARY, tol_pct=2.0), "tol_pct3": replace(PRIMARY, tol_pct=3.0),
    "gap3-15": replace(PRIMARY, gap=(3, 15)), "gap10-60": replace(PRIMARY, gap=(10, 60)),
    "depth1.5": replace(PRIMARY, depth_atr=1.5), "depth3": replace(PRIMARY, depth_atr=3.0),
    "stop_1_daily_atr": replace(PRIMARY, stop="daily_atr"),
    "target_bulkowski": replace(PRIMARY, target="bulkowski"),
    "hold10": replace(PRIMARY, hold=10), "hold40": replace(PRIMARY, hold=40),
    "monthly_filter": replace(PRIMARY, monthly=True),
}
DAILY_ONLY = ("tol_pct1", "tol_pct2", "tol_pct3", "hold10", "hold40")


def readings_for(tf) -> dict[str, Reading]:
    return {k: v for k, v in READINGS.items() if tf == "day" or k not in DAILY_ONLY}


# ------------------------------------------------------------------------------------------------- pure: the series and the pattern

@dataclass
class Series:
    """One timeframe's bars and what each bar knows. ``session``: IST day number; ``slot``: the bar's close minute (0 on daily bars); ``entry_ok``: a signal
    bar whose next bar may still be entered; ``exit_last``: intraday, the last bar a trade entered on that bar may hold to (-1 on daily bars);
    ``daily_atr``: the daily ATR known before the bar's session; ``month``: +1 / -1 / 0, the closed-month trend before the bar's session."""
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    atr: np.ndarray
    session: np.ndarray
    slot: np.ndarray
    entry_ok: np.ndarray
    exit_last: np.ndarray
    daily_atr: np.ndarray
    month: np.ndarray
    intraday: bool
    ts: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))   # minutes since 1970 UTC of each bar's open (intraday)
    tf: int = 0
    sign: int = 1

    def mirror(self) -> "Series":
        return replace(self, o=-self.o, h=-self.l, l=-self.h, c=-self.c, month=-self.month, sign=-self.sign)


def swing_lows(low: np.ndarray, k: int) -> np.ndarray:
    """Bars i with low[i] <= every low of the k bars before and < every low of the k bars after (known at the close of i + k)."""
    n = len(low)
    if n < 2 * k + 1:
        return np.zeros(0, dtype=np.int64)
    out = []
    for i in range(k, n - k):
        x = low[i]
        if np.isfinite(x) and x <= low[i - k:i].min() and x < low[i + 1:i + k + 1].min():
            out.append(i)
    return np.array(out, dtype=np.int64)


def stop_level(s: Series, r: Reading, i2: int, bottom: float) -> float:
    return bottom - (s.daily_atr[i2] if r.stop == "daily_atr" else STOP_ATR * s.atr[i2])


def patterns(s: Series, r: Reading) -> list[dict]:
    """Every W of reading ``r`` on ``s`` (an M on the mirrored series): one per second low, the latest qualifying first low."""
    lows = swing_lows(s.l, r.k)
    n, out = len(s.c), []
    gmin, gmax = r.gap
    for j, i2 in enumerate(lows):
        i2 = int(i2)
        a = s.atr[i2]
        if not np.isfinite(a) or a <= 0:
            continue
        found = None
        for i1 in lows[:j][::-1]:
            i1 = int(i1)
            gap = i2 - i1
            if gap < gmin:
                continue
            if gap > gmax:
                break
            l1, l2 = s.l[i1], s.l[i2]
            tol = abs(l1) * r.tol_pct / 100 if r.tol_pct is not None else r.tol_atr * a
            if abs(l2 - l1) > tol or gap < 2:
                continue
            bottom = min(l1, l2)
            if s.l[i1 + 1:i2].min() < bottom:
                continue
            pi = i1 + 1 + int(np.argmax(s.h[i1 + 1:i2]))
            height = s.h[pi] - bottom
            if height < r.depth_atr * a:
                continue
            found = (i1, pi, bottom, height)
            break
        if found is None:
            continue
        i1, pi, bottom, height = found
        known = i2 + r.k
        if known >= n:
            continue
        neck = s.h[pi]
        stop = stop_level(s, r, i2, bottom)
        if not np.isfinite(stop):
            continue
        early = s.c[i2 + 1:known]
        if (early > neck).any() or (early <= stop).any():
            continue
        if r.monthly and s.month[known] != 1:
            continue
        confirm = None
        for t in range(known, min(i2 + (i2 - i1), n - 1) + 1):
            if s.c[t] <= stop:
                break
            if s.c[t] > neck:
                confirm = t
                break
        out.append({"i1": i1, "i2": i2, "peak": pi, "neck": float(neck), "bottom": float(bottom), "height": float(height), "stop": float(stop),
                    "known": known, "second_test": known if s.c[known] <= neck else None, "confirmed": confirm})
    return out


def walk(s: Series, entry: int, last: int, stop: float, target: float) -> tuple[int, float, str]:
    """(exit bar, exit price, outcome), long on ``s``: an open beyond a level fills at that open; a bar touching both is a STOP."""
    for b in range(entry, last + 1):
        if b > entry and s.o[b] <= stop:
            return b, float(s.o[b]), "STOP"
        if b > entry and s.o[b] >= target:
            return b, float(s.o[b]), "TARGET"
        if s.l[b] <= stop:
            return b, float(stop), "STOP"
        if s.h[b] >= target:
            return b, float(target), "TARGET"
    return last, float(s.c[last]), "TIME"


def forward(s: Series, t: int, horizons: tuple) -> list[float]:
    """Close h bars after the signal bar t minus the next bar's open (the entry), on the series' side; NaN past the data or (intraday) the session."""
    n, out = len(s.c), []
    for h in horizons:
        j = t + h
        ok = j < n and t + 1 < n and (not s.intraday or (s.session[j] == s.session[t] == s.session[t + 1]))
        out.append(float(s.c[j] - s.o[t + 1]) if ok else float("nan"))
    return out


def control(s: Series, horizons: tuple) -> dict[int, np.ndarray]:
    """The same-clock control: per slot, the mean forward move of every bar of the series at that slot."""
    n = len(s.c)
    fwd = np.array([forward(s, t, horizons) for t in range(n - 1)]) if n > 1 else np.zeros((0, len(horizons)))
    slots = s.slot[:len(fwd)]
    out = {}
    for slot in np.unique(slots):
        x = fwd[slots == slot]
        with np.errstate(invalid="ignore"):
            out[int(slot)] = np.array([np.nanmean(x[:, k]) if np.isfinite(x[:, k]).any() else np.nan for k in range(len(horizons))])
    return out


def trades(s: Series, r: Reading, version: str, side: int, found: list[dict] | None = None) -> tuple[list[dict], dict]:
    """The trades of one version (prices on the side's series: points = exit - entry), one per entry bar; and what was not traded, counted."""
    found = patterns(s, r) if found is None else found
    horizons = INTRADAY_HORIZONS if s.intraday else DAILY_HORIZONS
    rows, seen, skipped = [], set(), {"late or next session": 0, "gapped past a level": 0, "runs past the data": 0, "already entered": 0}
    for p in found:
        t = p["confirmed"] if version == "confirmed" else p["second_test"]
        if t is None:
            continue
        e = t + 1
        if e >= len(s.c) or (s.intraday and (not s.entry_ok[t] or s.session[e] != s.session[t])):
            skipped["late or next session"] += 1
            continue
        if e in seen:
            skipped["already entered"] += 1
            continue
        if version == "confirmed":
            frac = BULKOWSKI_TARGET[side] if r.target == "bulkowski" else 1.0
            target = p["neck"] + frac * p["height"]
        else:
            target = p["neck"]
        entry = float(s.o[e])
        if entry <= p["stop"] or entry >= target:
            skipped["gapped past a level"] += 1
            continue
        last = int(s.exit_last[e]) if s.intraday else e + r.hold - 1
        if last >= len(s.c) or last < e:
            skipped["runs past the data"] += 1
            continue
        seen.add(e)
        xi, price, outcome = walk(s, e, last, p["stop"], target)
        rows.append({**p, "signal": t, "entry_i": e, "exit_i": xi, "entry": entry, "exit": price, "target": float(target), "outcome": outcome,
                     "points": price - entry, "risk": entry - p["stop"], "session": int(s.session[e]), "exit_session": int(s.session[xi]),
                     "exit_at_open": bool(xi > e and price == s.o[xi]), "fwd": forward(s, t, horizons), "slot": int(s.slot[t])})
    return rows, skipped


def cluster_t(y: np.ndarray, group: np.ndarray) -> tuple[float | None, float | None]:
    """(mean, t) with the variance clustered by group (entry session): trades of one session are not independent."""
    good = np.isfinite(y)
    y, group = y[good], group[good]
    n = len(y)
    if n < 3:
        return (float(y.mean()) if n else None), None
    mean = float(y.mean())
    keys, inverse = np.unique(group, return_inverse=True)
    g = len(keys)
    if g < 3:
        return mean, None
    resid = np.bincount(inverse, weights=y - mean)
    var = float((resid ** 2).sum()) / n ** 2 * g / (g - 1)
    return mean, (mean / var ** 0.5 if var > 0 else None)


# ------------------------------------------------------------------------------------------------- pure: building series from bars

def month_trend(days: list[date], closes: list[float], months: int = MONTH_SMA) -> list[int]:
    """Per session: +1 when the last CLOSED month's close is above the mean of the last ``months`` closed months' closes, -1 below, 0 unknown."""
    last: dict[tuple[int, int], float] = {}
    for d, c in zip(days, closes):
        last[(d.year, d.month)] = c
    keys = sorted(last)
    out = []
    for d in days:
        closed = [last[k] for k in keys if k < (d.year, d.month)]
        if len(closed) < months:
            out.append(0)
            continue
        mean = sum(closed[-months:]) / months
        out.append(1 if closed[-1] > mean else -1 if closed[-1] < mean else 0)
    return out


def daily_series(bars: list) -> Series:
    from backtest import ema_cross_cuts as ec
    from shared.contracts import indicators as ind
    h, l, c = [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]
    atr = np.array([np.nan if x is None else x for x in ind.atr(h, l, c, ATR_N)], dtype=float)
    days = [b.session for b in bars]
    before = np.concatenate(([np.nan], atr[:-1]))
    n = len(bars)
    return Series(np.array([b.open for b in bars], dtype=float), np.array(h, dtype=float), np.array(l, dtype=float), np.array(c, dtype=float), atr,
                  np.array([ec.to_day(d) for d in days], dtype=np.int64), np.zeros(n, dtype=np.int64), np.ones(n, dtype=bool), np.full(n, -1, dtype=np.int64),
                  before, np.array(month_trend(days, c), dtype=np.int8), False)


def intraday_series(frame, daily: Series, exit_minute: dict[int, int], last_entry_minutes: int) -> Series:
    """A frame (ema_cross_cuts.build_frame) with the plan window of each session: the signal bar closes no later than ``last_entry_minutes`` before the
    plan exit, and a trade holds to the last bar closing by the plan exit."""
    from backtest import ema_cross_cuts as ec
    close_min = ec.clock(frame.close_at)
    n = len(frame.c)
    entry_ok, exit_last = np.zeros(n, dtype=bool), np.full(n, -1, dtype=np.int64)
    day_at = {int(d): i for i, d in enumerate(daily.session)}
    datr, month = np.full(n, np.nan), np.zeros(n, dtype=np.int8)
    days, first = np.unique(frame.day, return_index=True)
    ends = np.append(first[1:], n)
    for d, a, b in zip(days, first, ends):
        stop_at = exit_minute.get(int(d))
        if stop_at is None:
            continue
        inside = np.nonzero(close_min[a:b] <= stop_at)[0]
        if not len(inside):
            continue
        exit_last[a:b] = a + int(inside[-1])
        entry_ok[a:b] = close_min[a:b] <= stop_at - last_entry_minutes
        k = day_at.get(int(d))
        if k is not None:
            datr[a:b], month[a:b] = daily.daily_atr[k], daily.month[k]
    return Series(frame.o, frame.h, frame.l, frame.c, frame.atr, frame.day.astype(np.int64), close_min.astype(np.int64), entry_ok, exit_last, datr, month, True,
                  ts=frame.ts, tf=int(frame.tf))


# ------------------------------------------------------------------------------------------------- costs and the modelled premium

@dataclass
class Prices:
    """The instrument's dated costs and its modelled option inputs per session (owner_method_study.model_inputs)."""
    root: str
    costs: dict
    day_index: dict[int, int]
    days: list[date]
    ivs: list
    expiries: list
    steps: list
    pricing: object
    lot_of: object

    def lot(self, di: int) -> int | None:
        return self.lot_of(self.days[di], self.expiries[di][0]) if self.expiries[di] else None


def bar_time(s: Series, i: int, at_open: bool) -> datetime:
    """IST time of an intraday bar's open or close; a daily bar's session open or close (shared.session through owner_method_study)."""
    from backtest import ema_cross_cuts as ec
    from backtest.tools import owner_method_study as om
    if s.intraday:
        minutes = int(s.ts[i]) + (0 if at_open else s.tf)
        return datetime.fromtimestamp(minutes * 60, tz=timezone.utc).astimezone(om.IST)
    day = ec.from_day(int(s.session[i]))
    return om.at_clock(day, 0 if at_open else om.session_minutes(day))


def price_trade(row: dict, s: Series, px: Prices, side: int) -> dict:
    """Futures net points and R (charges of the entry date, one lot), the stressed R, and the modelled option net % and rupees a lot."""
    from backtest import ema_cross_cuts as ec
    from backtest.tools import owner_method_study as om
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    from shared.contracts.option_facts import bs_price
    from shared.contracts.strikes import atm_strike
    import shared.session
    spot_in, spot_out = abs(row["entry"]), abs(row["exit"])
    day = ec.from_day(row["session"])
    di, xi = px.day_index.get(row["session"]), px.day_index.get(row["exit_session"])
    lot = px.lot(di) if di is not None else None
    fee = fee_pct(px.costs, day, spot_in * (lot or 1)) / 100 * spot_in
    out = {"fee_points": fee, "net_points": row["points"] - fee, "net_r": (row["points"] - fee) / row["risk"],
           "stress_r": (row["points"] - fee - 2 * STRESS_PCT_SIDE / 100 * spot_in) / row["risk"], "opt_pct": float("nan"), "opt_rs": float("nan")}
    if di is None or xi is None or px.ivs[di] is None or px.ivs[xi] is None or px.steps[di] is None or lot is None:
        return out
    exit_day = ec.from_day(row["exit_session"])
    expiry = om.expiry_choice(px.expiries[di], day, exit_day, "near" if s.intraday else "monthly")
    if expiry is None:
        return out
    expiry_at = px.pricing.expiry_at(expiry)   # T-3597: the index or the stock option instant
    at_in, at_out = bar_time(s, row["entry_i"], True), min(bar_time(s, row["exit_i"], row["exit_at_open"]), expiry_at)
    cp = "CE" if side == 1 else "PE"
    strike = atm_strike(spot_in, px.steps[di])
    p_in = bs_price(spot_in, strike, om.years_between(expiry_at, at_in), om.sigma_at(px.ivs[di], spot_in), px.pricing.rate, cp)
    if p_in < om.MIN_ENTRY_PREMIUM:
        return out
    p_out = bs_price(spot_out, strike, om.years_between(expiry_at, at_out), om.sigma_at(px.ivs[xi], spot_out), px.pricing.rate, cp)
    got = px.pricing.net(p_in, p_out, day, at_in, at_out, strike, spot_in, spot_out, cp, px.lot_of(day, expiry))   # T-3607: the lot known at entry
    if got is not None:
        out["opt_pct"], out["opt_rs"] = got[0], got[1]
    return out


# ------------------------------------------------------------------------------------------------- reading the trades

def summarise(rows: list[dict], ctrl: dict[int, np.ndarray], horizons: tuple, half_cut: int, words: dict[int, str], formed: int, sessions: int) -> dict:
    from backtest import ema_cross_cuts as ec
    out = {"formed": formed, "per_year": round(formed / max(sessions / 250, 1e-9), 1), "trades": len(rows)}
    if not rows:
        return out
    r = np.array([x["net_r"] for x in rows])
    g = np.array([x["session"] for x in rows])
    mean, t = cluster_t(r, g)
    first, second = g < half_cut, g >= half_cut
    opt = np.array([x["opt_pct"] for x in rows])
    rs = np.array([x["opt_rs"] for x in rows])
    out.update({
        "hit_pct": round(100 * float(np.mean([x["outcome"] == "TARGET" for x in rows])), 1),
        "outcomes": {o: sum(1 for x in rows if x["outcome"] == o) for o in OUTCOMES},
        "gross_points": round(float(np.mean([x["points"] for x in rows])), 1), "net_points": round(float(np.mean([x["net_points"] for x in rows])), 1),
        "risk_points": round(float(np.median([x["risk"] for x in rows])), 1),
        "net_r": round(mean, 3), "t": None if t is None else round(t, 2), "stress_r": round(float(np.mean([x["stress_r"] for x in rows])), 3),
        "win_pct": round(100 * float((r > 0).mean()), 1),
        "half1_r": round(float(r[first].mean()), 3) if first.any() else None, "half2_r": round(float(r[second].mean()), 3) if second.any() else None,
        "half_n": [int(first.sum()), int(second.sum())],
        "option_priced": int(np.isfinite(opt).sum()),
        "option_pct": round(float(np.nanmean(opt)), 1) if np.isfinite(opt).any() else None,
        "option_rs": round(float(np.nanmean(rs))) if np.isfinite(rs).any() else None,
        "option_win_pct": round(100 * float((opt[np.isfinite(opt)] > 0).mean()), 1) if np.isfinite(opt).any() else None,
    })
    edges = {}
    for k, h in enumerate(horizons):
        e = np.array([x["fwd"][k] - ctrl.get(x["slot"], np.full(len(horizons), np.nan))[k] for x in rows])
        raw = np.array([x["fwd"][k] for x in rows])
        m, tt = cluster_t(e, g)
        edges[str(h)] = {"n": int(np.isfinite(e).sum()), "move": None if not np.isfinite(raw).any() else round(float(np.nanmean(raw)), 1),
                         "control": None if not np.isfinite(raw).any() else round(float(np.nanmean(raw - e)), 1),
                         "edge": None if m is None else round(m, 1), "t": None if tt is None else round(tt, 2)}
    out["forward"] = edges
    years: dict = {}
    for x in rows:
        years.setdefault(ec.from_day(x["session"]).year, []).append(x)
    out["years"] = {int(y): {"n": len(v), "net_r": round(float(np.mean([x["net_r"] for x in v])), 3),
                             "hit_pct": round(100 * float(np.mean([x["outcome"] == "TARGET" for x in v])), 1)} for y, v in sorted(years.items())}
    market: dict = {}
    for x in rows:
        market.setdefault(words.get(x["session"], "unknown"), []).append(x["net_r"])
    out["market"] = {w: {"n": len(v), "net_r": round(float(np.mean(v)), 3)} for w, v in sorted(market.items())}
    return out


def verdict(primary: dict, neighbours: dict[str, dict]) -> dict:
    """The project bar on the primary reading: t >= MIN_T after charges, mean > 0 in both halves, stressed mean > 0, every neighbour's mean > 0."""
    checks = {"t>=3": bool(primary.get("t") is not None and primary["t"] >= MIN_T and primary.get("net_r", 0) > 0),
              "both halves > 0": bool((primary.get("half1_r") or 0) > 0 and (primary.get("half2_r") or 0) > 0),
              "stressed > 0": bool((primary.get("stress_r") or 0) > 0),
              "neighbours > 0": all((v.get("net_r") or 0) > 0 for v in neighbours.values()) if neighbours else False}
    return {"holds": all(checks.values()), "checks": checks,
            "neighbours_positive": f"{sum(1 for v in neighbours.values() if (v.get('net_r') or 0) > 0)}/{len(neighbours)}"}


# ------------------------------------------------------------------------------------------------- the run

def instrument_inputs(ctx, cache, windows: dict, name: str, root: str, group: int, timeframes: tuple = TIMEFRAMES, costs: dict | None = None,
                      schedule=None) -> dict | None:
    """One instrument's daily and intraday series (development only) and its pricing inputs; ``group`` 0 index, 1 stock (owner_method_study.model_inputs).
    T-3232 (swing structure study) calls it for the indexes and every F&O stock. None when it has no development bars."""
    from backtest import ema_cross_cuts as ec
    from backtest.core import engine
    from backtest.tools import index_study_common as ix
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as om
    from option_charges import load_costs
    import shared.session
    dev, holdout_from = windows["development"], windows["holdout_from"]
    dev_first = min(dev)
    schedule = schedule or shared.session.load()
    spec = engine.load_params()["plan_exit"]["spec"]
    last_entry = int(ix.LAST_ENTRY_BEFORE_EXIT.total_seconds() // 60)
    daily = [b for b in cache.daily(name) if b.session.isoformat() < holdout_from and (b.session.isoformat() < dev_first or b.session.isoformat() in dev)]
    if any(b.session.isoformat() >= holdout_from for b in daily):
        raise study.HoldoutReadError("a daily bar at or past the holdout reached the study")
    if not daily:
        return None
    d_series = daily_series(daily)
    days = [b.session for b in daily]
    exit_minute = {}
    for d in days:
        at = shared.session.resolve_time(spec, d, schedule)
        if at is not None:
            exit_minute[ec.to_day(d)] = at.hour * 60 + at.minute
    series = {"day": d_series}
    bars = study.development_bars(cache.bars("5minute", name), dev, holdout_from) if len(timeframes) > 1 else []
    for tf in timeframes[1:]:     # the intraday candle sizes
        series[tf] = intraday_series(ec.build_frame(bars, tf), d_series, exit_minute, last_entry) if bars else None
    ivs, expiries, steps, pricing, lot_of = om.model_inputs(ctx, cache, root, group, days, daily, days, np.array([b.open for b in daily], dtype=float))
    prices = Prices(root, costs if costs is not None else load_costs(), {ec.to_day(d): i for i, d in enumerate(days)}, days, ivs, expiries, steps, pricing, lot_of)
    words = om.quarter_words(np.array([b.close for b in daily], dtype=float), days)
    return {"series": series, "prices": prices, "words": {ec.to_day(d): w for d, w in zip(days, words)},
            "range": {"daily": [days[0].isoformat(), days[-1].isoformat(), len(days)],
                      "intraday": [bars[0].ts.date().isoformat(), bars[-1].ts.date().isoformat(), len({b.ts.date() for b in bars})] if bars else None}}


def build_inputs(data: Path):
    """Per instrument: the daily and intraday series (development only) and the pricing inputs."""
    from backtest.tools import index_study_common as ix
    from backtest.tools import owner_method_study as om
    from option_charges import load_costs
    ctx, cache, windows, _ = om.load_context(data)
    costs = load_costs()
    return {name: instrument_inputs(ctx, cache, windows, name, root, 0, TIMEFRAMES, costs) for name, root in ix.INSTRUMENTS.items()}, windows


def run(data: Path) -> dict:
    inputs, windows = build_inputs(data)
    report = {"ticket": TICKET, "label": LABEL, "prereg": PREREG_PATH.name, "config_version": config_version(),
              "development": {"range": windows["range"], "holdout_from": windows["holdout_from"]}, "results": {}, "verdicts": {}, "tries": 0}
    for name, block in inputs.items():
        px, words = block["prices"], block["words"]
        report["results"][name] = {"range": block["range"]}
        for tf in TIMEFRAMES:
            base = block["series"][tf]
            horizons = INTRADAY_HORIZONS if base.intraday else DAILY_HORIZONS
            sessions = np.unique(base.session)
            half_cut = int(sessions[len(sessions) // 2])
            for side, word, _ in SIDES:
                s = base if side == 1 else base.mirror()
                ctrl = control(s, horizons)
                cell: dict = {}
                for rname, r in readings_for(tf).items():
                    found = patterns(s, r)
                    for version in VERSIONS:
                        rows, skipped = trades(s, r, version, side, found)
                        for row in rows:
                            row.update(price_trade(row, s, px, side))
                        line = summarise(rows, ctrl, horizons, half_cut, words, len(found), len(sessions))
                        line["confirmed_of_formed_pct"] = round(100 * sum(1 for p in found if p["confirmed"] is not None) / len(found), 1) if found else None
                        line["not_traded"] = skipped
                        cell.setdefault(version, {})[rname] = line
                        report["tries"] += 1
                for version in VERSIONS:
                    lines = cell[version]
                    v = verdict(lines["primary"], {k: x for k, x in lines.items() if k != "primary"})
                    report["verdicts"][f"{name}|{tf}|{word}|{version}"] = v
                report["results"][name][f"{tf}|{word}"] = cell
                print(f"{name} {tf} {word}: done", file=sys.stderr, flush=True)
    return report


def config_version() -> str:
    from backtest.core.holdout_once import digest
    return digest(PREREG_PATH)


def trial_names() -> list[str]:
    return [f"{name}|{tf}|{word}|{version}|{r}" for name in ("NIFTY 50", "NIFTY BANK") for tf in TIMEFRAMES for _, word, _ in SIDES
            for version in VERSIONS for r in readings_for(tf)]


def record(report: dict, evaluated_at: str) -> int:
    from backtest import trial_ledger
    names = trial_names()
    rows = trial_ledger.study_rows_for(TICKET, STUDY, ["UNDERLYING_FUTURES", "MODELLED_OPTION"], evaluated_at, report["config_version"], FAMILY, names)
    added = trial_ledger.register(rows)
    held = [k for k, v in report["verdicts"].items() if v["holds"]]
    trial_ledger.append_jsonl(Path(trial_ledger.__file__).resolve().parent / "research_searches.jsonl", [{
        "combinations_tried": len(names), "config_version": report["config_version"], "evaluated_at": evaluated_at, "exploratory": False,
        "note": (f"W (double bottom) and M (double top), Bulkowski's definition adapted to ATR, pre-registered; daily, 15- and 5-minute; NIFTY 50 and NIFTY BANK; "
                 f"confirmed and second-test versions; futures net R and modelled option; development only; passing the bar: {', '.join(held) or 'none'}; "
                 "any family promoted later carries this total; on top of the earlier totals"),
        "study": STUDY, "ticket": TICKET}])
    return added


# ------------------------------------------------------------------------------------------------- the text

def _f(x, fmt="{:+.3f}") -> str:
    return "-" if x is None else fmt.format(x)


def line_text(name: str, x: dict) -> str:
    if not x.get("trades"):
        return f"  {name:<18} formed {x.get('formed', 0):>5}  trades     0"
    return (f"  {name:<18} formed {x['formed']:>5} ({x['per_year']:>5}/yr)  trades {x['trades']:>5}  hit {x['hit_pct']:>5.1f} %  "
            f"gross {x['gross_points']:>+7.1f} pts  net {x['net_points']:>+7.1f} pts  net R {_f(x['net_r'])} (t {_f(x['t'], '{:+.2f}')})  "
            f"halves {_f(x['half1_r'])} / {_f(x['half2_r'])}  stressed {_f(x['stress_r'])}  option {_f(x['option_pct'], '{:+.1f}')} % "
            f"({_f(x['option_rs'], '{:+,.0f}')} Rs a lot, {x['option_priced']} priced)")


def plain_answer(report: dict, tf, word: str) -> str:
    parts = []
    for name in ("NIFTY 50", "NIFTY BANK"):
        v = report["verdicts"].get(f"{name}|{tf}|{word}|confirmed")
        s = report["verdicts"].get(f"{name}|{tf}|{word}|second test")
        p = report["results"][name][f"{tf}|{word}"]["confirmed"]["primary"]
        q = report["results"][name][f"{tf}|{word}"]["second test"]["primary"]
        parts.append(f"{name}: confirmed {'HOLDS' if v['holds'] else 'does not hold'} (net R {_f(p.get('net_r'))}, t {_f(p.get('t'), '{:+.2f}')}, "
                     f"hit {p.get('hit_pct', '-')} %), second test {'HOLDS' if s['holds'] else 'does not hold'} (reached the neckline {q.get('hit_pct', '-')} %)")
    return "; ".join(parts)


def text_of(report: dict) -> str:
    tf_words = {"day": "daily", 15: "15-minute", 5: "5-minute"}
    out = [f"{TICKET}: do W and M patterns hold on NIFTY? {LABEL}", f"Pre-registration {report['prereg']} (digest {report['config_version']}); "
           f"development {report['development']['range']}, holdout from {report['development']['holdout_from']} not read. Tries: {report['tries']}.", ""]
    for tf in TIMEFRAMES:
        for _, word, _ in SIDES:
            out.append(f"{tf_words[tf]} {word}: {plain_answer(report, tf, word)}")
    out.append("")
    for name, block in report["results"].items():
        out.append(f"=== {name} (daily {block['range']['daily']}, intraday {block['range']['intraday']})")
        for tf in TIMEFRAMES:
            for _, word, _ in SIDES:
                cell = block[f"{tf}|{word}"]
                for version in VERSIONS:
                    v = report["verdicts"][f"{name}|{tf}|{word}|{version}"]
                    out.append(f"-- {tf_words[tf]} {word}, {version}: {'HOLDS' if v['holds'] else 'does not hold'} {v['checks']} neighbours positive {v['neighbours_positive']}")
                    for rname, x in cell[version].items():
                        out.append(line_text(rname, x))
                    p = cell[version]["primary"]
                    if p.get("trades"):
                        out.append("     forward vs same-clock control (points on the side): " + "; ".join(
                            f"{h} bars move {_f(e['move'], '{:+.1f}')} control {_f(e['control'], '{:+.1f}')} edge {_f(e['edge'], '{:+.1f}')} (t {_f(e['t'], '{:+.2f}')})"
                            for h, e in p["forward"].items()))
                        out.append("     by year (n, net R): " + ", ".join(f"{y} {v['n']} {v['net_r']:+.2f}" for y, v in p["years"].items()))
                        out.append("     by quarter type (n, net R): " + ", ".join(f"{w} {v['n']} {v['net_r']:+.2f}" for w, v in p["market"].items()))
                        out.append(f"     outcomes {p['outcomes']}, median risk {p['risk_points']} pts, not traded {p['not_traded']}, confirmed of formed {p['confirmed_of_formed_pct']} %")
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------- T-3231: the nightly research rule (backtest/research_rules.py)

def research_rule(inp) -> list[dict]:
    """The CONFIRMED version on day candles (``patterns`` + ``trades``: entry at the next open after the neckline close, stop beyond the lower low,
    target from the height, out after the reading's hold), the primary reading and its day neighbours, W (long) and M (short); lines "W" / "M".
    A confirmation whose hold runs past the bars is OPEN."""
    from backtest.research_rules import event
    daily = inp.daily
    if len(daily) < 2 * ATR_N:
        return []
    base, n, out = daily_series(daily), len(daily), []
    for side, word, _ in SIDES:
        s = base if side == 1 else base.mirror()
        for name, r in readings_for("day").items():
            if not inp.wants(name):
                continue
            found = [p for p in patterns(s, r) if p["confirmed"] is not None and inp.scored(daily[p["confirmed"]].session)]
            rows, _ = trades(s, r, "confirmed", side, found)
            for row in rows:
                out.append(event(word, name, side, daily[row["signal"]].session, daily[row["entry_i"]].session, side * row["neck"], side * row["stop"],
                                 side * row["target"], row["points"] / abs(row["entry"]) * 100, row["outcome"], abs(row["entry"]), abs(row["exit"]),
                                 exit_day=daily[row["exit_i"]].session))
            for p in found:
                t = p["confirmed"]
                if t + r.hold >= n:
                    frac = BULKOWSKI_TARGET[side] if r.target == "bulkowski" else 1.0
                    out.append(event(word, name, side, daily[t].session, daily[t + 1].session if t + 1 < n else None, side * p["neck"], side * p["stop"],
                                     side * (p["neck"] + frac * p["height"]), None, "OPEN"))
    return out


research_rule.tries = [(word, name) for _, word, _ in SIDES for name in readings_for("day")]


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; the functions carry the logic
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--txt", type=Path, required=True)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--evaluated-at", default=None)
    args = ap.parse_args(argv)
    report = run(args.data)
    args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    args.txt.write_text(text_of(report), encoding="utf-8")
    if args.record:
        from shared.contracts.session_date import ist_today
        print(f"registered {record(report, args.evaluated_at or ist_today().isoformat())} trial rows")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
