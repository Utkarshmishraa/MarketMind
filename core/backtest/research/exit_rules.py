"""T-4333 exit study (owner 21 Nov 2026: "we cannot hold a trade to the end of the day just because we bought; we must read the market while in
the trade ... if entries show no edge the exit rules are where simulations should help"): the exit rules, as one pure engine. RESEARCH /
SIMULATED only: nothing here exits a live position, raises an alert, sizes or places an order.

ENTRIES ARE FROZEN. A ``Trade`` is one stored entry (the same signal list, the same fill) with the path that follows it: the traded
instrument's bars (``po / ph / pl / pc``: an option's modelled premium, or a futures-like price) in LONG convention (a short underlying
trade is mirrored by the caller), and the underlying's bars ``xo / xh / xl / xc / xv`` in the same direction-adjusted convention (up =
the trade's side wins), with a warm-up of earlier bars before the session so no indicator starts cold. Only the EXIT varies.

Timing (no look-ahead): a resting stop or target fills inside a bar (the stop first when a bar touches both; a bar that opens through the
stop fills at its open: the house rule); a rule that reads the market (an indicator, a candle, a structure break) decides at the CLOSE
of bar j and exits at the OPEN of bar j + 1 of the traded instrument; the last bar of the session exits at its close (flat by the end of
the session, as the families' own plan). Every rule keeps the entry's own 1 R premium stop unless it names another.

The rule families (``GRID``; each variant is one counted trial, pre-registered in studies/t4333_exit_study_preregistration.json):
  plan        the stored plan (its stop and target 1, held to the plan exit): the baseline every variant is compared with
  hold        the 1 R stop only, held to the end of the session (no target)
  fixed       stop x target in R of the entry's premium risk
  atr_trail   a chandelier trail on the underlying: k x ATR(14) below the best price since entry (a close through it)
  swing       a close beyond the lowest low (highest high for a short) of the last N bars: a structure break on the trade's own bars
  swing15     a completed 15-minute bar closing beyond the previous 15-minute bar's extreme: a structure break one frame up
  ema         a close back through EMA(n) of the underlying after being on the right side
  supertrend  the Supertrend (period, multiplier) of the underlying flips against the trade
  vwap        a close back through the session VWAP
  adverse_run k consecutive closes against the trade
  entry_bar   a close beyond the entry candle's far extreme
  vol_spike   a candle against the trade with a true range of at least 2 ATR
  time        N bars after entry
  no_progress the instrument has not reached +x R by bar N (x = 0: not above the entry): the theta-aware read for a bought option
  giveback    after a peak of at least +0.5 R, exit when X % of the peak gain is given back
  partial     half out at +1 R (the rest's stop to the entry), the rest on a trail or an EMA exit
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import numpy as np

LABEL = "RESEARCH · SIMULATED · NOT CERTIFIED"
ATR_PERIOD = 14
BASE = {"kind": "plan"}


@dataclass
class Trade:
    """One frozen entry and its path (see the module note). Arrays share one index: warm-up bars, then the session; ``s0`` is the session's
    first index, ``i0`` the fill bar, the last index the session's last bar."""
    session: str
    side: str
    lot: int
    entry: float
    stop: float
    t1: float | None
    entry_at: datetime
    ts: list
    po: np.ndarray
    ph: np.ndarray
    pl: np.ndarray
    pc: np.ndarray
    xo: np.ndarray
    xh: np.ndarray
    xl: np.ndarray
    xc: np.ndarray
    xv: np.ndarray
    s0: int
    i0: int
    stored_net_r: float | None = None
    meta: dict = field(default_factory=dict)
    _ind: dict = field(default_factory=dict, repr=False)

    @property
    def r0(self) -> float:
        return self.entry - self.stop

    @property
    def n(self) -> int:
        return len(self.pc)


# ── causal indicators of the direction-adjusted underlying (cached per trade) ───────────────────────────────────────

def ema_of(x: np.ndarray, n: int) -> np.ndarray:
    out = np.empty(len(x))
    a = 2.0 / (n + 1)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = out[i - 1] + a * (x[i] - out[i - 1])
    return out


