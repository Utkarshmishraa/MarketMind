"""T-634: backtest of the user's two NIFTY conditions (REPLAY / RESEARCH ONLY: nothing here changes a live rule,
idea, database or service, and nothing calls Kite).

The user's words (9 Oct 2026, "samples"):
    C1 "44 EMA + a big green 15-minute candle"
    C2 "Supertrend green on both the 5-minute and the 15-minute charts"

Objective, PRE-DECLARED definitions (fixed before any outcome was computed; report:
docs/research/2026-10-t634-user-conditions-backtest.md section 1):

C1  EMA(44) on 15-minute closes. Signal bar = a CLOSED 15-minute bar that is green (close > open), whose body
    (close - open) >= k x ATR(14, 15m) of the PREVIOUS closed bar (k in {1.0, 1.5}) and which closes in the top 25 % of
    its own range ((close - low) >= 0.75 x (high - low)). EMA relation, two variants:
      (a) reclaim: low <= EMA(44) < close (the bar opened below or touched the EMA and closed above it);
      (b) trend:   close > EMA(44) and EMA(44) - EMA(44)[3 bars earlier] > 0.
    Entry: the next 15-minute open (= the open of the 5-minute bar that starts at the signal bar's close).
C2  Supertrend(period, multiplier) in {(10, 3), (7, 3)} on 5-minute AND 15-minute bars. At each 5-minute bar close,
    the 15-minute state is that of the last CLOSED 15-minute bar (close time <= the 5-minute close). Trigger: both green
    at this 5-minute close AND at least one of them has just turned green (the 5-minute flipped on this bar, or the
    15-minute state sampled at this close differs from the one sampled at the previous 5-minute close). Entry: next
    5-minute open.
Both: entry inside the session window of mia/market_schedule.py (INDEX segment, per date: 09:15-15:30 before the
    closing-auction era, 09:15-15:15 since 3 Aug 2026), from the open (no opening no-trade window, T-874 / T-2122),
    not after risk.yaml last_new_entry_time_ist. Frequency variants: (i) the first eligible trigger of the day,
    (ii) every trigger with a COOLDOWN_MINUTES gap between taken entries (to calibrate).
Indicators are computed on the continuous series across sessions (as a chart does), exactly as TradingView documents
    them (read 9 Oct 2026): EMA alpha 2/(n+1) seeded with the SMA
    (https://www.tradingview.com/support/solutions/43000502589-exponential-moving-average-ema/); ATR = RMA (Wilder) of
    true range (https://www.tradingview.com/support/solutions/43000501823-average-true-range-atr/; Wilder 1978); RSI with
    RMA gains/losses (https://www.tradingview.com/support/solutions/43000502338-relative-strength-index-rsi/); DMI/ADX
    (https://www.tradingview.com/support/solutions/43000502250-directional-movement-dmi/); Supertrend after Olivier
    Seban, TradingView's band ratchet and flip rule
    (https://www.tradingview.com/support/solutions/43000634738-supertrend/). TradingView reports direction -1 for an
    up-trend; this module uses UP = +1 (green) and DOWN = -1 (red).

Outcomes (D-19: underlying first): forward return at +15/+30/+60 minutes and at the session's INDEX close, MFE/MAE
to the exit in ATR units, and T1-before-stop with stop = STOP_ATR x ATR(14, 15m) and T1 in TARGETS_ATR x ATR, exit at
config/early_exit.yaml last_exit_ist (bars on 5-minute resolution: a bar touching both counts as the stop, a gap through
a level fills at the open). No-skill comparisons: (1) the timed driftless random walk of T-557
(target_exit_study.no_skill_rate_timed, the trade's own variance and time left), (2) an empirical "every bar" baseline:
a long entry at EVERY eligible 5-minute open with the same distances and exit, matched to each signal's entry slot
(it carries NIFTY's drift and the same 5-minute discretisation). Then the MODELLED ATM CE premium (Black-Scholes, the
backtest's realised-volatility IV proxy, repo expiry calendar and 3-session floor, today's lot) net of
config/costs.yaml; it is MODELLED, never a real option price.

    python -m replay_lab.tools.user_conditions_study split            # sessions + dev / held-out split only
    python -m replay_lab.tools.user_conditions_study run --json r.json --md tables.md

Data: the deployed backtest cache (MIA_BACKTEST_DATA_DIR) through replay_lab.backtest.data.Cache, read only.
"""
from __future__ import annotations

import argparse
import bisect
import functools
import gzip
import json
import math
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

import yaml

from orchestrator.ideas.options import bs_price
from orchestrator.ideas.series import IST, Bar
from market_contracts import indicators as mi
from market_contracts.indicators import ema

MIA = Path(__file__).resolve().parents[2]
SYMBOL, UNDERLYING = "NIFTY 50", "NIFTY"
UP, DOWN = 1, -1
FIVE, FIFTEEN = timedelta(minutes=5), timedelta(minutes=15)

# ── pre-declared grid (9 Oct 2026, before any outcome was computed) ────────────────────────────────────────────
EMA_LEN, ATR_LEN, RSI_LEN, ADX_LEN = 44, 14, 14, 14
BODY_K = (1.0, 1.5)
TOP_SHARE = 0.75                     # close in the top 25 % of the range
EMA_SLOPE_BARS = 3
ST_PARAMS = ((10, 3.0), (7, 3.0))
COOLDOWN_MINUTES = 60                # variant (ii): to calibrate
STOP_ATR = 1.0
TARGETS_ATR = (1.0, 1.5)
MIN_SESSION_SHARE = 0.9              # a session with fewer bars than this share of its schedule is dropped
MIN_HELD_OUT = 30                    # verdict: fewer held-out signals -> "too few signals"
BOOTSTRAP, SEED = 2000, 634
# The conditions were posted on 9 Oct 2026; that session is never held out (T-219 rule), as in T-557.
LOOKED_AT = ("2026-10-09",)
PRIMARY = {"C1": "C1 k1.0 b-trend ii", "C2": "C2 ST10x3 ii"}    # pre-declared primary variant per condition


