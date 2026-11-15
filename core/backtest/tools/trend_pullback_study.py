"""T-3229 (owner 8 Nov 2026): test a trader's described method (Trading with Groww, "What Millionaire Traders will not Tell You about Trading",
https://www.youtube.com/watch?v=s-nNC0idizE, 6 Aug 2026). It is his account, not a backtest. RESEARCH ONLY, EXPLORATORY: no Kite; read-only on an
after-close copy; nothing here changes a live rule. Development sessions only, cut before any bar is built (``ema_cross_timeframes_study.development_bars``).

The rules, the neighbour readings, the controls and the bar were written first in ``backtest/studies/t3229_trend_pullback_preregistration.json``; PREREG
below repeats them and its digest is the config_version of every recorded try.

* Trend filter (monthly bars built from day bars): the last confirmed monthly pivot high is the life high so far (stored history starts May 2016, so
  "life" means since then) and the close is within 15 % of it (his own Titan example is 13 % below).
* Oversold: weekly RSI 14 below 40 on one of the last 3 closed weeks.
* Base: a hammer / pin bar, bullish engulfing or bullish harami, then no new daily low for 5 sessions.
* Entry: the first close above the base's high, bought at the next open. Stop: base low minus 1 daily ATR 14.
* Exit: Chandelier (highest high since entry minus 3 ATR), or fixed holds of 5, 10, 20, 60 sessions with the stop.
* Costs: equity delivery (costs.yaml through ``option_charges.tariff_round_trip``) on Rs 1,00,000; a MODELLED at-the-money monthly call for 2 and 3 sessions, an UPPER BOUND.

    python -m backtest.tools.trend_pullback_study --data <after-close copy> --out <json> --txt <txt> [--record]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from shared.contracts import indicators as ind

TICKET = "T-3229"
STUDY = "backtest.tools.trend_pullback_study"
PREREG_FILE = Path(__file__).resolve().parents[1] / "studies" / "t3229_trend_pullback_preregistration.json"
LABEL = ("EXPLORATORY, paper, not advice. Development sessions only, no holdout spent. A trader's described method, tested on stored day bars. "
         "'Life high' = highest since the stored history began (May 2016). Universe: today's F&O stocks, so survivorship is in every figure. "
         "MODELLED = Black-Scholes premium at the engine's IV, an UPPER BOUND, never a recorded price. Every value is a PARAMETER UNDER TEST.")

NOTIONAL = 100_000.0
ATR_PERIOD, RSI_PERIOD = 14, 14
MIN_MONTHS = 24
MAX_WAIT = 20
HOLDS = (5, 10, 20, 60)
PREMIUM_HOLDS = (2, 3)
RANDOM_DRAWS = 20
EVERY_NTH = 5
TOP_SHARE = 0.10
PATTERNS = ("hammer / pin bar", "bullish engulfing", "bullish harami")

PRIMARY = {"rsi": 40.0, "rsi_weeks": 3, "dist": 0.15, "pivot": 2, "base": 5, "entry": "close", "chandelier": 3.0}
NEIGHBOURS = {
    "weekly RSI below 30": {"rsi": 30.0},
    "RSI on the last closed week only": {"rsi_weeks": 1},
    "within 10 % of the life high": {"dist": 0.10},
    "within 20 % of the life high": {"dist": 0.20},
    "monthly pivot 1 month each side": {"pivot": 1},
    "monthly pivot 3 months each side": {"pivot": 3},
    "6 sessions of no new low": {"base": 6},
    "break read on the high (buy-stop)": {"entry": "high"},
    "Chandelier 2.5 ATR": {"chandelier": 2.5},
    "Chandelier 3.5 ATR": {"chandelier": 3.5},
}
READINGS = {"primary": PRIMARY, **{name: {**PRIMARY, **change} for name, change in NEIGHBOURS.items()}}
PLANS = ("chandelier",) + tuple(f"hold {h}" for h in HOLDS)
PREREG = {"ticket": TICKET, "readings": READINGS, "plans": PLANS, "premium_holds": PREMIUM_HOLDS, "notional": NOTIONAL, "min_months": MIN_MONTHS, "max_wait": MAX_WAIT,
          "random_draws": RANDOM_DRAWS, "every_nth": EVERY_NTH, "top_share": TOP_SHARE, "patterns": PATTERNS,
          "bar": "primary, chandelier: mean net R after delivery costs, day-clustered t >= 3; positive in both halves; every neighbour's chandelier mean net R > 0; above control (a)"}


def config_version() -> str:
    return hashlib.sha256(json.dumps(PREREG, sort_keys=True).encode()).hexdigest()[:12]


def _floats(values) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in values], dtype=float)


# ------------------------------------------------------------------------------------------------- pure: bars and facts

def period_closes(sessions: list[date], key) -> tuple[np.ndarray, np.ndarray]:
    """(period number per day, closed-period count known at each day's close). A period (week, month) closes on its last session: the next session's
    ``key`` differs. The last day has no next session and does not close its period."""
    n = len(sessions)
    pid = np.zeros(n, dtype=np.int64)
    closed = np.zeros(n, dtype=np.int64)
    p = 0
    for i in range(n):
        if i and key(sessions[i]) != key(sessions[i - 1]):
            p += 1
        pid[i] = p
        closed[i] = p + (1 if i + 1 < n and key(sessions[i + 1]) != key(sessions[i]) else 0)
    return pid, closed


def month_key(d: date) -> tuple[int, int]:
    return d.year, d.month


def week_key(d: date) -> tuple[int, int]:
    return tuple(d.isocalendar()[:2])


def monthly_pivot_high(sessions: list[date], highs: np.ndarray, strength: int) -> tuple[np.ndarray, np.ndarray]:
    """(last confirmed monthly pivot high known at each day's close, closed months then). A closed month is a pivot high when its high is above the highs
    of the ``strength`` months before and after it; it is confirmed once the ``strength``-th month after it has closed."""
    pid, closed = period_closes(sessions, month_key)
    m_high = np.full(int(pid[-1]) + 1, -np.inf) if len(pid) else np.zeros(0)
    np.maximum.at(m_high, pid, highs)
    is_pivot = np.zeros(len(m_high), dtype=bool)
    for m in range(strength, len(m_high) - strength):
        if m_high[m] > m_high[m - strength:m].max() and m_high[m] > m_high[m + 1:m + 1 + strength].max():
            is_pivot[m] = True
    out = np.full(len(sessions), np.nan)
    last, m = np.nan, 0
    for i in range(len(sessions)):
        while m + strength < closed[i] and m < len(m_high):     # month m + strength has closed by day i
            if is_pivot[m]:
                last = m_high[m]
            m += 1
        out[i] = last
    return out, closed


def trend_filter(closes: np.ndarray, highs: np.ndarray, pivot: np.ndarray, months: np.ndarray, dist: float, min_months: int = MIN_MONTHS) -> np.ndarray:
    """The structural uptrend: the last confirmed monthly pivot high is the life high so far (the forming month included) and the close within ``dist`` of it."""
    life = np.maximum.accumulate(highs)
    with np.errstate(invalid="ignore"):
        return (months >= min_months) & np.isfinite(pivot) & (pivot >= life - 1e-9) & (closes >= (1 - dist) * life)


def weekly_rsi_min(sessions: list[date], closes: np.ndarray, weeks: int, period: int = RSI_PERIOD) -> np.ndarray:
    """The lowest weekly RSI of the last ``weeks`` closed weeks known at each day's close (NaN while not known)."""
    pid, closed = period_closes(sessions, week_key)
    last_of = np.zeros(int(pid[-1]) + 1, dtype=np.int64)
    last_of[pid] = np.arange(len(pid))          # the week's last session index (later days overwrite earlier)
    rsi = _floats(ind.rsi(list(closes[last_of]), period))
    out = np.full(len(sessions), np.nan)
    for i in range(len(sessions)):
        k = int(closed[i])
        if k:
            window = rsi[max(0, k - weeks):k]
            if np.isfinite(window).any():
                out[i] = np.nanmin(window)
    return out


def patterns(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(pattern code per day: -1 none, else the index in PATTERNS; base low of that pattern). Engulfing and harami read the day before too."""
    n = len(c)
    body, rng = np.abs(c - o), h - l
    lower, upper = np.minimum(o, c) - l, h - np.maximum(o, c)
    code = np.full(n, -1, dtype=np.int8)
    low = np.full(n, np.nan)
    hammer = (rng > 0) & (lower >= 2 * body) & (lower >= 0.5 * rng) & (upper <= 0.25 * rng)
    prev_red = np.zeros(n, dtype=bool)
    prev_red[1:] = c[:-1] < o[:-1]
    green = c > o
    po, pc, pb = np.r_[np.nan, o[:-1]], np.r_[np.nan, c[:-1]], np.r_[np.nan, body[:-1]]
    with np.errstate(invalid="ignore"):
        engulf = prev_red & green & (o <= pc) & (c >= po) & (body > pb)
        harami = prev_red & green & (o >= pc) & (c <= po) & (body < pb)
    pl = np.r_[np.nan, l[:-1]]
    for k, mask in ((2, harami), (1, engulf), (0, hammer)):    # a day that is two shapes keeps the first in PATTERNS order
        code[mask] = k
    low[code == 0] = l[code == 0]
    two = code > 0
    low[two] = np.minimum(l[two], pl[two])
    return code, low


def find_signals(h: np.ndarray, l: np.ndarray, c: np.ndarray, setup: np.ndarray, code: np.ndarray, base_low: np.ndarray, base: int, entry: str,
                 max_wait: int = MAX_WAIT) -> list[tuple[int, int, float, float]]:
    """(pattern day, break day, base low, base high) per base: a pattern on a setup day, no low under the base low on the next ``base`` sessions, then the
    first session whose close (``entry`` "close") or high ("high") is above the highest high since the pattern; void on a lower low first or after
    ``max_wait`` sessions. One signal per break day (the first pattern's)."""
    n, out, seen = len(c), [], set()
    for b in np.flatnonzero(setup & (code >= 0)):
        lo = base_low[b]
        if b + base >= n or (l[b + 1:b + base + 1] < lo).any():
            continue
        top = h[b:b + base + 1].max()
        for t in range(b + base + 1, min(n, b + base + 1 + max_wait)):
            price = c[t] if entry == "close" else h[t]
            if price > top:
                if t not in seen:
                    seen.add(t)
                    out.append((int(b), int(t), float(lo), float(top)))
                break
            if l[t] < lo:
                break
            top = max(top, h[t])
    return sorted(out, key=lambda x: x[1])


def simulate(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, atr: np.ndarray, e: int, stop: float, plan: str, signal_day: int,
             chandelier: float, skip_first_low: bool = False) -> tuple[int, float, str] | None:
    """(exit day, exit price, reason) of a long bought on day ``e``. ``plan`` "chandelier": the next session's stop is max(stop, highest high since entry
    minus ``chandelier`` x that day's ATR); "hold H": the close of session ``signal_day + H`` with the initial stop. A stop is hit when the low reaches it,
    filled at the stop or at the open when the open is under it. ``skip_first_low``: the entry day's low is not read (a buy-stop fill inside that day).
    None when a fixed hold runs past the bars; a Chandelier still open at the end closes at the last close ("end")."""
    n = len(c)
    if plan.startswith("hold"):
        last = signal_day + int(plan.split()[1])
        if last >= n:
            return None
    else:
        last = n - 1
    level, high = stop, -np.inf
    for j in range(e, last + 1):
        if not (j == e and skip_first_low) and l[j] <= level:
            return j, float(min(o[j], level)), "stop"
        if plan == "chandelier":
            high = max(high, h[j])
            if np.isfinite(atr[j]):
                level = max(level, high - chandelier * atr[j])
    return last, float(c[last]), ("end" if plan == "chandelier" else "time")


def net_of(entry: float, exit_price: float, stop: float, block: dict, notional: float = NOTIONAL) -> dict:
    """Delivery result of one long on ``notional`` rupees: net %, net R (move less cost per share, over entry minus stop), rupees and cost."""
    from option_charges import tariff_round_trip
    qty = max(int(notional // entry), 1)
    cost = tariff_round_trip(entry, exit_price, qty, "BUY", block, "equity_delivery")["total"]   # T-3385: the one formula
    rupees = (exit_price - entry) * qty - cost
    return {"net_pct": rupees / (entry * qty) * 100, "net_r": (exit_price - entry - cost / qty) / (entry - stop), "net_rs": rupees, "cost_rs": cost,
            "gross_r": (exit_price - entry) / (entry - stop)}


def top_share(values, share: float = TOP_SHARE) -> dict:
    """What the top ``share`` of trades (by value, at least one) carry: of the net total, and of the winners' total."""
    v = np.sort(np.asarray(values, dtype=float))[::-1]
    if not len(v):
        return {"n_top": 0, "of_net": None, "of_wins": None}
    k = max(1, len(v) - int(math.floor(len(v) * (1 - share) + 1e-9)))     # a count of trades (all but the lower 90 %), not a percentile value
    top, total, wins = v[:k].sum(), v.sum(), v[v > 0].sum()
    return {"n_top": k, "of_net": round(float(top / total * 100), 1) if total > 0 else None, "of_wins": round(float(top / wins * 100), 1) if wins > 0 else None}


def clustered_t(values: np.ndarray, day: np.ndarray) -> float | None:
    from backtest.tools.momentum_continuation_study import clustered_t as mc_t
    return mc_t(np.asarray(values, dtype=float), np.asarray(day))


def summary(rows: list[dict], key: str = "net_r") -> dict:
    if not rows:
        return {"n": 0}
    y = np.array([r[key] for r in rows], dtype=float)
    pct = np.array([r["net_pct"] for r in rows], dtype=float)
    rs = np.array([r["net_rs"] for r in rows], dtype=float)
    day = np.array([r["day_no"] for r in rows])
    return {"n": len(rows), "win_rate": round(float((y > 0).mean() * 100), 1), "mean_net_r": round(float(y.mean()), 3), "median_net_r": round(float(np.median(y)), 3),
            "t": clustered_t(y, day), "mean_net_pct": round(float(pct.mean()), 3), "t_pct": clustered_t(pct, day), "total_rs": round(float(rs.sum())),
            "mean_rs": round(float(rs.mean())), "mean_hold": round(float(np.mean([r["held"] for r in rows])), 1), "top10": top_share(rs)}


# ------------------------------------------------------------------------------------------------- one stock

class Stock:
    """One stock's development day bars and the facts every reading reads."""

    def __init__(self, symbol: str, bars: list) -> None:
        self.symbol, self.bars = symbol, bars
        self.days = [b.session for b in bars]
        self.o, self.h, self.l, self.c = (np.array([getattr(b, f) for b in bars], dtype=float) for f in ("open", "high", "low", "close"))
        self.atr = _floats(ind.atr(list(self.h), list(self.l), list(self.c), ATR_PERIOD))
        from backtest.tools.momentum_continuation_study import price_banded
        self.banded = price_banded(self.h, self.l, self.c)
        self.code, self.base_low = patterns(self.o, self.h, self.l, self.c)
        self._pivot: dict = {}
        self._rsi: dict = {}

    def pivot(self, strength: int):
        if strength not in self._pivot:
            self._pivot[strength] = monthly_pivot_high(self.days, self.h, strength)
        return self._pivot[strength]

    def rsi_min(self, weeks: int) -> np.ndarray:
        if weeks not in self._rsi:
            self._rsi[weeks] = weekly_rsi_min(self.days, self.c, weeks)
        return self._rsi[weeks]

    def trend(self, cfg: dict) -> np.ndarray:
        pivot, months = self.pivot(cfg["pivot"])
        return trend_filter(self.c, self.h, pivot, months, cfg["dist"])

    def setup(self, cfg: dict) -> np.ndarray:
        with np.errstate(invalid="ignore"):
            return self.trend(cfg) & (self.rsi_min(cfg["rsi_weeks"]) < cfg["rsi"]) & ~self.banded


def trade_rows(st: Stock, cfg: dict, block: dict, regime, reading: str) -> tuple[dict, list[tuple]]:
    """Per plan the taken trades of one reading (one position at a time), and the entries (signal, entry day, entry price, stop, pattern) the premium and
    controls reuse."""
    signals = find_signals(st.h, st.l, st.c, st.setup(cfg), st.code, st.base_low, cfg["base"], cfg["entry"])
    entries = []
    for b, t, lo, top in signals:
        if not np.isfinite(st.atr[t]):
            continue
        stop = lo - st.atr[t]
        if cfg["entry"] == "close":
            if t + 1 >= len(st.c):
                continue
            e, price = t + 1, st.o[t + 1]
        else:
            e, price = t, max(st.o[t], top)
        if price <= stop:
            continue
        entries.append((b, t, e, float(price), float(stop)))
    out = {}
    for plan in PLANS:
        rows, free = [], -1
        for b, t, e, price, stop in entries:
            if e <= free:
                continue
            got = simulate(st.o, st.h, st.l, st.c, st.atr, e, stop, plan, t, cfg["chandelier"], skip_first_low=cfg["entry"] == "high")
            if got is None:
                continue
            x, x_price, reason = got
            free = x
            rows.append({**net_of(price, x_price, stop, block), "symbol": st.symbol, "reading": reading, "plan": plan, "pattern": PATTERNS[int(st.code[b])],
                         "break_day": st.days[t].isoformat(), "day_no": st.days[t].toordinal(), "year": st.days[t].year, "regime": regime(st.days[e]) or "UNKNOWN",
                         "reason": reason, "held": x - e + 1, "stop_atr": (price - stop) / st.atr[t]})
        out[plan] = rows
    return out, entries


def random_rows(st: Stock, entries: list[tuple], cfg: dict, block: dict, rng: np.random.Generator) -> dict:
    """Control (a): the same stock on random days, the same stop distance in ATR, the same plans; one row per draw."""
    out = {plan: [] for plan in PLANS}
    n = len(st.c)
    for _, t, e, price, stop in entries:
        dist_atr = (price - stop) / st.atr[t]
        for d in rng.integers(ATR_PERIOD, n - 2, RANDOM_DRAWS):
            d = int(d)
            if not np.isfinite(st.atr[d]):
                continue
            p, s = st.o[d + 1], st.o[d + 1] - dist_atr * st.atr[d]
            if s <= 0:
                continue
            for plan in PLANS:
                got = simulate(st.o, st.h, st.l, st.c, st.atr, d + 1, s, plan, d, cfg["chandelier"])
                if got:
                    out[plan].append({**net_of(p, got[1], s, block), "day_no": st.days[d].toordinal(), "held": got[0] - d})
    return out


def trend_only_rows(st: Stock, cfg: dict, block: dict) -> dict:
    """Control (b): every EVERY_NTH session the trend filter passes, no oversold or base: bought at the next open, stop under the last 6 lows by 1 ATR."""
    out = {plan: [] for plan in PLANS}
    days = np.flatnonzero(st.trend(cfg) & ~st.banded)[::EVERY_NTH]
    for d in days:
        d = int(d)
        if d < 5 or d + 1 >= len(st.c) or not np.isfinite(st.atr[d]):
            continue
        p, s = st.o[d + 1], st.l[d - 5:d + 1].min() - st.atr[d]
        if p <= s:
            continue
        for plan in PLANS:
            got = simulate(st.o, st.h, st.l, st.c, st.atr, d + 1, s, plan, d, cfg["chandelier"])
            if got:
                out[plan].append({**net_of(p, got[1], s, block), "day_no": st.days[d].toordinal(), "held": got[0] - d})
    return out


def filter_rows(st: Stock, nifty_close: dict, sampled: set[date]) -> list[dict]:
    """The life-high filter alone: on the sampled sessions (every EVERY_NTH session of the common calendar, so stocks share days) with MIN_MONTHS closed
    months, the next 20 and 60 sessions' return less NIFTY 50's."""
    pivot, months = st.pivot(PRIMARY["pivot"])
    passes = {d: trend_filter(st.c, st.h, pivot, months, d) for d in (PRIMARY["dist"], 0.10)}
    rows = []
    for i in np.flatnonzero(months >= MIN_MONTHS):
        i = int(i)
        if st.days[i] not in sampled:
            continue
        row = {"day_no": st.days[i].toordinal(), "pass": bool(passes[PRIMARY["dist"]][i]), "pass10": bool(passes[0.10][i]), "year": st.days[i].year}
        for hzn in (20, 60):
            if i + hzn < len(st.c):
                a, b = nifty_close.get(st.days[i]), nifty_close.get(st.days[i + hzn])
                own = (st.c[i + hzn] / st.c[i] - 1) * 100
                row[f"ex{hzn}"] = own - (b / a - 1) * 100 if a and b else None
        rows.append(row)
    return rows


def premium_rows(st: Stock, entries: list[tuple], ctx, cache, root: str, calendar: list[date]) -> list[dict]:
    """MODELLED at-the-money monthly call bought at the next open after the break, sold at the close of the 2nd and 3rd session after it."""
    from backtest.tools import owner_method_study as o
    from backtest.tools import stock_ema45_hold_study as hold
    from backtest.tools.momentum_continuation_study import price_one
    want = sorted({k for _, t, e, _, _ in entries for k in (t, e, *(t + h for h in PREMIUM_HOLDS)) if k < len(st.days)})
    if not want:
        return []
    days = [st.days[k] for k in want]
    daily = st.bars     # development bars only: no holdout bar reaches the IV model
    ivs, expiries, steps, pricing, lot_of = o.model_inputs(ctx, cache, root, 1, days, daily, [b.session for b in daily], np.array([st.o[k] for k in want]))
    at = {k: j for j, k in enumerate(want)}
    left = lambda day, expiry: hold.sessions_left(calendar, day, expiry)
    out = []
    for _, t, e, _, _ in entries:
        if e != t + 1:
            continue
        for hp in PREMIUM_HOLDS:
            x = t + hp
            if x >= len(st.days) or iv_missing(ivs, at, (e, x)) or steps[at[e]] is None:
                continue
            found = hold.roll_plan(st.days, t, hp, expiries[at[t]], left)
            if not found:
                continue
            got = {}
            price_one(lambda sd, net, rupees, money, stress: got.setdefault(sd, (net, rupees, money, stress)), pricing, float(st.o[e]), float(st.c[x]),
                      o.at_clock(st.days[e], 0), o.at_clock(st.days[x], o.session_minutes(st.days[x])), found[0], steps[at[e]], ivs[at[e]], ivs[at[x]], lot_of(st.days[e], found[0]))   # T-3607: the lot known at entry
            if 0 in got:
                out.append({"hold": hp, "net_pct": got[0][0], "rupees": got[0][1], "stress_pct": got[0][3], "day_no": st.days[t].toordinal(), "year": st.days[t].year})
    return out


def iv_missing(ivs, at, keys) -> bool:
    return any(ivs[at[k]] is None for k in keys)


# ------------------------------------------------------------------------------------------------- the run

def run(data: Path, symbols: list[str] | None = None) -> dict:
    from backtest.core import engine
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest.tools import owner_method_study as o
    study.lower_priority()
    ctx, cache, windows, root = o.load_context(data)
    dev, holdout_from = windows["development"], windows["holdout_from"]
    block = (ctx.costs or {}).get("equity_delivery")
    if not block:
        import option_charges as oc
        block = oc.load_costs()["equity_delivery"]
    regime = engine.regime_labeller(ctx)
    nifty = study.development_bars(cache.daily(o.INDEX_SPOT_NAMES["NIFTY"]), dev, holdout_from)
    calendar = [b.session for b in nifty]
    nifty_close = {b.session: b.close for b in nifty}
    sampled = set(calendar[::EVERY_NTH])
    names = [(s, r) for s, r, g in study.universe(cache, root) if g == 1 and (not symbols or s in symbols)]
    trades = {name: defaultdict(list) for name in READINGS}
    control_a, control_b = defaultdict(list), defaultdict(list)
    premium, filt, skipped = [], [], 0
    rng = np.random.default_rng(3229)
    for k, (symbol, root_name) in enumerate(names):
        bars = study.development_bars(cache.daily(symbol), dev, holdout_from)
        if len(bars) < 300:
            skipped += 1
            continue
        st = Stock(symbol, bars)
        for name, cfg in READINGS.items():
            rows, entries = trade_rows(st, cfg, block, regime, name)
            for plan, r in rows.items():
                trades[name][plan].extend(r)
            if name == "primary":
                taken = {r["break_day"] for r in rows["chandelier"]}
                for plan, r in random_rows(st, [x for x in entries if st.days[x[1]].isoformat() in taken], cfg, block, rng).items():
                    control_a[plan].extend(r)
                for plan, r in trend_only_rows(st, cfg, block).items():
                    control_b[plan].extend(r)
                premium.extend(premium_rows(st, entries, ctx, cache, root_name, calendar))
        filt.extend(filter_rows(st, nifty_close, sampled))
        if k % 25 == 0:
            print(f"{k + 1}/{len(names)} {symbol}", file=sys.stderr, flush=True)
    return {"windows": {"range": windows["range"], "holdout_from": holdout_from}, "calendar": calendar, "trades": trades, "control_a": control_a, "control_b": control_b,
            "premium": premium, "filter": filt, "stocks": len(names) - skipped, "skipped": skipped, "bench": _bench()}


def _bench():
    from backtest import model_bound
    return (model_bound.benchmark() or {}).get("model_gain_rs_per_trade")


def _group(rows: list[dict], field: str) -> dict:
    groups = defaultdict(list)
    for r in rows:
        groups[r[field]].append(r)
    return {k: summary(v) for k, v in sorted(groups.items())}


def filter_table(rows: list[dict], flag: str) -> dict:
    out = {}
    for hzn in (20, 60):
        key = f"ex{hzn}"
        good = [r for r in rows if r.get(key) is not None]
        by_day = defaultdict(lambda: ([], []))
        for r in good:
            by_day[r["day_no"]][0 if r[flag] else 1].append(r[key])
        diffs = np.array([np.mean(a) - np.mean(b) for _, (a, b) in sorted(by_day.items()) if a and b])
        p = np.array([r[key] for r in good if r[flag]])
        f = np.array([r[key] for r in good if not r[flag]])
        # overlapping 20/60-session windows: the sampled days' differences are not independent, so t is read on days hzn sessions apart only
        thin = diffs[::max(1, hzn // EVERY_NTH)]
        t = float(thin.mean() / (thin.std(ddof=1) / np.sqrt(len(thin)))) if len(thin) > 2 and thin.std(ddof=1) > 0 else None
        out[f"{hzn} sessions"] = {"pass_n": len(p), "fail_n": len(f), "pass_mean": round(float(p.mean()), 2) if len(p) else None, "fail_mean": round(float(f.mean()), 2) if len(f) else None,
                                  "day_diff_mean": round(float(diffs.mean()), 2) if len(diffs) else None, "days": len(diffs), "t_thinned": round(t, 2) if t is not None else None}
    return out


def report(res: dict) -> dict:
    cal = res["calendar"]
    mid = cal[len(cal) // 2].toordinal()
    out = {"ticket": TICKET, "label": LABEL, "config_version": config_version(), "windows": res["windows"], "stocks": res["stocks"], "skipped": res["skipped"],
           "half_split": cal[len(cal) // 2].isoformat(), "readings": {}, "controls": {}, "bench_rs": res["bench"]}
    for name, plans in res["trades"].items():
        block = {}
        for plan in PLANS:
            rows = plans.get(plan, [])
            block[plan] = {**summary(rows), "first_half": summary([r for r in rows if r["day_no"] < mid]), "second_half": summary([r for r in rows if r["day_no"] >= mid]),
                           "ended_open": sum(1 for r in rows if r["reason"] == "end")}
            if name == "primary":
                block[plan].update({"by_year": _group(rows, "year"), "by_regime": _group(rows, "regime"), "by_pattern": _group(rows, "pattern")})
        out["readings"][name] = block
    sig = res["trades"]["primary"]["chandelier"]
    out["fires"] = {"per_year": {y: v["n"] for y, v in _group(sig, "year").items()}, "stocks_with_a_trade": len({r["symbol"] for r in sig})}
    out["controls"]["a_random_days"] = {plan: summary(rows) for plan, rows in res["control_a"].items()}
    out["controls"]["b_trend_only"] = {plan: summary(rows) for plan, rows in res["control_b"].items()}
    prem = defaultdict(list)
    for r in res["premium"]:
        prem[r["hold"]].append(r)
    bench = res["bench"]
    out["premium"] = {}
    for hp, rows in sorted(prem.items()):
        pct = np.array([r["net_pct"] for r in rows])
        rs = np.array([r["rupees"] for r in rows])
        day = np.array([r["day_no"] for r in rows])
        out["premium"][f"{hp} sessions"] = {"n": len(rows), "win_rate": round(float((pct > 0).mean() * 100), 1), "mean_net_pct": round(float(pct.mean()), 2), "t": clustered_t(pct, day),
                                            "mean_rs_lot": round(float(rs.mean())), "mean_rs_less_bench": round(float(rs.mean() - bench)) if bench is not None else None,
                                            "stress_mean_pct": round(float(np.mean([r["stress_pct"] for r in rows])), 2),
                                            "by_year": {y: round(float(np.mean([r["net_pct"] for r in rows if r["year"] == y])), 2) for y in sorted({r["year"] for r in rows})}}
    out["filter_alone"] = {"within 15 %": filter_table(res["filter"], "pass"), "within 10 %": filter_table(res["filter"], "pass10")}
    out["verdict"] = verdict(out)
    return out


def verdict(out: dict) -> dict:
    p = out["readings"]["primary"]["chandelier"]
    if not p.get("n"):
        return {"passes": False, "why": "no trades"}
    a = out["controls"]["a_random_days"].get("chandelier") or {}
    checks = {
        "t >= 3 after costs": (p.get("t") or 0) >= 3,
        "positive in both halves": (p["first_half"].get("mean_net_r") or -1) > 0 and (p["second_half"].get("mean_net_r") or -1) > 0,
        "every neighbour positive": all((v["chandelier"].get("mean_net_r") or -1) > 0 for k, v in out["readings"].items() if k != "primary"),
        "above random days (a)": p["mean_net_r"] > (a.get("mean_net_r") if a.get("mean_net_r") is not None else math.inf),
    }
    return {"passes": all(checks.values()), "checks": checks}


def tries() -> int:
    """Readings x plans, the premium holds on the primary, the per-pattern cut: every figure that could have been picked."""
    return len(READINGS) * len(PLANS) + len(PREMIUM_HOLDS) + len(PATTERNS)


def record(out: dict, evaluated_at: str) -> None:
    from backtest import trial_ledger
    here = Path(trial_ledger.__file__).resolve().parent
    v = out["verdict"]
    p = out["readings"]["primary"]["chandelier"]
    trial_ledger.append_jsonl(here / "research_searches.jsonl", [{
        "ticket": TICKET, "study": STUDY, "exploratory": True, "evaluated_at": evaluated_at, "config_version": out["config_version"], "combinations_tried": tries(),
        "note": (f"A trader's trend pullback method (Trading with Groww video, 6 Aug 2026) on development day bars of today's F&O stocks: monthly life-high trend filter, weekly RSI oversold, "
                 f"daily base candle, break of the base, stop under the base by 1 ATR, Chandelier or fixed holds; {'PASSED' if v['passes'] else 'did not pass'} the bar "
                 f"(primary Chandelier: {p.get('n')} trades, mean net R {p.get('mean_net_r')}, t {p.get('t')}); any rule promoted later carries this total; on top of the earlier totals")}])
    rows = [{"config_version": out["config_version"], "development": None, "development_span": out["windows"]["range"], "evaluated_at": evaluated_at, "family": "TREND_PULLBACK_T3229",
             "layer": "UNDERLYING_REPLAY", "scope": "RESEARCH", "source": "STUDY", "status": "STUDY_VARIANT", "study": STUDY, "ticket": TICKET, "variant": f"{name}|{plan}"}
            for name in READINGS for plan in PLANS]
    rows += [{**rows[0], "layer": "MODELLED", "variant": f"primary|premium {h} sessions"} for h in PREMIUM_HOLDS]
    rows += [{**rows[0], "variant": f"primary|chandelier|{pat}"} for pat in PATTERNS]
    trial_ledger.append_jsonl(here / "research_trials.jsonl", rows)


# ------------------------------------------------------------------------------------------------- text

def _s(x: dict) -> str:
    if not x or not x.get("n"):
        return "no trades"
    return (f"n {x['n']:>5}  win {x['win_rate']:>5.1f} %  mean net R {x['mean_net_r']:>+7.3f} (t {x['t']})  median R {x['median_net_r']:>+6.2f}  "
            f"mean net {x['mean_net_pct']:>+6.2f} % (t {x['t_pct']})  held {x['mean_hold']:>5.1f}  total Rs {x['total_rs']:>+11,}")


def text_of(out: dict) -> str:
    L = ["TREND PULLBACK METHOD (T-3229) - research only, exploratory, not advice. Written 8 Nov 2026.",
         "Source: Trading with Groww, 'What Millionaire Traders will not Tell You about Trading', https://www.youtube.com/watch?v=s-nNC0idizE (6 Aug 2026). His account, not a backtest.",
         out["label"], f"Development span {out['windows']['range']}, holdout from {out['windows']['holdout_from']} not read. Stocks {out['stocks']} (skipped {out['skipped']} with under 300 day bars).",
         f"Rules fixed first: core/backtest/studies/t3229_trend_pullback_preregistration.json; config {out['config_version']}; halves split at {out['half_split']}.", ""]
    v = out["verdict"]
    L.append(f"VERDICT: {'PASSES' if v['passes'] else 'DOES NOT PASS'} the project bar. " + "; ".join(f"{k}: {'yes' if ok else 'no'}" for k, ok in (v.get("checks") or {}).items()))
    L.append("")
    L.append("HOW OFTEN IT FIRES (primary, Chandelier, one position per stock): " + ", ".join(f"{y}: {n}" for y, n in out["fires"]["per_year"].items())
             + f"; {out['fires']['stocks_with_a_trade']} stocks had a trade.")
    L.append("")
    L.append("PRIMARY RULE, equity delivery after costs on Rs 1,00,000 a trade (R = move after costs over entry minus stop)")
    for plan, x in out["readings"]["primary"].items():
        L.append(f"  {plan:<11} {_s(x)}")
        L.append(f"  {'':<11} first half: {_s(x['first_half'])}")
        L.append(f"  {'':<11} second half: {_s(x['second_half'])}")
        if plan == "chandelier":
            L.append(f"  {'':<11} still open at the span's end (closed at the last close): {x['ended_open']}; top 10 % of trades: {x.get('top10')}")
    p = out["readings"]["primary"]["chandelier"]
    for cut in ("by_year", "by_regime", "by_pattern"):
        L.append(f"  Chandelier {cut.replace('_', ' ')}:")
        for k, x in (p.get(cut) or {}).items():
            L.append(f"    {str(k):<18} {_s(x)}")
    L.append("")
    L.append("NEIGHBOUR READINGS (one value changed each), Chandelier and hold 20:")
    for name, block in out["readings"].items():
        if name != "primary":
            L.append(f"  {name:<36} chandelier: {_s(block['chandelier'])}")
            L.append(f"  {'':<36} hold 20:    {_s(block['hold 20'])}")
    L.append("")
    L.append("CONTROLS (same plans):")
    for cname, block in out["controls"].items():
        for plan, x in block.items():
            L.append(f"  {cname:<14} {plan:<11} {_s(x)}" + (f"  top 10 %: {x['top10']}" if plan == "chandelier" and x.get("n") else ""))
    L.append("  c_ema_pullback: 7 Nov study (local-data/reviews/2026-11-07-system-review/ema-pullback-stops.txt): a touch of the 20 EMA was slightly WORSE than a random time,")
    L.append("    both ways, almost every year 2016-2024 (stock long, hold to the line same day: +0.40 bp against +2.49 bp at random). Intraday, a different horizon: set beside, not subtracted.")
    L.append("")
    L.append(f"MODELLED OPTION (UPPER BOUND): at-the-money monthly call bought at the next open, sold at the close; benchmark Rs {out['bench_rs']} a trade shown taken off.")
    for k, x in out["premium"].items():
        L.append(f"  {k}: n {x['n']}, win {x['win_rate']} %, mean net {x['mean_net_pct']:+.2f} % of premium (t {x['t']}), stressed {x['stress_mean_pct']:+.2f} %, "
                 f"Rs {x['mean_rs_lot']:+,} a lot, less benchmark Rs {x['mean_rs_less_bench']}; by year {x['by_year']}")
    L.append("")
    L.append("DOES THE MONTHLY LIFE-HIGH FILTER ALONE HELP? next 20 / 60 sessions' return less NIFTY 50's, every 5th session, passing against failing:")
    for k, block in out["filter_alone"].items():
        for hzn, x in block.items():
            L.append(f"  {k}, {hzn}: pass n {x['pass_n']} mean {x['pass_mean']} %, fail n {x['fail_n']} mean {x['fail_mean']} %, same-day difference {x['day_diff_mean']} % over {x['days']} days (t on non-overlapping days {x['t_thinned']})")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------------------------- T-3231: the nightly research rule (backtest/research_rules.py)

def research_rule(inp) -> list[dict]:
    """The primary plan (``find_signals`` + ``simulate``, Chandelier exit, one position at a time as ``trade_rows``) of the primary reading and its
    neighbours, long only; line "pullback". The stop is the base low minus one ATR; a position the Chandelier has not closed is OPEN."""
    from backtest.research_rules import event
    if len(inp.daily) < 300:
        return []
    st = Stock(inp.symbol, inp.daily)
    n, out = len(st.c), []
    for name, cfg in READINGS.items():
        if not inp.wants(name):
            continue
        free = -1
        for b, t, lo, top in find_signals(st.h, st.l, st.c, st.setup(cfg), st.code, st.base_low, cfg["base"], cfg["entry"]):
            if not np.isfinite(st.atr[t]) or not inp.scored(st.days[t]):
                continue
            stop = float(lo - st.atr[t])
            if cfg["entry"] == "close":
                if t + 1 >= n:
                    out.append(event("pullback", name, 1, st.days[t], None, float(top), stop, None, None, "OPEN"))
                    continue
                e, price = t + 1, float(st.o[t + 1])
            else:
                e, price = t, float(max(st.o[t], top))
            if price <= stop or e <= free:
                continue
            x, x_price, reason = simulate(st.o, st.h, st.l, st.c, st.atr, e, stop, "chandelier", t, cfg["chandelier"], skip_first_low=cfg["entry"] == "high")
            free = x
            if reason == "end":
                out.append(event("pullback", name, 1, st.days[t], st.days[e], float(top), stop, None, None, "OPEN", price))
            else:
                out.append(event("pullback", name, 1, st.days[t], st.days[e], float(top), stop, None, (x_price / price - 1) * 100, reason.upper(),
                                 price, x_price))
    return out


research_rule.tries = [("pullback", name) for name in READINGS]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--txt", type=Path, required=True)
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--evaluated-at", default="2026-11-08")
    args = ap.parse_args(argv)
    res = run(args.data, args.symbols.split(",") if args.symbols else None)
    out = report(res)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    args.txt.write_text(text_of(out), encoding="utf-8")
    if args.record:
        record(out, args.evaluated_at)
    print(text_of(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