def true_range(h: np.ndarray, l: np.ndarray, c: np.ndarray) -> np.ndarray:
    pc = np.concatenate([[c[0]], c[:-1]])
    return np.maximum.reduce([h - l, np.abs(h - pc), np.abs(l - pc)])


def atr_of(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = ATR_PERIOD) -> np.ndarray:
    """Wilder's ATR seeded with the first true range (the warm-up bars before the session make the seed irrelevant by the entry)."""
    tr = true_range(h, l, c)
    out = np.empty(len(tr))
    out[0] = tr[0]
    for i in range(1, len(tr)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def supertrend_dir(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int, mult: float) -> np.ndarray:
    """+1 / -1 direction of the Supertrend (final-band form), causal."""
    atr = atr_of(h, l, c, period)
    hl2 = (h + l) / 2.0
    ub, lb = hl2 + mult * atr, hl2 - mult * atr
    fub, flb = ub.copy(), lb.copy()
    d = np.ones(len(c))
    for i in range(1, len(c)):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or c[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or c[i - 1] < flb[i - 1]) else flb[i - 1]
        if d[i - 1] == -1 and c[i] > fub[i]:
            d[i] = 1
        elif d[i - 1] == 1 and c[i] < flb[i]:
            d[i] = -1
        else:
            d[i] = d[i - 1]
    return d


def _ind(t: Trade, key: tuple, make: Callable[[], np.ndarray]) -> np.ndarray:
    if key not in t._ind:
        t._ind[key] = make()
    return t._ind[key]


def vwap_of(t: Trade) -> np.ndarray:
    """Session VWAP of the direction-adjusted underlying from the session's first bar (volume weighted typical price); the warm-up bars
    carry the first session value so the array is aligned."""
    def make() -> np.ndarray:
        tp = (t.xh + t.xl + t.xc) / 3.0
        out = np.full(len(tp), np.nan)
        num = den = 0.0
        for i in range(t.s0, len(tp)):
            v = max(float(t.xv[i]), 1.0)
            num, den = num + tp[i] * v, den + v
            out[i] = num / den
        out[: t.s0] = out[t.s0]
        return out
    return _ind(t, ("vwap",), make)


# ── the one walk ────────────────────────────────────────────────────────────────────────────────────────────────────

Leg = tuple[float, float, int, str]   # (weight, exit price, exit index, reason)


def simulate(t: Trade, stop: float, target: float | None, signal: Callable[[int], bool] | None = None, *, start: int | None = None) -> tuple[float, int, str]:
    """One leg from bar ``start`` (the fill bar): (price, index, STOP | TARGET | RULE | SESSION). Resting orders first (the stop wins a bar
    that touches both); then the close-of-bar signal, exited at the next bar's open."""
    n = t.n
    for j in range(t.i0 if start is None else start, n):
        if t.pl[j] <= stop:
            return min(stop, float(t.po[j])), j, "STOP"
        if target is not None and t.ph[j] >= target:
            return target, j, "TARGET"
        if signal is not None and signal(j):
            return (float(t.po[j + 1]), j + 1, "RULE") if j + 1 < n else (float(t.pc[j]), j, "SESSION")
    return float(t.pc[n - 1]), n - 1, "SESSION"


# ── signals: each returns a closure over the trade evaluating the CLOSE of bar j (called in increasing j) ──────────

def _sig_atr_trail(t: Trade, k: float, start: int) -> Callable[[int], bool]:
    atr = _ind(t, ("atr",), lambda: atr_of(t.xh, t.xl, t.xc))
    best = [-math.inf]

    def sig(j: int) -> bool:
        best[0] = max(best[0], float(t.xh[j]))
        return j >= start and t.xc[j] < best[0] - k * atr[j]
    return sig


def _sig_swing(t: Trade, n_bars: int) -> Callable[[int], bool]:
    def sig(j: int) -> bool:
        return j > t.i0 and j - n_bars >= 0 and t.xc[j] < float(t.xl[j - n_bars:j].min())
    return sig


def _frame15(t: Trade) -> dict:
    """Completed 15-minute bars of the session from the 5-minute bars (three per bar from the session open): {index of the last 5-minute
    bar of each: (low, close)}."""
    def make() -> dict:
        out = {}
        for end in range(t.s0 + 2, t.n, 3):
            out[end] = (float(t.xl[end - 2:end + 1].min()), float(t.xc[end]))
        return out
    return _ind(t, ("f15",), make)


def _sig_swing15(t: Trade) -> Callable[[int], bool]:
    f = _frame15(t)

    def sig(j: int) -> bool:
        if j not in f or j - 3 not in f or j <= t.i0:
            return False
        return f[j][1] < f[j - 3][0]
    return sig


def _sig_ema(t: Trade, n: int, start: int | None = None) -> Callable[[int], bool]:
    e = _ind(t, ("ema", n), lambda: ema_of(t.xc, n))

    def sig(j: int) -> bool:
        return j > (t.i0 if start is None else start) and t.xc[j - 1] >= e[j - 1] and t.xc[j] < e[j]
    return sig


def _sig_supertrend(t: Trade, period: int, mult: float) -> Callable[[int], bool]:
    d = _ind(t, ("st", period, mult), lambda: supertrend_dir(t.xh, t.xl, t.xc, period, mult))

    def sig(j: int) -> bool:
        return j > t.i0 and d[j - 1] == 1 and d[j] == -1
    return sig


def _sig_vwap(t: Trade) -> Callable[[int], bool]:
    v = vwap_of(t)

    def sig(j: int) -> bool:
        return j > t.i0 and t.xc[j - 1] >= v[j - 1] and t.xc[j] < v[j]
    return sig


def _sig_adverse_run(t: Trade, k: int) -> Callable[[int], bool]:
    def sig(j: int) -> bool:
        return j >= t.i0 + k - 1 and j >= k and all(t.xc[j - i] < t.xc[j - i - 1] for i in range(k))
    return sig


def _sig_entry_bar(t: Trade) -> Callable[[int], bool]:
    def sig(j: int) -> bool:
        return j > t.i0 and t.xc[j] < t.xl[t.i0]
    return sig


def _sig_vol_spike(t: Trade) -> Callable[[int], bool]:
    atr = _ind(t, ("atr",), lambda: atr_of(t.xh, t.xl, t.xc))
    tr = _ind(t, ("tr",), lambda: true_range(t.xh, t.xl, t.xc))

    def sig(j: int) -> bool:
        return j > t.i0 and t.xc[j] < t.xo[j] and tr[j] >= 2.0 * atr[j - 1]
    return sig


def _sig_time(t: Trade, bars: int) -> Callable[[int], bool]:
    return lambda j: j - t.i0 + 1 >= bars


def _sig_no_progress(t: Trade, bars: int, level_r: float) -> Callable[[int], bool]:
    need = t.entry + level_r * t.r0

    def sig(j: int) -> bool:
        return j - t.i0 + 1 == bars and float(t.ph[t.i0:j + 1].max()) < need
    return sig


def _sig_giveback(t: Trade, pct: float, act_r: float = 0.5) -> Callable[[int], bool]:
    peak = [t.entry]

    def sig(j: int) -> bool:
        peak[0] = max(peak[0], float(t.ph[j]))
        gain = peak[0] - t.entry
        return gain >= act_r * t.r0 and float(t.pc[j]) <= t.entry + (1.0 - pct) * gain
    return sig


def rule_name(rule: dict) -> str:
    return rule["kind"] + (":" + ",".join(f"{k}={v}" for k, v in rule.items() if k != "kind") if len(rule) > 1 else "")


def _grid() -> list[dict]:
    g: list[dict] = [BASE, {"kind": "hold"}]
    g += [{"kind": "fixed", "stop_r": s, "target_r": tg} for s in (0.5, 1.0, 1.5) for tg in (1.0, 2.0, 3.0)]
    g += [{"kind": "atr_trail", "k": k} for k in (1.0, 1.5, 2.0, 3.0)]
    g += [{"kind": "swing", "bars": b} for b in (2, 3, 5)]
    g += [{"kind": "swing15"}]
    g += [{"kind": "ema", "n": 9}, {"kind": "ema", "n": 20}]   # the two EMA lengths of the repo's own EMA 9 / 20 setups, written out
    g += [{"kind": "supertrend", "period": p, "mult": 3.0} for p in (10, 7)]
    g += [{"kind": "vwap"}, {"kind": "entry_bar"}, {"kind": "vol_spike"}]
    g += [{"kind": "adverse_run", "k": k} for k in (2, 3)]
    g += [{"kind": "time", "bars": b} for b in (6, 12, 24)]
    g += [{"kind": "no_progress", "bars": b, "level_r": x} for b in (6, 12) for x in (0.0, 0.5)]
    g += [{"kind": "giveback", "pct": p} for p in (0.3, 0.5, 0.7)]
    g += [{"kind": "partial", "rest": "atr_trail"}, {"kind": "partial", "rest": "ema9"}]
    return g


GRID = _grid()
NAMES = [rule_name(r) for r in GRID]


def walk(t: Trade, rule: dict) -> list[Leg] | None:
    """The legs of ``rule`` on ``t`` (None when the rule cannot run on it: too few bars)."""
    kind, e, r0 = rule["kind"], t.entry, t.r0
    if not r0 > 0 or t.i0 >= t.n:
        return None
    stop = e - r0
    if kind == "plan":
        px, j, why = simulate(t, t.stop, t.t1)
        return [(1.0, px, j, why)]
    if kind == "hold":
        px, j, why = simulate(t, stop, None)
    elif kind == "fixed":
        px, j, why = simulate(t, e - rule["stop_r"] * r0, e + rule["target_r"] * r0)
    else:
        sig = {"atr_trail": lambda: _sig_atr_trail(t, rule.get("k", 2.0), t.i0 + 1), "swing": lambda: _sig_swing(t, rule.get("bars", 3)),
               "swing15": lambda: _sig_swing15(t), "ema": lambda: _sig_ema(t, rule.get("n", 9)),
               "supertrend": lambda: _sig_supertrend(t, rule.get("period", 10), rule.get("mult", 3.0)), "vwap": lambda: _sig_vwap(t),
               "adverse_run": lambda: _sig_adverse_run(t, rule.get("k", 2)), "entry_bar": lambda: _sig_entry_bar(t),
               "vol_spike": lambda: _sig_vol_spike(t), "time": lambda: _sig_time(t, rule.get("bars", 12)),
               "no_progress": lambda: _sig_no_progress(t, rule.get("bars", 12), rule.get("level_r", 0.0)),
               "giveback": lambda: _sig_giveback(t, rule.get("pct", 0.5))}.get(kind)
        if kind == "partial":
            return _partial(t, rule, stop)
        if sig is None:
            raise ValueError(f"unknown exit rule {kind!r}")
        px, j, why = simulate(t, stop, None, sig())
    return [(1.0, px, j, why)]


def _partial(t: Trade, rule: dict, stop: float) -> list[Leg]:
    """Half out at +1 R (a resting limit); the rest's stop moves to the entry and it exits on the named rule from the next bar."""
    e, r0 = t.entry, t.r0
    px, j, why = simulate(t, stop, e + r0)
    if why != "TARGET":
        return [(0.5, px, j, why), (0.5, px, j, why)]   # stopped or flat before +1 R: both halves leave together
    if j + 1 >= t.n:
        return [(0.5, px, j, why), (0.5, float(t.pc[j]), j, "SESSION")]
    sig = _sig_atr_trail(t, 2.0, j + 1) if rule.get("rest") == "atr_trail" else _sig_ema(t, 9, start=j)
    px2, j2, why2 = simulate(t, e, None, sig, start=j + 1)
    return [(0.5, px, j, "TARGET"), (0.5, px2, j2, why2)]


CostFn = Callable[[Trade, float, int, str], float]


def net_r(t: Trade, rule: dict, cost: CostFn) -> float | None:
    """Net R of ``rule`` on ``t``: the legs' (gross - cost) over the plan's risk (r0 x lot), weights summing to 1 (two legs pay two round trips)."""
    legs = walk(t, rule)
    if legs is None:
        return None
    risk = t.r0 * t.lot
    total = 0.0
    for w, price, j, why in legs:
        c = cost(t, price, j, why)
        if c is None or (isinstance(c, float) and math.isnan(c)):
            return None
        total += w * ((price - t.entry) * t.lot - c) / risk
    return total