def variant_names() -> list[tuple[str, dict]]:
    out = []
    for k in BODY_K:
        for rel in ("a-reclaim", "b-trend"):
            for freq in ("i", "ii"):
                out.append((f"C1 k{k:.1f} {rel} {freq}", {"cond": "C1", "k": k, "rel": rel[0], "freq": freq}))
    for p, m in ST_PARAMS:
        for freq in ("i", "ii"):
            out.append((f"C2 ST{p}x{m:g} {freq}", {"cond": "C2", "st": (p, m), "freq": freq}))
    return out


# ── indicators (TradingView definitions, see module docstring) ──────────────────────────────────────────────

def _seeded(values: list, n: int, alpha: float) -> list:
    """Recursive average seeded with the SMA of the first n defined values (TradingView ta.ema / ta.rma)."""
    out: list = [None] * len(values)
    acc, window = None, []
    for i, v in enumerate(values):
        if v is None:
            continue
        if acc is None:
            window.append(v)
            if len(window) == n:
                acc = sum(window) / n
                out[i] = acc
        else:
            acc = alpha * v + (1 - alpha) * acc
            out[i] = acc
    return out


def rma(values: list, n: int) -> list:
    """RMA over a series with leading None values (the DMI below); a series without them is ``mi.rma``."""
    return _seeded(values, n, 1.0 / n)


# T-2496: true range, ATR and RSI are the ONE implementation (market_contracts.indicators; same values as the copies
# that were here: SMA-seeded Wilder, first TR = high - low). ADX and Supertrend stay here: their TradingView
# definitions differ from the shared TA-Lib ones in the warm-up (DMI seeded with bar 0's range; Supertrend starts DOWN
# with nz() bands), so replacing them would change this pre-declared study's results.
def true_range(bars: list[Bar]) -> list[float]:
    return mi.true_range([b.high for b in bars], [b.low for b in bars], [b.close for b in bars])


def atr(bars: list[Bar], n: int) -> list:
    return mi.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], n)


rsi = mi.rsi


def adx(bars: list[Bar], n: int) -> list:
    plus_dm, minus_dm = [None], [None]
    for a, b in zip(bars, bars[1:]):
        upm, dnm = b.high - a.high, a.low - b.low
        plus_dm.append(upm if upm > dnm and upm > 0 else 0.0)
        minus_dm.append(dnm if dnm > upm and dnm > 0 else 0.0)
    tr = rma(true_range(bars), n)
    sp, sm = rma(plus_dm, n), rma(minus_dm, n)
    dx: list = []
    for t, p, m in zip(tr, sp, sm):
        if t is None or p is None or m is None or t == 0:
            dx.append(None)
            continue
        pdi, mdi = 100 * p / t, 100 * m / t
        s = pdi + mdi
        dx.append(abs(pdi - mdi) / (s if s != 0 else 1))
    return [None if v is None else 100 * v for v in rma(dx, n)]


def supertrend(bars: list[Bar], period: int, mult: float) -> tuple[list, list]:
    """(line, direction) per bar; direction UP (+1, green) / DOWN (-1, red); None during the ATR warm-up.
    TradingView: bands = hl2 -/+ mult x ATR; lower band only rises (unless the previous close fell below it), upper
    band only falls (unless the previous close rose above it); down until the ATR exists; if the previous line was the
    upper band the trend turns up when close > upper band, else it turns down when close < lower band."""
    a = atr(bars, period)
    line: list = [None] * len(bars)
    direction: list = [None] * len(bars)
    prev_lower = prev_upper = prev_st = None
    for i, b in enumerate(bars):
        if a[i] is None:
            continue
        hl2 = (b.high + b.low) / 2
        lo_basic, up_basic = hl2 - mult * a[i], hl2 + mult * a[i]
        pl, pu = prev_lower or 0.0, prev_upper or 0.0              # Pine nz()
        prev_close = bars[i - 1].close
        lower = lo_basic if (lo_basic > pl or prev_close < pl) else pl
        upper = up_basic if (up_basic < pu or prev_close > pu) else pu
        if i == 0 or a[i - 1] is None:
            d = DOWN
        elif prev_st == pu:
            d = UP if b.close > upper else DOWN
        else:
            d = DOWN if b.close < lower else UP
        st = lower if d == UP else upper
        line[i], direction[i] = st, d
        prev_lower, prev_upper, prev_st = lower, upper, st
    return line, direction


# ── repo rules ──────────────────────────────────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def schedule():
    import market_schedule
    return market_schedule.load()


@functools.lru_cache(maxsize=None)
def index_window(day: date) -> tuple[datetime, datetime] | None:
    """[open, close) of the INDEX segment's continuous session on ``day`` (config/session_schedule.yaml, T-360)."""
    w = schedule().window(day, "INDEX", any_day=True)   # F1: recorded bars prove the session
    return (datetime.combine(day, w[0], IST), datetime.combine(day, w[1], IST)) if w else None


def _yaml(name: str) -> dict:
    return yaml.safe_load((MIA / "config" / name).read_text(encoding="utf-8")) or {}


def _find(d, key):
    """First value of ``key`` anywhere in a nested mapping (config files keep these keys in named blocks)."""
    if isinstance(d, dict):
        if key in d:
            return d[key]
        for v in d.values():
            r = _find(v, key)
            if r is not None:
                return r
    return None


@functools.lru_cache(maxsize=1)
def rules() -> dict:
    """Repo values: risk.yaml last_new_entry_time_ist, early_exit.yaml
    last_exit_ist, ideas.yaml staged.index_min_sessions_to_expiry."""
    risk = _yaml("risk.yaml")
    # T-873 / T-874: anchors ('INDEX.close') resolved for today's schedule era; the opening no-trade window is removed
    import market_schedule
    from market_contracts.session_date import ist_today
    today = ist_today()   # F4: the IST day
    return {"no_trade_min": 0,   # T-2122: the null opening window is deleted from risk.yaml
            "last_entry": market_schedule.resolve_time(_find(risk, "last_new_entry_time_ist"), today),
            "last_exit": market_schedule.resolve_time(_find(_yaml("early_exit.yaml"), "last_exit_ist"), today),
            "min_sessions_expiry": int(_find(_yaml("ideas.yaml").get("staged") or {}, "index_min_sessions_to_expiry"))}


def entry_window(day: date) -> tuple[datetime, datetime, datetime] | None:
    """(earliest entry, latest entry, exit) for ``day``; exit = min(early_exit last_exit_ist, INDEX close)."""
    w = index_window(day)
    if w is None:
        return None
    r = rules()
    exit_at = min(datetime.combine(day, r["last_exit"], IST), w[1])
    return w[0] + timedelta(minutes=r["no_trade_min"]), datetime.combine(day, r["last_entry"], IST), exit_at


# ── data frame ──────────────────────────────────────────────────────────────────────────────────────────────

def filter_sessions(bars5: list[Bar]) -> tuple[dict[date, list[Bar]], dict[str, list[str]]]:
    """5-minute bars per session inside the INDEX continuous window; short sessions dropped (muhurat, gaps)."""
    by: dict[date, list[Bar]] = {}
    for b in bars5:
        by.setdefault(b.session, []).append(b)
    keep, dropped = {}, {"no schedule": [], "short session": []}
    for day in sorted(by):
        w = index_window(day)
        if w is None:
            dropped["no schedule"].append(day.isoformat())
            continue
        rows = [b for b in by[day] if w[0] <= b.ts and b.ts + FIVE <= w[1]]
        expected = int((w[1] - w[0]).total_seconds() // 300)
        if len(rows) < MIN_SESSION_SHARE * expected:
            dropped["short session"].append(day.isoformat())
            continue
        keep[day] = rows
    return keep, dropped


def resample15(day: date, rows: list[Bar]) -> list[Bar]:
    """15-minute bars aligned to the session open of the schedule (09:15 + k x 15)."""
    open_at = index_window(day)[0]
    out: dict[datetime, list[Bar]] = {}
    for b in rows:
        k = int((b.ts - open_at).total_seconds() // 900)
        out.setdefault(open_at + k * FIFTEEN, []).append(b)
    return [Bar(s, g[0].open, max(x.high for x in g), min(x.low for x in g), g[-1].close, sum(x.volume for x in g))
            for s, g in sorted(out.items())]


@dataclass
class Frame:
    b5: list[Bar]
    b15: list[Bar]
    c5: list[datetime] = field(default_factory=list)       # close times
    c15: list[datetime] = field(default_factory=list)
    at5: dict = field(default_factory=dict)                 # bar open ts -> index
    first5: dict = field(default_factory=dict)              # session -> first index
    last5: dict = field(default_factory=dict)
    first15: dict = field(default_factory=dict)
    ind: dict = field(default_factory=dict)
    day_cache: dict = field(default_factory=dict)


def build_frame(by_session: dict[date, list[Bar]]) -> Frame:
    b5, b15 = [], []
    fr = Frame(b5, b15)
    for day in sorted(by_session):
        rows = by_session[day]
        fr.first5[day] = len(b5)
        b5.extend(rows)
        fr.last5[day] = len(b5) - 1
        fr.first15[day] = len(b15)
        b15.extend(resample15(day, rows))
    fr.c5 = [b.ts + FIVE for b in b5]
    fr.c15 = [b.ts + FIFTEEN for b in b15]
    fr.at5 = {b.ts: i for i, b in enumerate(b5)}
    closes15 = [b.close for b in b15]
    fr.ind = {"ema15": ema(closes15, EMA_LEN), "atr15": atr(b15, ATR_LEN), "rsi15": rsi(closes15, RSI_LEN),
              "adx15": adx(b15, ADX_LEN)}
    for p, m in ST_PARAMS:
        fr.ind[("st5", p, m)] = supertrend(b5, p, m)[1]
        fr.ind[("st15", p, m)] = supertrend(b15, p, m)[1]
    return fr


def last_closed15(fr: Frame, at: datetime) -> int:
    """Index of the last 15-minute bar CLOSED at or before ``at`` (-1 if none): no look-ahead."""
    return bisect.bisect_right(fr.c15, at) - 1


# ── triggers ────────────────────────────────────────────────────────────────────────────────────────────────

def _eligible_entry(fr: Frame, signal_close: datetime) -> int | None:
    """5-minute index of the entry bar (opens at the signal close, same session, inside the entry window)."""
    i = fr.at5.get(signal_close)
    if i is None:
        return None
    win = entry_window(fr.b5[i].session)
    if win is None or not (win[0] <= signal_close <= win[1]) or signal_close >= win[2]:
        return None
    return i


def triggers_c1(fr: Frame, k: float, rel: str) -> list[tuple[int, int]]:
    """[(15-minute signal index, 5-minute entry index)] for C1 (rel 'a' reclaim / 'b' rising EMA)."""
    e, a = fr.ind["ema15"], fr.ind["atr15"]
    out = []
    for j in range(EMA_SLOPE_BARS, len(fr.b15)):
        b = fr.b15[j]
        if e[j] is None or a[j - 1] is None or e[j - EMA_SLOPE_BARS] is None:
            continue
        rng = b.high - b.low
        if not (b.close > b.open and rng > 0 and b.close - b.open >= k * a[j - 1]
                and b.close - b.low >= TOP_SHARE * rng):
            continue
        if rel == "a" and not (b.low <= e[j] < b.close):
            continue
        if rel == "b" and not (b.close > e[j] and e[j] - e[j - EMA_SLOPE_BARS] > 0):
            continue
        i = _eligible_entry(fr, fr.c15[j])
        if i is not None:
            out.append((j, i))
    return out


def triggers_c2(fr: Frame, period: int, mult: float) -> list[tuple[int, int]]:
    """[(5-minute signal index, 5-minute entry index)] for C2."""
    d5, d15 = fr.ind[("st5", period, mult)], fr.ind[("st15", period, mult)]
    out = []
    j_prev = last_closed15(fr, fr.c5[0])
    for i in range(1, len(fr.b5) - 1):
        j = last_closed15(fr, fr.c5[i])
        jp, j_prev = j_prev, j
        if j < 1 or jp < 0 or d5[i] is None or d5[i - 1] is None or d15[j] is None or d15[jp] is None:
            continue
        if d5[i] != UP or d15[j] != UP:
            continue
        if not (d5[i - 1] == DOWN or d15[jp] == DOWN):
            continue
        e = _eligible_entry(fr, fr.c5[i])
        if e is not None:
            out.append((i, e))
    return out


def apply_frequency(fr: Frame, trig: list[tuple[int, int]], freq: str) -> list[tuple[int, int]]:
    out, last_day, last_at = [], None, None
    for s, e in trig:
        day, at = fr.b5[e].session, fr.b5[e].ts
        if freq == "i":
            if day != last_day:
                out.append((s, e))
                last_day = day
        else:
            if day != last_day or at >= last_at + timedelta(minutes=COOLDOWN_MINUTES):
                out.append((s, e))
                last_day, last_at = day, at
    return out


# ── outcomes ────────────────────────────────────────────────────────────────────────────────────────────────

def simulate(path: list[Bar], entry: float, stop: float, target: float) -> tuple[str, float, int]:
    """(reason, exit price, path index) for a long: gap through a level fills at the open; a bar touching both is the
    stop (T-053 stop_first); otherwise the last bar's close (time exit)."""
    for n, b in enumerate(path):
        if b.open <= stop:
            return "stop", b.open, n
        if b.open >= target:
            return "target", b.open, n
        if b.low <= stop:
            return "stop", stop, n
        if b.high >= target:
            return "target", target, n
    return "time", path[-1].close, len(path) - 1


def exit_path(fr: Frame, e: int) -> list[Bar]:
    day = fr.b5[e].session
    exit_at = entry_window(day)[2]
    out = []
    for i in range(e, fr.last5[day] + 1):
        if fr.c5[i] > exit_at:
            break
        out.append(fr.b5[i])
    return out


@dataclass(eq=False)
class Market:
    """Daily context, modelled-option inputs and costs (shared by every row)."""
    daily: list[Bar]
    model: dict
    costs: dict
    lot: int
    base_step: float
    ref_spot: float
    pcr: dict = field(default_factory=dict)
    _days: list = field(default_factory=list)
    _atr_pct: list = field(default_factory=list)
    _atr: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self._days = [b.session for b in self.daily]
        self._atr = atr(self.daily, ATR_LEN)
        self._atr_pct = [None if a is None else 100 * a / b.close for a, b in zip(self._atr, self.daily)]

    def prev_index(self, day: date) -> int:
        return bisect.bisect_left(self._days, day) - 1

    @functools.lru_cache(maxsize=None)
    def day_info(self, day: date) -> dict | None:
        p = self.prev_index(day)
        if p < 30 or self._atr[p] is None:
            return None
        prev = self.daily[p]
        hist = [v for v in self._atr_pct[max(0, p - 251):p + 1] if v is not None]
        pct = 100 * sum(v <= self._atr_pct[p] for v in hist) / len(hist)
        from replay_lab.backtest.engine import realised_vol
        return {"prev_close": prev.close, "pdh": prev.high, "pdl": prev.low, "datr": self._atr[p], "atr_pctile": pct,
                "vol": realised_vol(self.daily[:p + 1], self.model)}

    @functools.lru_cache(maxsize=None)
    def contract(self, day: date, day_open: float) -> tuple[date, float] | None:
        """(expiry, strike step) of the ATM CE: nearest modelled NIFTY expiry with >= the ideas.yaml index session floor."""
        import market_schedule
        from replay_lab.backtest.engine import modelled_expiries, nice_step
        hol = schedule().holidays
        for exp in modelled_expiries(UNDERLYING, day, self.model, holidays=hol):
            if market_schedule.trading_sessions_to_expiry(day, exp, holidays=hol) >= rules()["min_sessions_expiry"]:
                return exp, nice_step(self.base_step * day_open / self.ref_spot)
        return None

    @functools.lru_cache(maxsize=None)
    def is_expiry(self, day: date) -> bool:
        from replay_lab.backtest.engine import modelled_expiries
        ex = modelled_expiries(UNDERLYING, day, self.model, holidays=schedule().holidays)
        return bool(ex) and ex[0] == day

    def pcr_at(self, at: datetime) -> float | None:
        rows = self.pcr.get(at.date())
        if not rows:
            return None
        k = bisect.bisect_right(rows, (at, float("inf"))) - 1
        return rows[k][1] if k >= 0 else None


def _years(expiry: date, at: datetime) -> float:
    from replay_lab.tools.target_exit_study import _expiry_at
    end = _expiry_at(expiry)
    return max((end - at).total_seconds() / (365 * 86400), 1e-6) if end else 1e-6


def premium_leg(mk: Market, day: date, day_open: float, entry: float, entry_at: datetime, exit_px: float,
                exit_at: datetime, vol: float | None) -> float | None:
    """Net rupees per lot of the MODELLED ATM CE bought at entry and sold at the underlying's exit."""
    from replay_lab.outcomes import costs_for
    c = mk.contract(day, day_open)
    if c is None or vol is None:
        return None
    expiry, step = c
    strike = round(entry / step) * step
    rate = float(mk.model.get("risk_free_rate", 0.0))
    p_in = bs_price(entry, strike, _years(expiry, entry_at), vol, rate, "CE")
    p_out = bs_price(exit_px, strike, _years(expiry, exit_at), vol, rate, "CE")
    if p_in <= 0:
        return None
    cost = costs_for(p_in, p_out, mk.lot, 1, mk.costs)["total"]
    return (p_out - p_in) * mk.lot - cost


def bucket(value, edges: list[float], labels: list[str]) -> str:
    if value is None:
        return "n/a"
    for edge, label in zip(edges, labels):
        if value < edge:
            return label
    return labels[-1]


def context(fr: Frame, mk: Market, e: int, signal_at: datetime, info: dict) -> dict:
    """Market context at the trigger (everything known at the signal close, except the hindsight day type)."""
    day = fr.b5[e].session
    first, last = fr.first5[day], fr.last5[day]
    s_open = fr.b5[first].open
    entry = fr.b5[e].open
    j = last_closed15(fr, signal_at)
    a15 = fr.ind["atr15"][j]
    if day not in fr.day_cache:
        rows = fr.b5[first:last + 1]
        pref = [0.0]
        for b in rows:
            pref.append(pref[-1] + (b.high + b.low + b.close) / 3)
        fr.day_cache[day] = (max(b.high for b in rows), min(b.low for b in rows), rows[-1].close, pref)
    hi, lo, s_close, pref = fr.day_cache[day]
    k = e - first                      # bars known before the entry bar (signal close = entry bar open)
    twap = pref[k] / k if k else None
    or_bar = fr.b15[fr.first15[day]]
    shape = abs(s_close - s_open) / (hi - lo) if hi > lo else 0.0
    gap = 100 * (s_open - info["prev_close"]) / info["prev_close"]
    t = fr.b5[e].ts.astimezone(IST).time()
    ema_d = (entry - fr.ind["ema15"][j]) / a15 if a15 and fr.ind["ema15"][j] is not None else None
    run = (entry - s_open) / info["datr"]
    pcr = mk.pcr_at(signal_at)
    return {
        "time of day": "09:30-10:30" if t < time(10, 30) else "10:30-12:30" if t < time(12, 30) else "12:30-14:45",
        "gap": bucket(gap, [-0.5, -0.1, 0.1, 0.5], ["< -0.5 %", "-0.5 to -0.1 %", "-0.1 to +0.1 %", "+0.1 to +0.5 %",
                                                    ">= +0.5 %"]),
        "vs TWAP (VWAP proxy)": "n/a" if twap is None else "above" if entry > twap else "at/below",
        "vs previous day": "above PDH" if entry > info["pdh"] else "below PDL" if entry < info["pdl"] else "inside",
        "vs opening range (first 15 min)": ("above OR high" if entry > or_bar.high else "below OR low"
                                            if entry < or_bar.low else "inside OR"),
        "RSI(14, 15m)": bucket(fr.ind["rsi15"][j], [50, 60, 70], ["< 50", "50-60", "60-70", ">= 70"]),
        "ADX(14, 15m)": bucket(fr.ind["adx15"][j], [20, 25, 40], ["< 20", "20-25", "25-40", ">= 40"]),
        "ATR regime (daily ATR % pctile, 1y)": bucket(info["atr_pctile"], [100 / 3, 200 / 3],
                                                      ["low third", "middle third", "high third"]),
        "day type (HINDSIGHT)": ("trend up" if shape >= 0.6 and s_close > s_open else "trend down" if shape >= 0.6
                                 else "range / mixed"),
        "expiry day": "expiry day" if mk.is_expiry(day) else "not expiry",
        "day of week": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][day.weekday()],
        "distance from EMA44 (ATR15)": bucket(ema_d, [0, 0.5, 1, 2], ["< 0", "0-0.5", "0.5-1", "1-2", ">= 2"]),
        "run from open (daily ATR)": bucket(run, [-0.5, 0, 0.5, 1], ["< -0.5", "-0.5-0", "0-0.5", "0.5-1", ">= 1"]),
        "PCR (insight archive)": bucket(pcr, [0.8, 1.0, 1.2], ["< 0.8", "0.8-1.0", "1.0-1.2", ">= 1.2"])
        if pcr is not None else "not recorded",
    }


def outcome_row(fr: Frame, mk: Market, e: int, signal_at: datetime, with_rw: bool = True) -> dict | None:
    from replay_lab.backtest.engine import equity_costs
    from replay_lab.tools.target_exit_study import no_skill_rate_timed
    day = fr.b5[e].session
    info = mk.day_info(day)
    j = last_closed15(fr, signal_at)
    a15 = fr.ind["atr15"][j] if j >= 0 else None
    if info is None or not a15:
        return None
    path = exit_path(fr, e)
    if not path:
        return None
    entry, entry_at = path[0].open, path[0].ts
    risk = STOP_ATR * a15
    day_open = fr.b5[fr.first5[day]].open
    row = {"session": day.isoformat(), "entry_at": entry_at.isoformat(), "slot": entry_at.astimezone(IST).strftime("%H:%M"),
           "entry": entry, "atr15": round(a15, 2)}
    closes = [entry] + [b.close for b in path]
    var_min = sum((y - x) ** 2 for x, y in zip(closes, closes[1:])) / max(len(closes) - 1, 1) / 5.0
    for m in TARGETS_ATR:
        reason, px, n = simulate(path, entry, entry - risk, entry + m * a15)
        gross = (px - entry) / risk
        cost = equity_costs(entry, px, mk.lot, "BUY", mk.costs["futures"])["total"]
        tag = f"t{m:g}"
        row[f"{tag}_reason"] = reason
        row[f"{tag}_hit"] = int(reason == "target")
        row[f"{tag}_gross_r"] = round(gross, 4)
        row[f"{tag}_net_r"] = round(gross - cost / (risk * mk.lot), 4)
        if with_rw:
            row[f"{tag}_rw"] = round(no_skill_rate_timed(entry, entry - risk, entry + m * a15, var_min, len(path) * 5), 4)
        prem = premium_leg(mk, day, day_open, entry, entry_at, px, path[n].ts + FIVE, info["vol"])
        row[f"{tag}_prem"] = None if prem is None else round(prem, 2)
    for h in (15, 30, 60):
        k = fr.at5.get(entry_at + timedelta(minutes=h) - FIVE)
        row[f"fwd{h}"] = (round((fr.b5[k].close - entry) / a15, 4)
                          if k is not None and fr.b5[k].session == day else None)
    row["fwd_close"] = round((fr.b5[fr.last5[day]].close - entry) / a15, 4)
    row["mfe"] = round((max(b.high for b in path) - entry) / a15, 4)
    row["mae"] = round((entry - min(b.low for b in path)) / a15, 4)
    row["ctx"] = context(fr, mk, e, signal_at, info)
    return row


# ── loading ─────────────────────────────────────────────────────────────────────────────────────────────────

def load_pcr(archive: Path) -> dict[date, list[tuple[datetime, float]]]:
    """NIFTY PCR per minute (nearest expiry row) from the insight archive (chain_snapshots.jsonl.gz), read only."""
    out: dict[date, list] = {}
    if not archive.is_dir():
        return out
    for d in sorted(archive.iterdir()):
        f = d / "chain_snapshots.jsonl.gz"
        if not f.is_file():
            continue
        best: dict[datetime, tuple[str, float]] = {}
        with gzip.open(f, "rt", encoding="utf-8") as handle:
            for line in handle:
                r = json.loads(line)
                if r.get("symbol") != UNDERLYING or r.get("pcr") is None:
                    continue
                at = datetime.fromisoformat(r["captured_at"])
                if at not in best or r["expiry"] < best[at][0]:
                    best[at] = (r["expiry"], float(r["pcr"]))
        if best:
            out[date.fromisoformat(d.name)] = sorted((k, v[1]) for k, v in best.items())
    return out


def load_all() -> tuple[Frame, Market, dict]:
    from replay_lab.backtest import data_root, load_config
    from replay_lab.backtest.data import Cache, strike_step
    from replay_lab.outcomes import load_costs
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    bars5 = cache.bars("5minute", SYMBOL)
    daily = cache.daily(SYMBOL)
    cat = cache.contracts().get(UNDERLYING, [])
    by_session, dropped = filter_sessions(bars5)
    fr = build_frame(by_session)
    model = (config.get("engine") or {}).get("modelled") or {}
    ref = daily[-1].close
    archive = Path(os.getenv("MIA_ARCHIVE_DIR", "/var/lib/mia/jobs/archive"))   # T-1640: the jobs-owned volume
    mk = Market(daily, model, load_costs(), int(cat[0].lot_size), float(strike_step(cat, ref) or 50.0), ref,
                load_pcr(archive))
    meta = {"bars5": len(bars5), "bars5_kept": len(fr.b5), "bars15": len(fr.b15), "sessions": len(by_session),
            "first": min(by_session).isoformat(), "last": max(by_session).isoformat(),
            "dropped": {k: v for k, v in dropped.items()}, "lot": mk.lot, "base_step": mk.base_step,
            "costs_version": mk.costs.get("config_version"), "costs_as_of": mk.costs.get("as_of"),
            "pcr_days": sorted(d.isoformat() for d in mk.pcr), "rules": {k: str(v) for k, v in rules().items()}}
    return fr, mk, meta


def split(sessions: list[date]) -> tuple[set[str], set[str]]:
    from replay_lab.splits import calibration_sessions, chronological_split
    seen = set(calibration_sessions()) | set(LOOKED_AT)
    dev, hold = chronological_split(sorted(sessions), calibration=seen)
    return {d.isoformat() for d in dev}, {d.isoformat() for d in hold}


# ── statistics ──────────────────────────────────────────────────────────────────────────────────────────────

def wilson(k: int, n: int, z: float = 1.96):
    from replay_lab.tools.target_exit_study import wilson as w
    return w(k, n, z)


def boot(rows: list[dict], key: str):
    from replay_lab.tools.target_exit_study import _bootstrap
    by: dict[str, list] = {}
    for r in rows:
        if r.get(key) is None:
            continue
        s = by.setdefault(r["session"], [0.0, 0])
        s[0] += r[key]
        s[1] += 1
    return _bootstrap(list(by.values()), BOOTSTRAP, SEED)


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


class Baseline:
    """Every-bar baseline aggregated per entry slot and per context bucket (streaming; no rows kept)."""

    KEYS = ("t1_hit", "t1.5_hit", "t1_net_r", "t1.5_net_r", "t1_prem", "t1.5_prem", "fwd15", "fwd30", "fwd60",
            "fwd_close")

    def __init__(self) -> None:
        self.cells: dict[tuple, dict] = {}

    def add(self, part: str, row: dict) -> None:
        keys = []
        for p in (part, "all"):
            keys += [(p, "slot", row["slot"]), (p, "all", "all")] + [(p, dim, b) for dim, b in row["ctx"].items()]
        for key in keys:
            c = self.cells.setdefault(key, {})
            for k in self.KEYS:
                v = row.get(k)
                if v is not None:
                    s = c.setdefault(k, [0.0, 0])
                    s[0] += v
                    s[1] += 1

    def mean(self, part: str, dim: str, b: str, key: str):
        s = (self.cells.get((part, dim, b)) or {}).get(key)
        return s[0] / s[1] if s and s[1] else None

    def matched(self, part: str, rows: list[dict], key: str):
        """Baseline mean of ``key`` at each row's own entry slot, averaged over the rows (time-of-day matched)."""
        return _mean([self.mean(part, "slot", r["slot"], key) for r in rows])


def summarise(rows: list[dict], base: Baseline, part: str) -> dict:
    n = len(rows)
    out = {"n": n, "sessions": len({r["session"] for r in rows})}
    if not n:
        return out
    for m in TARGETS_ATR:
        t = f"t{m:g}"
        hits = sum(r[f"{t}_hit"] for r in rows)
        stops = sum(r[f"{t}_reason"] == "stop" for r in rows)
        prem = [r[f"{t}_prem"] for r in rows if r[f"{t}_prem"] is not None]
        out[t] = {"hit": hits / n, "ci": wilson(hits, n), "stop": stops / n, "time": 1 - (hits + stops) / n,
                  "rw": _mean([r[f"{t}_rw"] for r in rows]), "base_hit": base.matched(part, rows, f"{t}_hit"),
                  "gross_r": _mean([r[f"{t}_gross_r"] for r in rows]), "net_r": _mean([r[f"{t}_net_r"] for r in rows]),
                  "net_ci": boot(rows, f"{t}_net_r"), "base_net_r": base.matched(part, rows, f"{t}_net_r"),
                  "prem": _mean(prem), "prem_ci": boot(rows, f"{t}_prem"),
                  "prem_win": sum(p > 0 for p in prem) / len(prem) if prem else None,
                  "base_prem": base.matched(part, rows, f"{t}_prem")}
    for h in ("fwd15", "fwd30", "fwd60", "fwd_close"):
        vals = [r[h] for r in rows if r[h] is not None]
        out[h] = {"n": len(vals), "mean": _mean(vals), "pos": sum(v > 0 for v in vals) / len(vals) if vals else None,
                  "base": base.matched(part, [r for r in rows if r[h] is not None], h)}
    mfe, mae = sorted(r["mfe"] for r in rows), sorted(r["mae"] for r in rows)
    out["mfe_med"], out["mae_med"] = mfe[n // 2], mae[n // 2]
    return out


def verdict(dev: dict, hold: dict) -> str:
    """Pre-declared rule (report section 1.6), primary variant, T1 = 1.0 ATR."""
    if hold.get("n", 0) < MIN_HELD_OUT:
        return "too few signals"
    h, d = hold["t1"], dev.get("t1") or {}
    ok_hold = (h["ci"][0] > h["rw"] and h["hit"] > (h["base_hit"] or 0) and h["net_ci"] is not None
               and h["net_ci"][0] > 0 and h["net_r"] > (h["base_net_r"] or 0))
    ok_dev = bool(d) and d["hit"] > d["rw"] and d["net_r"] > 0
    return "has an edge on held-out data" if ok_hold and ok_dev else "no evidence of edge"


# ── report tables ───────────────────────────────────────────────────────────────────────────────────────────

def _p(v, d=1):
    return "-" if v is None else f"{100 * v:.{d}f} %"


def _f(v, d=3):
    return "-" if v is None else f"{v:+.{d}f}"


def _ci(ci, pct=False, d=0):
    if not ci:
        return "n/a"
    return f"{100 * ci[0]:.0f}-{100 * ci[1]:.0f}" if pct else f"{ci[0]:+.{d}f} to {ci[1]:+.{d}f}"


def md_outcomes(results: dict) -> str:
    lines = []
    for m in TARGETS_ATR:
        t = f"t{m:g}"
        lines += [f"\n#### Underlying, stop {STOP_ATR:g} ATR, T1 {m:g} ATR (exit by the session exit time)\n",
                  "| Variant | Part | n | Sessions | T1 before stop [95 %] | Random walk (timed) | Every-bar baseline "
                  "(slot-matched) | Stop first | Time exit | Gross R | Net R (futures cost) [session 95 %] | "
                  "Baseline net R |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, parts in results.items():
            for part in ("dev", "held-out"):
                s = parts[part]
                if not s.get("n"):
                    lines.append(f"| {name} | {part} | 0 | 0 | - | - | - | - | - | - | - | - |")
                    continue
                x = s[t]
                lines.append(f"| {name} | {part} | {s['n']} | {s['sessions']} | {_p(x['hit'])} [{_ci(x['ci'], True)}] | "
                             f"{_p(x['rw'])} | {_p(x['base_hit'])} | {_p(x['stop'])} | {_p(x['time'])} | "
                             f"{_f(x['gross_r'])} | {_f(x['net_r'])} [{_ci(x['net_ci'], d=3)}] | {_f(x['base_net_r'])} |")
    lines += ["\n#### Underlying forward moves (ATR15 units; baseline = every-bar mean at the same entry slots)\n",
              "| Variant | Part | +15 min mean (base) | +15 % up | +30 min mean (base) | +30 % up | +60 min mean (base) | "
              "+60 % up | Close mean (base) | Close % up | MFE median | MAE median |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, parts in results.items():
        for part in ("dev", "held-out"):
            s = parts[part]
            if not s.get("n"):
                continue
            cells = []
            for h in ("fwd15", "fwd30", "fwd60", "fwd_close"):
                cells += [f"{_f(s[h]['mean'])} ({_f(s[h]['base'])})", _p(s[h]["pos"], 0)]
            lines.append(f"| {name} | {part} | " + " | ".join(cells) + f" | {s['mfe_med']:.2f} | {s['mae_med']:.2f} |")
    lines += ["\n#### MODELLED ATM CE premium, net of costs (Rs per lot, current lot; exit at the underlying's exit)\n",
              "| Variant | Part | n | T1 1 ATR: net Rs/lot [session 95 %] | win % | baseline Rs/lot | "
              "T1 1.5 ATR: net Rs/lot [session 95 %] | win % | baseline Rs/lot |", "|---|---|---|---|---|---|---|---|---|"]
    for name, parts in results.items():
        for part in ("dev", "held-out"):
            s = parts[part]
            if not s.get("n"):
                continue
            a, b = s["t1"], s["t1.5"]
            lines.append(f"| {name} | {part} | {s['n']} | {_f(a['prem'], 0)} [{_ci(a['prem_ci'])}] | {_p(a['prem_win'], 0)} | "
                         f"{_f(a['base_prem'], 0)} | {_f(b['prem'], 0)} [{_ci(b['prem_ci'])}] | {_p(b['prem_win'], 0)} | "
                         f"{_f(b['base_prem'], 0)} |")
    return "\n".join(lines)


def md_context(rows: list[dict], hold: set[str], base: Baseline, title: str) -> str:
    dims = list(rows[0]["ctx"]) if rows else []
    lines = [f"\n#### Context: {title} (all sessions; T1 = 1 ATR; baseline = every-bar entries in the same bucket)\n"]
    for dim in dims:
        lines += [f"\n**{dim}**\n", "| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R "
                  "(bucket) | +60 min mean ATR | held-out n | held-out T1 |", "|---|---|---|---|---|---|---|---|---|"]
        groups: dict[str, list] = {}
        for r in rows:
            groups.setdefault(r["ctx"][dim], []).append(r)
        for b in sorted(groups):
            g = groups[b]
            h = [r for r in g if r["session"] in hold]
            bt, bn = base.mean("all", dim, b, "t1_hit"), base.mean("all", dim, b, "t1_net_r")
            lines.append(f"| {b} | {len(g)} | {_p(_mean([r['t1_hit'] for r in g]))} | {_p(bt)} | "
                         f"{_f(_mean([r['t1_net_r'] for r in g]))} | {_f(bn)} | {_f(_mean([r['fwd60'] for r in g]))} | "
                         f"{len(h)} | {_p(_mean([r['t1_hit'] for r in h])) if h else '-'} |")
    return "\n".join(lines)


# ── main ────────────────────────────────────────────────────────────────────────────────────────────────────

def run(out_json: Path | None, out_md: Path | None) -> dict:
    fr, mk, meta = load_all()
    sessions = sorted(fr.first5)
    dev, hold = split(sessions)
    part_of = lambda s: "held-out" if s in hold else "dev"
    # every-bar baseline (streamed)
    base = Baseline()
    for day in sessions:
        win = entry_window(day)
        for i in range(fr.first5[day], fr.last5[day] + 1):
            at = fr.b5[i].ts
            if win[0] <= at <= win[1] and at < win[2]:
                row = outcome_row(fr, mk, i, at, with_rw=False)
                if row:
                    base.add(part_of(row["session"]), row)
    results, all_rows = {}, {}
    cache_trig: dict = {}
    for name, spec in variant_names():
        if spec["cond"] == "C1":
            key = ("C1", spec["k"], spec["rel"])
            if key not in cache_trig:
                cache_trig[key] = [(fr.c15[s], e) for s, e in triggers_c1(fr, spec["k"], spec["rel"])]
        else:
            key = ("C2",) + spec["st"]
            if key not in cache_trig:
                cache_trig[key] = [(fr.c5[s], e) for s, e in triggers_c2(fr, *spec["st"])]
        trig = apply_frequency(fr, [(s, e) for s, e in cache_trig[key]], spec["freq"])
        rows = [r for r in (outcome_row(fr, mk, e, s) for s, e in trig) if r]
        all_rows[name] = rows
        results[name] = {p: summarise([r for r in rows if part_of(r["session"]) == p], base, p)
                         for p in ("dev", "held-out")}
    verdicts = {c: verdict(results[v]["dev"], results[v]["held-out"]) for c, v in PRIMARY.items()}
    other = {name: verdict(r["dev"], r["held-out"]) for name, r in results.items()}
    base_all = {p: {k: base.mean(p, "all", "all", k) for k in Baseline.KEYS} for p in ("dev", "held-out")}
    base_n = {p: (base.cells.get((p, "all", "all")) or {}).get("t1_hit", [0, 0])[1] for p in ("dev", "held-out")}
    payload = {"meta": meta, "split": {"dev": [min(dev), max(dev), len(dev)], "held_out": [min(hold), max(hold), len(hold)]},
               "baseline": base_all, "baseline_n": base_n, "results": results, "verdicts": verdicts,
               "verdicts_all_variants": other}
    if out_json:
        out_json.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8", newline="\n")
    if out_md:
        md = [md_outcomes(results)]
        for c, v in PRIMARY.items():
            md.append(md_context(all_rows[v], hold, base, f"{v} (primary {c})"))
        out_md.write_text("\n".join(md) + "\n", encoding="utf-8", newline="\n")
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("split")
    r = sub.add_parser("run")
    r.add_argument("--json", type=Path)
    r.add_argument("--md", type=Path)
    args = ap.parse_args()
    if args.cmd == "split":
        from replay_lab.backtest import data_root, load_config
        from replay_lab.backtest.data import Cache
        config = load_config()
        by, dropped = filter_sessions(Cache(Path(data_root(config)), config).bars("5minute", SYMBOL))
        dev, hold = split(sorted(by))
        print(json.dumps({"sessions": len(by), "first": min(by).isoformat(), "last": max(by).isoformat(),
                          "dev": [min(dev), max(dev), len(dev)], "held_out": [min(hold), max(hold), len(hold)],
                          "dropped": dropped, "rules": {k: str(v) for k, v in rules().items()}}, indent=1))
        return
    p = run(args.json, args.md)
    print(json.dumps({"verdicts": p["verdicts"], "split": p["split"], "meta": {k: v for k, v in p["meta"].items()
                                                                               if k != "dropped"}}, indent=1))


if __name__ == "__main__":
    main()
