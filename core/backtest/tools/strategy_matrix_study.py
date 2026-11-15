"""T-2642 strategy matrix: one pre-registered study of many rule families on NIFTY 50 and NIFTY BANK at 5m, 15m, 30m,
60m and daily bars (quant research 4-5 Nov 2026). RESEARCH ONLY: nothing here changes a live rule, card or setting; no
Kite call; reads the backtest cache read-only.

Every rule value (grid, stops, clip, owner times) comes from the pre-registration file
``backtest/studies/t2642_strategy_matrix_preregistration.json``, written before the first run. One walk for every
variant: signals on COMPLETED bars of the variant's timeframe, entry at the next 5-minute bar's open, the stop and
target checked on every 5-minute bar after entry (stop first; an open beyond the stop fills at the open), flat at the
plan exit (shared.session, as the EMA study) intraday or after ``swing_sessions`` sessions on the daily timeframe.
The option leg is the backtest's MODELLED premium and costs (``ema_cross_study.OptionLeg`` inputs: VIX_PATH IV,
dated lot, 0.9 % slippage per side + dated charges), 1 lot; the underlying's gross R is reported alongside.

The S2 holdout and its embargo are dropped before any bar is grouped (``index_study_common.development_windows``).

    python -m backtest.tools.strategy_matrix_study --out <dir>     (MIA_BACKTEST_DATA_DIR = the backtest data root)
"""
from __future__ import annotations

import argparse
import json
import math
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from shared.contracts import indicators as ind
from shared.contracts.engine_bars import bucket_open

PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2642_strategy_matrix_preregistration.json"
LABEL = "RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · index only · development sessions only · UNPROVEN"
STEP = timedelta(minutes=5)


def load_prereg(path: Path = PREREG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def hm(text: str) -> time:
    hh, mm = text.split(":")
    return time(int(hh), int(mm))


# ── variants ──────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Variant:
    family: str                 # signal family key (SIGNALS)
    tf: str                     # 5m 15m 30m 60m D (the signal timeframe)
    arg: tuple = ()             # family arguments
    filters: tuple = ()         # entry filters (FILTERS)
    vehicle: str = "ATM"        # ATM ITM05 OTM05 FLOOR
    min_hold: bool = False      # R2
    cut1330: bool = False       # R4
    add: bool = False           # R5
    hold: int | None = None     # daily timeframe: sessions held at most (None = prereg swing_sessions)

    def name(self, instrument: str) -> str:
        bits = [instrument, self.family + ("" if not self.arg else "(" + ",".join(map(str, self.arg)) + ")"), self.tf]
        bits += list(self.filters)
        if self.vehicle != "ATM":
            bits.append(self.vehicle)
        bits += [b for b, on in (("MINHOLD60", self.min_hold), ("CUT1330", self.cut1330), ("ADD", self.add)) if on]
        if self.hold is not None:
            bits.append(f"HOLD{self.hold}")
        return "|".join(bits)


def grid() -> list[Variant]:
    """The pre-registered grid (prereg 'families'); order matters only for the first (the reference)."""
    v = [Variant("ORB", "15m", (15,))]
    v += [Variant("ORB", tf, (w,)) for w in (30, 15) for tf in ("5m", "15m", "30m") if (w, tf) != (15, "15m")]
    v += [Variant("ORB", tf, (60,)) for tf in ("15m", "30m", "60m")]
    v += [Variant("ORB", tf, (w,), (f,)) for (w, tf) in ((15, "15m"), (30, "30m")) for f in ("WIDTH", "TREND")]
    v += [Variant("PDH", tf) for tf in ("5m", "15m", "30m", "60m", "D")]
    v += [Variant("PDH", tf, (), ("TREND",)) for tf in ("30m", "D")]
    v += [Variant("RETEST", tf) for tf in ("5m", "15m")]
    v += [Variant("DONCHIAN", tf) for tf in ("15m", "30m", "60m", "D")]
    v += [Variant("FAILED", tf) for tf in ("5m", "15m")]
    v += [Variant(f, tf) for f in ("GAP_FADE", "GAP_GO") for tf in ("15m", "30m")]
    v += [Variant("SHOCK", tf) for tf in ("5m", "15m")]
    v += [Variant("RSI2", tf) for tf in ("15m", "30m", "60m", "D")]
    v += [Variant("BBREV", tf) for tf in ("15m", "30m")]
    v += [Variant("ORB", "15m", (15,), ("NR7",)), Variant("PDH", "30m", (), ("NR7",))]
    v += [Variant("SQUEEZE", tf) for tf in ("15m", "30m")]
    v += [Variant("ORB", "30m", (30,), (f,)) for f in ("ATR_HI", "ATR_LO", "VIX_HI", "VIX_LO", "VIX_MID")]
    v += [Variant("ST", tf, (7, m)) for m in (4, 5) for tf in ("5m", "15m", "30m", "60m", "D")]
    v += [Variant("ST", "5m", (7, 4), ("HTF15",)), Variant("ST", "15m", (7, 4), ("HTF60",)),
          Variant("ST", "30m", (7, 4), ("HTF60",)), Variant("ST", "15m", (7, 4), ("TREND",)),
          Variant("ST", "30m", (7, 4), ("TREND",)), Variant("ST", "30m", (7, 4), ("ER",))]
    v += [Variant("ADXPB", tf) for tf in ("15m", "30m", "60m")]
    for base in (Variant("ORB", "15m", (15,)), Variant("PDH", "30m"), Variant("ST", "30m", (7, 4))):
        v += [Variant(base.family, base.tf, base.arg, min_hold=True),
              Variant(base.family, base.tf, base.arg, vehicle="ITM05"),
              Variant(base.family, base.tf, base.arg, vehicle="OTM05"),
              Variant(base.family, base.tf, base.arg, cut1330=True),
              Variant(base.family, base.tf, base.arg, add=True),
              Variant(base.family, base.tf, base.arg, vehicle="ITM05", min_hold=True, cut1330=True)]
    # owner addition (4 Nov, before the full run): more daily / 60m and higher-timeframe filters on 15m/30m entries
    v += [Variant(f, "D", a, hold=h) for f, a in (("PDH", ()), ("ST", (7, 4))) for h in (1, 3)]
    v += [Variant("PDH", "D", (), ("NR7",)), Variant("PDH", "D", vehicle="ITM05"), Variant("PDH", "D", add=True),
          Variant("ST", "D", (7, 4), ("TREND",)), Variant("ADXPB", "D"), Variant("SQUEEZE", "D"),
          Variant("ST", "D", (7, 4), vehicle="ITM05")]
    v += [Variant("PDH", "60m", (), ("TREND",)), Variant("PDH", "60m", vehicle="ITM05"),
          Variant("PDH", "60m", min_hold=True), Variant("ST", "60m", (7, 4), ("TREND",)),
          Variant("ST", "60m", (7, 4), vehicle="ITM05")]
    v += [Variant("ORB", "30m", (30,), ("HTF60",)), Variant("PDH", "30m", (), ("HTF60",)),
          Variant("PDH", "15m", (), ("HTF60",)), Variant("ORB", "15m", (15,), ("HTF60",)),
          Variant("ST", "15m", (7, 4), ("HTF60", "TREND")), Variant("ST", "30m", (7, 4), ("HTF60", "TREND"))]
    v += [Variant("CARRY", "5m", (side,), (), "FLOOR") for side in ("CE", "PE")]
    v += [Variant("CARRY_ANY", "5m", (side,), (), "FLOOR") for side in ("CE", "PE")]
    v += [Variant("CARRY", "5m", (side,), (), "ITM05") for side in ("CE", "PE")]
    return v


INSTRUMENT_NAMES = ("NIFTY 50", "NIFTY BANK")
VARIANTS = [g.name(i) for i in INSTRUMENT_NAMES for g in grid()]


# ── data ──────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Series:
    """Bars of one timeframe: o h l c, the 5-minute index of the bar's last bar (``end``), its session index."""
    o: list
    h: list
    l: list
    c: list
    end: list
    sess: list
    cache: dict = field(default_factory=dict)


@dataclass
class Data:
    """One instrument's development 5-minute bars (flat arrays) plus per-session daily context."""
    ts: list            # 5m bar open datetimes
    o: list
    h: list
    l: list
    c: list
    sess: list          # session index of every 5m bar
    days: list          # session dates
    first: list         # first 5m index of each session
    last: list          # last 5m index of each session
    daily: list = field(default_factory=list)    # per-session context dicts (prior information only)
    tfs: dict = field(default_factory=dict)

    def close_time(self, i: int) -> time:
        return (self.ts[i] + STEP).time()


def build_data(bars5: list, keep: set[str], min_bars: int) -> Data:
    """Flat arrays of the kept sessions' 5-minute bars (sessions with fewer than ``min_bars`` bars skipped)."""
    groups: dict = defaultdict(list)
    for b in bars5:
        s = b.ts.date().isoformat()
        if s in keep:
            groups[s].append(b)
    d = Data([], [], [], [], [], [], [], [], [])
    for s in sorted(groups):
        rows = sorted(groups[s], key=lambda b: b.ts)
        if len(rows) < min_bars:
            continue
        k = len(d.days)
        d.days.append(date.fromisoformat(s))
        d.first.append(len(d.ts))
        for b in rows:
            d.ts.append(b.ts)
            d.o.append(b.open)
            d.h.append(b.high)
            d.l.append(b.low)
            d.c.append(b.close)
            d.sess.append(k)
        d.last.append(len(d.ts) - 1)
    return d


def series(d: Data, tf: str) -> Series:
    """Complete bars of ``tf`` counted from each session's first 5-minute bar; 'D' = one bar per session."""
    if tf in d.tfs:
        return d.tfs[tf]
    out = Series([], [], [], [], [], [])
    if tf == "D":
        for k, (a, z) in enumerate(zip(d.first, d.last)):
            out.o.append(d.o[a]); out.h.append(max(d.h[a:z + 1])); out.l.append(min(d.l[a:z + 1]))
            out.c.append(d.c[z]); out.end.append(z); out.sess.append(k)
    else:
        n = int(tf[:-1]) // 5
        for k, (a, z) in enumerate(zip(d.first, d.last)):
            t0 = d.ts[a]
            buckets: dict = defaultdict(list)
            for i in range(a, z + 1):
                buckets[bucket_open(d.ts[i], 5 * n, t0)].append(i)   # T-2988: the one grid, from the first bar
            for key in sorted(buckets):
                idx = buckets[key]
                if len(idx) != n or idx != list(range(idx[0], idx[0] + n)):
                    continue                       # incomplete bucket: never a bar
                out.o.append(d.o[idx[0]]); out.h.append(max(d.h[i] for i in idx)); out.l.append(min(d.l[i] for i in idx))
                out.c.append(d.c[idx[-1]]); out.end.append(idx[-1]); out.sess.append(k)
    d.tfs[tf] = out
    return out


def last_done(d: Data, s: Series) -> list:
    """For every 5-minute index, the index of the last bar of ``s`` completed at or before it (-1 before the first)."""
    if "last_done" in s.cache:
        return s.cache["last_done"]
    out, j = [], -1
    for i in range(len(d.ts)):
        while j + 1 < len(s.end) and s.end[j + 1] <= i:
            j += 1
        out.append(j)
    s.cache["last_done"] = out
    return out


def percentile_rank(history: list, value: float) -> float | None:
    if len(history) < 20 or value is None:
        return None
    return 100.0 * sum(1 for x in history if x <= value) / len(history)


def daily_context(d: Data, p: dict, vix: list | None = None, regime=None) -> None:
    """Per-session facts known at the session's open (previous sessions only)."""
    D = series(d, "D")
    tr = ind.true_range(D.h, D.l, D.c)
    atr = ind.atr(D.h, D.l, D.c, p["atr_len"])
    look = p["pct_lookback_sessions"]
    vix_days = [b.session for b in vix] if vix else []
    d.daily = []
    for k in range(len(d.days)):
        if k == 0:
            d.daily.append(None)
            continue
        j = k - 1
        prior_c = D.c[:k]
        sma = sum(prior_c[-p["trend_sma_sessions"]:]) / p["trend_sma_sessions"] if k >= p["trend_sma_sessions"] else None
        mom = (D.c[j] / D.c[j - p["tsmom_sessions"]] - 1) if j - p["tsmom_sessions"] >= 0 else None
        ranges = [D.h[x] - D.l[x] for x in range(max(0, k - 7), k)]
        a = atr[j]
        apct = percentile_rank([x for x in atr[max(0, k - look):k] if x is not None], a)
        vpct = None
        if vix:
            pos = bisect_left(vix_days, d.days[k])
            closes = [b.close for b in vix[max(0, pos - look):pos]]
            vpct = percentile_rank(closes, closes[-1]) if closes else None
        d.daily.append({"pdh": D.h[j], "pdl": D.l[j], "pdc": D.c[j], "atr": a, "atr_pct": apct, "vix_pct": vpct,
                        "trend": (1 if D.c[j] > sma else -1) if sma else 0, "tsmom": mom,
                        "nr7": len(ranges) == 7 and ranges[-1] == min(ranges), "tr": tr[j],
                        "regime": regime(d.days[k]) if regime else None})


# ── signals ───────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Signal:
    i: int              # 5m index of the signal bar's last 5-minute bar (its close is the decision)
    side: int           # +1 CE / long, -1 PE / short
    stop: float         # structural stop (clipped by the walk)
    target: bool = True
    exit_key: str | None = None   # family exit signal (exit_sets)


def _ind(s: Series, key: str, fn):
    if key not in s.cache:
        s.cache[key] = fn()
    return s.cache[key]


def atr_of(s: Series, p):
    return _ind(s, "atr", lambda: ind.atr(s.h, s.l, s.c, p["atr_len"]))


def sig_orb(d: Data, s: Series, p: dict, w: int) -> list[Signal]:
    out, n5 = [], w // 5
    for k, a in enumerate(d.first):
        if a + n5 > d.last[k]:
            continue
        hi, lo = max(d.h[a:a + n5]), min(d.l[a:a + n5])
        done = a + n5 - 1
        for m in _bars_of_session(s, k):
            e = s.end[m]
            if e <= done:
                continue
            if s.c[m] > hi:
                out.append(Signal(e, 1, lo)); break
            if s.c[m] < lo:
                out.append(Signal(e, -1, hi)); break
    return out


def _bars_of_session(s: Series, k: int) -> range:
    idx = s.cache.get("by_session")
    if idx is None:
        idx = {}
        for m, x in enumerate(s.sess):
            a, _ = idx.get(x, (m, m))
            idx[x] = (a, m)
        s.cache["by_session"] = idx
    a, z = idx.get(k, (0, -1))
    return range(a, z + 1)


def sig_pdh(d: Data, s: Series, p: dict) -> list[Signal]:
    out = []
    if s is d.tfs.get("D"):
        for m in range(1, len(s.c)):
            ctx = d.daily[m]
            if ctx is None:
                continue
            if s.c[m] > ctx["pdh"]:
                out.append(Signal(s.end[m], 1, s.l[m]))
            elif s.c[m] < ctx["pdl"]:
                out.append(Signal(s.end[m], -1, s.h[m]))
        return out
    for k in range(1, len(d.days)):
        ctx = d.daily[k]
        if ctx is None:
            continue
        for m in _bars_of_session(s, k):
            if s.c[m] > ctx["pdh"]:
                out.append(Signal(s.end[m], 1, s.l[m])); break
            if s.c[m] < ctx["pdl"]:
                out.append(Signal(s.end[m], -1, s.h[m])); break
    return out


def sig_retest(d: Data, s: Series, p: dict) -> list[Signal]:
    out, tol = [], p["retest_tolerance_pct"] / 100
    for k in range(1, len(d.days)):
        ctx = d.daily[k]
        if ctx is None:
            continue
        broke = 0
        for m in _bars_of_session(s, k):
            if not broke:
                broke = 1 if s.c[m] > ctx["pdh"] else -1 if s.c[m] < ctx["pdl"] else 0
                continue
            lvl = ctx["pdh"] if broke == 1 else ctx["pdl"]
            if broke == 1 and s.l[m] <= lvl * (1 + tol) and s.c[m] > lvl:
                out.append(Signal(s.end[m], 1, s.l[m])); break
            if broke == -1 and s.h[m] >= lvl * (1 - tol) and s.c[m] < lvl:
                out.append(Signal(s.end[m], -1, s.h[m])); break
    return out


def sig_donchian(d: Data, s: Series, p: dict) -> list[Signal]:
    out, n, atr = [], p["donchian_len"], atr_of(s, p)
    for m in range(n, len(s.c)):
        if atr[m] is None:
            continue
        hi, lo = max(s.h[m - n:m]), min(s.l[m - n:m])
        if s.c[m] > hi and s.c[m - 1] <= hi:
            out.append(Signal(s.end[m], 1, s.c[m] - p["atr_stop_mult"] * atr[m]))
        elif s.c[m] < lo and s.c[m - 1] >= lo:
            out.append(Signal(s.end[m], -1, s.c[m] + p["atr_stop_mult"] * atr[m]))
    return out


def sig_failed(d: Data, s: Series, p: dict) -> list[Signal]:
    out = []
    for k in range(1, len(d.days)):
        ctx = d.daily[k]
        if ctx is None:
            continue
        bars = list(_bars_of_session(s, k))
        for x, m in enumerate(bars):
            up, dn = s.c[m] > ctx["pdh"], s.c[m] < ctx["pdl"]
            if not (up or dn):
                continue
            found = None
            for y in bars[x + 1:x + 1 + p["failed_break_bars"]]:
                if up and s.c[y] < ctx["pdh"]:
                    found = Signal(s.end[y], -1, max(s.h[z] for z in bars[x:bars.index(y) + 1])); break
                if dn and s.c[y] > ctx["pdl"]:
                    found = Signal(s.end[y], 1, min(s.l[z] for z in bars[x:bars.index(y) + 1])); break
            if found:
                out.append(found)
            break                                   # only the session's first break is judged
    return out


def sig_gap(d: Data, s: Series, p: dict, fade: bool) -> list[Signal]:
    out = []
    for k in range(1, len(d.days)):
        ctx = d.daily[k]
        bars = list(_bars_of_session(s, k))
        if ctx is None or not bars:
            continue
        gap = d.o[d.first[k]] / ctx["pdc"] - 1
        if abs(gap) < p["gap_min_pct"] / 100:
            continue
        m = bars[0]
        if s.end[m] != d.first[k] + (int(s_tf(s)) // 5) - 1:
            continue
        g = 1 if gap > 0 else -1
        candle = 1 if s.c[m] > s.o[m] else -1 if s.c[m] < s.o[m] else 0
        if candle == 0:
            continue
        if fade and candle == -g:
            out.append(Signal(s.end[m], -g, s.h[m] if g == 1 else s.l[m]))
        elif not fade and candle == g:
            out.append(Signal(s.end[m], g, s.l[m] if g == 1 else s.h[m]))
    return out


def s_tf(s: Series) -> int:
    return s.cache.get("minutes", 5)


def sig_shock(d: Data, s: Series, p: dict) -> list[Signal]:
    out, until = [], hm(p["shock_until"])
    for k in range(1, len(d.days)):
        ctx = d.daily[k]
        if ctx is None or not ctx["atr"]:
            continue
        a = d.first[k]
        hi, lo, op = max(d.h[a:a + 3]), min(d.l[a:a + 3]), d.o[a]
        move = d.c[a + 2] - op
        if abs(move) < p["shock_min_atr"] * ctx["atr"]:
            continue
        mid = (hi + lo) / 2
        for m in _bars_of_session(s, k):
            e = s.end[m]
            if e <= a + 2:
                continue
            if d.close_time(e) > until:
                break
            if move > 0 and s.c[m] < mid:
                out.append(Signal(e, -1, hi)); break
            if move < 0 and s.c[m] > mid:
                out.append(Signal(e, 1, lo)); break
    return out


def sig_rsi2(d: Data, s: Series, p: dict) -> list[Signal]:
    daily = s is d.tfs.get("D")
    rsi = _ind(s, "rsi2", lambda: ind.rsi(s.c, p["rsi_len"]))
    trend = _ind(s, "rsi_trend", lambda: ind.sma(s.c, p["rsi_daily_trend_sma"]) if daily else ind.ema(s.c, p["rsi_trend_ema"]))
    atr = atr_of(s, p)
    lo_in, hi_in = p["rsi_entry"]
    out = []
    for m in range(1, len(s.c)):
        if rsi[m] is None or trend[m] is None or atr[m] is None:
            continue
        ctx = d.daily[s.sess[m]]
        own = ctx["trend"] if ctx else 0
        if s.c[m] > trend[m] and own == 1 and rsi[m] < lo_in:
            out.append(Signal(s.end[m], 1, s.c[m] - p["atr_stop_mult"] * atr[m], False, "RSI2_X"))
        elif s.c[m] < trend[m] and own == -1 and rsi[m] > hi_in:
            out.append(Signal(s.end[m], -1, s.c[m] + p["atr_stop_mult"] * atr[m], False, "RSI2_X"))
    return out


def session_er(d: Data, i: int) -> float | None:
    a = d.first[d.sess[i]]
    if i - a < 3:
        return None
    path = sum(abs(d.c[x] - d.c[x - 1]) for x in range(a + 1, i + 1))
    return abs(d.c[i] - d.o[a]) / path if path > 0 else None


def sig_bbrev(d: Data, s: Series, p: dict) -> list[Signal]:
    mid, up, lo = _ind(s, "bb", lambda: ind.bollinger(s.c, p["bb_len"], p["bb_k"]))
    adx = _ind(s, "adx", lambda: ind.adx(s.h, s.l, s.c, p["adx_len"]))
    atr = atr_of(s, p)
    out = []
    for m in range(1, len(s.c)):
        if None in (mid[m], up[m - 1], lo[m - 1], adx[m], atr[m]) or s.sess[m] != s.sess[m - 1]:
            continue
        ctx = d.daily[s.sess[m]]
        er = session_er(d, s.end[m])
        if not ctx or ctx["regime"] != "RANGE" or er is None or er >= p["range_max_er"] or adx[m] >= p["bb_max_adx"]:
            continue
        if s.c[m - 1] < lo[m - 1] and s.c[m] > lo[m]:
            out.append(Signal(s.end[m], 1, s.c[m] - p["atr_stop_mult"] * atr[m], False, "BB_MID"))
        elif s.c[m - 1] > up[m - 1] and s.c[m] < up[m]:
            out.append(Signal(s.end[m], -1, s.c[m] + p["atr_stop_mult"] * atr[m], False, "BB_MID"))
    return out


def sig_squeeze(d: Data, s: Series, p: dict) -> list[Signal]:
    mid, up, lo = _ind(s, "bb", lambda: ind.bollinger(s.c, p["bb_len"], p["bb_k"]))
    atr = atr_of(s, p)
    width = [(u - l) / m if None not in (m, u, l) and m else None for m, u, l in zip(mid, up, lo)]
    out, n = [], p["squeeze_lookback"]
    for m in range(n + 1, len(s.c)):
        hist = [w for w in width[m - n - 1:m - 1] if w is not None]
        if width[m - 1] is None or atr[m] is None or len(hist) < n // 2:
            continue
        if percentile_rank(hist, width[m - 1]) > p["squeeze_pct"]:
            continue
        if s.c[m] > up[m]:
            out.append(Signal(s.end[m], 1, s.c[m] - p["atr_stop_mult"] * atr[m]))
        elif s.c[m] < lo[m]:
            out.append(Signal(s.end[m], -1, s.c[m] + p["atr_stop_mult"] * atr[m]))
    return out


def sig_st(d: Data, s: Series, p: dict, period: int, mult: int) -> list[Signal]:
    line, direction, cross = _ind(s, f"st{period},{mult}", lambda: ind.supertrend(s.h, s.l, s.c, period, mult))
    return [Signal(s.end[m], direction[m], line[m], False, f"ST{period},{mult}")
            for m in range(len(s.c)) if cross[m] and direction[m] is not None]


def dmi(h, l, c, n):
    """Wilder +DI / -DI (causal; None until n bars)."""
    pdi, mdi = [None] * len(c), [None] * len(c)
    st = sp = sm = 0.0
    for i in range(1, len(c)):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm = up if up > dn and up > 0 else 0.0
        mdm = dn if dn > up and dn > 0 else 0.0
        tr = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        if i <= n:
            st, sp, sm = st + tr, sp + pdm, sm + mdm
        else:
            st, sp, sm = st - st / n + tr, sp - sp / n + pdm, sm - sm / n + mdm
        if i >= n and st > 0:
            pdi[i], mdi[i] = 100 * sp / st, 100 * sm / st
    return pdi, mdi


def sig_adxpb(d: Data, s: Series, p: dict) -> list[Signal]:
    adx = _ind(s, "adx", lambda: ind.adx(s.h, s.l, s.c, p["adx_len"]))
    pdi, mdi = _ind(s, "dmi", lambda: dmi(s.h, s.l, s.c, p["adx_len"]))
    ema = _ind(s, "ema_pb", lambda: ind.ema(s.c, p["pullback_ema"]))
    atr = atr_of(s, p)
    out = []
    for m in range(len(s.c)):
        if None in (adx[m], pdi[m], mdi[m], ema[m], atr[m]) or adx[m] <= p["adx_min"]:
            continue
        if pdi[m] > mdi[m] and s.l[m] <= ema[m] < s.c[m]:
            out.append(Signal(s.end[m], 1, s.c[m] - p["atr_stop_mult"] * atr[m]))
        elif mdi[m] > pdi[m] and s.h[m] >= ema[m] > s.c[m]:
            out.append(Signal(s.end[m], -1, s.c[m] + p["atr_stop_mult"] * atr[m]))
    return out


def exit_set(d: Data, s: Series, p: dict, key: str) -> dict[int, set]:
    """5m index -> sides that must exit at the next open (the family's own exit on a completed bar)."""
    memo = s.cache.setdefault("exit_sets", {})
    if key in memo:
        return memo[key]
    out: dict = defaultdict(set)
    if key == "RSI2_X":
        rsi = _ind(s, "rsi2", lambda: ind.rsi(s.c, p["rsi_len"]))
        for m, r in enumerate(rsi):
            if r is not None:
                if r > p["rsi_exit"][0]:
                    out[s.end[m]].add(1)
                if r < p["rsi_exit"][1]:
                    out[s.end[m]].add(-1)
    elif key == "BB_MID":
        mid = _ind(s, "bb", lambda: ind.bollinger(s.c, p["bb_len"], p["bb_k"]))[0]
        for m, x in enumerate(mid):
            if x is not None:
                if s.c[m] >= x:
                    out[s.end[m]].add(1)
                if s.c[m] <= x:
                    out[s.end[m]].add(-1)
    elif key.startswith("ST"):
        period, mult = map(int, key[2:].split(","))
        _, direction, cross = _ind(s, f"st{period},{mult}", lambda: ind.supertrend(s.h, s.l, s.c, period, mult))
        for m in range(len(s.c)):
            if cross[m] and direction[m] is not None:
                out[s.end[m]].add(-direction[m])
    memo[key] = out
    return out


def htf_dir(d: Data, tf: str, i: int) -> int | None:
    """Direction of the last COMPLETED ``tf`` Supertrend(7,4) bar at the 5-minute index ``i``."""
    s = series(d, tf)
    _, direction, _ = _ind(s, "st7,4", lambda: ind.supertrend(s.h, s.l, s.c, 7, 4))
    m = last_done(d, s)[i]
    return direction[m] if m >= 0 else None


def passes(d: Data, sig: Signal, flt: str, p: dict) -> bool:
    ctx = d.daily[d.sess[sig.i]]
    if ctx is None:
        return False
    if flt == "TREND":
        return ctx["trend"] == sig.side
    if flt == "WIDTH":
        k = d.sess[sig.i]
        w = int(p.get("_orb_w", 15)) // 5
        a = d.first[k]
        width = max(d.h[a:a + w]) - min(d.l[a:a + w])
        return bool(ctx["atr"]) and width <= p["orb_width_max_atr"] * ctx["atr"]
    if flt == "NR7":
        return bool(ctx["nr7"])
    if flt in ("ATR_HI", "ATR_LO"):
        x = ctx["atr_pct"]
        return x is not None and ((x >= p["atr_split_pct"]) if flt == "ATR_HI" else (x < p["atr_split_pct"]))
    if flt.startswith("VIX_"):
        x = ctx["vix_pct"]
        if x is None:
            return False
        return {"VIX_HI": x >= p["vix_high_pct"], "VIX_LO": x <= p["vix_low_pct"],
                "VIX_MID": p["vix_low_pct"] < x < p["vix_high_pct"]}[flt]
    if flt.startswith("HTF"):
        return htf_dir(d, flt[3:] + "m", sig.i) == sig.side
    if flt == "ER":
        er = session_er(d, sig.i)
        return er is not None and er >= p["er_min"]
    raise ValueError(flt)


def signals(d: Data, v: Variant, p: dict) -> list[Signal]:
    s = series(d, v.tf)
    if v.tf != "D":
        s.cache["minutes"] = int(v.tf[:-1])
    f = v.family
    if f == "ORB":
        out = sig_orb(d, s, p, v.arg[0])
    elif f == "PDH":
        out = sig_pdh(d, s, p)
    elif f == "RETEST":
        out = sig_retest(d, s, p)
    elif f == "DONCHIAN":
        out = sig_donchian(d, s, p)
    elif f == "FAILED":
        out = sig_failed(d, s, p)
    elif f in ("GAP_FADE", "GAP_GO"):
        out = sig_gap(d, s, p, f == "GAP_FADE")
    elif f == "SHOCK":
        out = sig_shock(d, s, p)
    elif f == "RSI2":
        out = sig_rsi2(d, s, p)
    elif f == "BBREV":
        out = sig_bbrev(d, s, p)
    elif f == "SQUEEZE":
        out = sig_squeeze(d, s, p)
    elif f == "ST":
        out = sig_st(d, s, p, *v.arg)
    elif f == "ADXPB":
        out = sig_adxpb(d, s, p)
    else:
        raise ValueError(f)
    q = dict(p, _orb_w=v.arg[0] if f == "ORB" else 15)
    return [x for x in sorted(out, key=lambda x: x.i) if all(passes(d, x, flt, q) for flt in v.filters)]


# ── the walk ──────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Trade:
    session: str
    side: int
    i_entry: int
    entry: float
    stop: float
    risk: float
    i_exit: int
    exit: float
    exit_at_open: bool
    outcome: str            # TARGET STOP TIME SIGNAL
    r: float                # underlying gross R of the first unit
    mfe_r: float
    mae_r: float
    legs: list              # [(units, i_entry, entry, i_exit, exit, exit_at_open)]


def walk(d: Data, sig: Signal, v: Variant, p: dict, times: dict, manage: dict | None = None) -> Trade | None:
    """One position from a signal: next 5m open entry, clipped stop, target, plan/swing exit, R2/R5 rules.
    ``manage`` (T-2954, optional): ``trail_step_r`` = a stepped trail on completed 5-minute closes (best close >= n
    steps -> stop at entry + (n - 1) steps from the next bar, never lowered); ``partial_at_r`` / ``partial_frac`` =
    book that fraction at +partial_at_r R (stop first on the same bar), then the rest trails from the entry price."""
    j = sig.i + 1
    if j >= len(d.ts):
        return None
    k0 = d.sess[j]
    swing = v.tf == "D"
    if not swing and k0 != d.sess[sig.i]:
        return None
    entry, side = d.o[j], sig.side
    lo_pct, hi_pct = p["risk_clip_pct"][v.tf]
    raw = abs(entry - sig.stop) if (entry - sig.stop) * side > 0 else 0.0
    risk = min(max(raw, entry * lo_pct / 100), entry * hi_pct / 100)
    stop = entry - side * risk
    target = entry + side * p["target_r"] * risk if sig.target else None
    exits = exit_set(d, series(d, v.tf), p, sig.exit_key) if sig.exit_key else {}
    last_sess = min(k0 + (v.hold or p["swing_sessions"]) - 1, len(d.days) - 1) if swing else k0
    exit_by = times["exit_by"]
    hold = timedelta(minutes=p["owner"]["min_hold_minutes"]) if v.min_hold else timedelta(0)
    fav = adv = 0.0
    add = None            # (i_entry, price)
    best = entry
    legs_stop = stop
    m = manage or {}
    step, part_r, part_frac = m.get("trail_step_r"), m.get("partial_at_r"), m.get("partial_frac", 0.5)
    part = None           # the booked partial leg
    trailing = step is not None and part_r is None
    best_close = 0.0

    def finish(i, price, at_open, outcome):
        rest = 1 - part[0] if part else 1
        legs = [(rest, j, entry, i, price, at_open)] + ([part] if part else [])
        if add is not None and add[0] <= i:
            legs.append((1, add[0], add[1], i, price, at_open))
        r = sum(u * side * (px - entry) / risk for u, ie, _, _, px, _ in legs if ie == j)
        return Trade(d.days[k0].isoformat(), side, j, entry, stop, risk, i, price, at_open, outcome, round(r, 4),
                     round(fav, 4), round(adv, 4), legs)

    for i in range(j, len(d.ts)):
        k = d.sess[i]
        if k > last_sess:
            break
        o, h, l, c = d.o[i], d.h[i], d.l[i], d.c[i]
        up = side * ((h if side == 1 else l) - entry) / risk
        down = side * (entry - (l if side == 1 else h)) / risk
        if i > j and (o - legs_stop) * side <= 0:                  # opened through the stop
            adv = max(adv, side * (entry - o) / risk)
            return finish(i, o, True, "STOP")
        if (l <= legs_stop) if side == 1 else (h >= legs_stop):
            adv = max(adv, side * (entry - legs_stop) / risk)
            fav = max(fav, min(up, p["target_r"]))
            return finish(i, legs_stop, False, "STOP")
        fav, adv = max(fav, up), max(adv, down)
        if part_r is not None and part is None and ((h >= entry + side * part_r * risk) if side == 1
                                                    else (l <= entry - part_r * risk)):
            level = entry + side * part_r * risk
            part = (part_frac, j, entry, i, max(level, o) if side == 1 else min(level, o), False)
            trailing = True
            legs_stop = max(legs_stop, entry) if side == 1 else min(legs_stop, entry)   # from the next bar
        if trailing and step:
            best_close = max(best_close, side * (c - entry) / risk)
            n = math.floor(best_close / step + 1e-9)
            if n >= 1:
                level = entry + side * (n - 1) * step * risk
                legs_stop = max(legs_stop, level) if side == 1 else min(legs_stop, level)
        held = d.ts[i] + STEP - d.ts[j]
        if target is not None and held >= hold and ((h >= target) if side == 1 else (l <= target)):
            price = max(target, o) if side == 1 else min(target, o)
            return finish(i, price, False, "TARGET")
        if side in exits.get(i, ()) and i + 1 < len(d.ts) and d.sess[i + 1] <= last_sess and (
                swing or (d.sess[i + 1] == k0 and d.close_time(i) < exit_by)):
            return finish(i + 1, d.o[i + 1], True, "SIGNAL")
        if v.add and add is None and i + 1 < len(d.ts) and d.sess[i + 1] == k:
            if side * (c - entry) / risk >= p["owner"]["add_at_r"] and side * (c - best) > 0 and i > j:
                add = (i + 1, d.o[i + 1])
                legs_stop = entry
        best = max(best, h) if side == 1 else min(best, l)
        if k == last_sess and ((not swing and d.close_time(i) >= exit_by) or (swing and i == d.last[k])):
            return finish(i, c, False, "TIME")
    i = min(d.last[last_sess], len(d.ts) - 1)
    return finish(i, d.c[i], False, "TIME")


# ── option leg ────────────────────────────────────────────────────────────────────────────────────────────────
class Pricer:
    """The MODELLED option of a trade (the EMA study's OptionLeg inputs), with a strike choice and per-session IV."""

    def __init__(self, ctx, underlying: str, symbol: str) -> None:
        from backtest.core import engine
        self.e, self.ctx, self.u = engine, ctx, underlying
        self.daily = ctx.cache.daily(symbol)
        self.days = [b.session for b in self.daily]
        catalogue = ctx.cache.contracts().get(underlying) or []
        self.current_lot = catalogue[0].lot_size if catalogue else None
        self.vols: dict = {}

    def vol(self, session: date):
        if session not in self.vols:
            before = self.daily[:bisect_left(self.days, session)]
            found = (self.e.modelled_iv(before, *self.e.iv_inputs(self.ctx, session), self.ctx.model)
                     if len(before) > 30 else None)
            self.vols[session] = (found, before[-1].close if before else None)
        return self.vols[session]

    def contract(self, session: date, spot: float, side: str, vehicle: str, min_days: int):
        from shared.contracts.strikes import atm_strike
        found, ref = self.vol(session)
        if found is None:
            return None
        expiry = next((x for x in self.e.modelled_expiries(self.u, session, self.ctx.model)
                       if (x - session).days >= min_days), None)
        if expiry is None:
            return None
        known = self.e.lot_reader(self.u, session, self.ctx.model, self.current_lot)(expiry)   # T-3607
        if known is None:
            return None
        lot, lot_basis = known
        step = self.e.strike_step(self.u, session, ref, spot, self.ctx.model)[0]
        sign = 1 if side == "CE" else -1
        if vehicle[:3] in ("ITM", "OTM"):                       # ITM05 / OTM05 / ITM10: tenths of a percent of spot
            pct = int(vehicle[3:]) / 1000
            strike = atm_strike(spot * (1 - sign * pct if vehicle[:3] == "ITM" else 1 + sign * pct), step)
        elif vehicle == "FLOOR":
            strike = math.floor(spot / step) * step if side == "CE" else math.ceil(spot / step) * step
        else:
            strike = atm_strike(spot, step)
        c = self.e.Contract(f"{self.e.modelled_name(self.u, expiry, strike, side)}~MODEL", 1, self.u, expiry, strike, side, lot)
        return c, found[1], lot_basis

    def premium(self, contract, spot: float, at: datetime) -> float | None:
        found, _ = self.vol(at.date())
        if found is None:
            return None
        bar = self.e.Bar(at, spot, spot, spot, spot, 0)
        return self.e.premium_bars([bar], contract, found[0], self.ctx.rate, 0)[0].close

    def cost(self, p0: float, p1: float, lot: int, session: date, symbol: str) -> float | None:
        import option_charges
        dated, _ = option_charges.schedule_for(self.ctx.costs, session)
        got = option_charges.costs_for(p0, p1, lot, 1, dated, None, None, symbol)
        return got["total"]


def at_of(d: Data, i: int, at_open: bool) -> datetime:
    return d.ts[i] if at_open else d.ts[i] + STEP


def price_trade(d: Data, t: Trade, v: Variant, pricer: Pricer, p: dict) -> dict | None:
    side = "CE" if t.side == 1 else "PE"
    session = d.days[d.sess[t.i_entry]]
    min_days = p["swing_min_expiry_days"] if v.tf == "D" else p["min_days_to_expiry"]
    got = pricer.contract(session, t.entry, side, v.vehicle, min_days)
    if got is None:
        return None
    contract, iv_source, lot_basis = got
    t0 = d.ts[t.i_entry]
    p0, pstop = pricer.premium(contract, t.entry, t0), pricer.premium(contract, t.stop, t0)
    if p0 is None or pstop is None or not p0 > pstop > 0:
        return None
    lot = contract.lot_size
    net = cost = 0.0
    for units, ie, pe_spot, ix, px_spot, at_open in t.legs:
        pe = p0 if ie == t.i_entry else pricer.premium(contract, pe_spot, d.ts[ie])
        px = pricer.premium(contract, px_spot, at_of(d, ix, at_open))
        if pe is None or px is None:
            return None
        c = pricer.cost(pe, px, lot, session, contract.tradingsymbol)
        if c is None:
            return None
        net += units * ((px - pe) * lot - c)
        cost += units * c
    risk = (p0 - pstop) * lot
    return {"premium_entry": round(p0, 2), "premium_stop": round(pstop, 2), "lot": lot, "lot_basis": lot_basis,
            "expiry": contract.expiry.isoformat(), "strike": contract.strike, "iv_source": iv_source,
            "cost_rupees": round(cost, 2), "net_rupees": round(net, 2), "risk_rupees": round(risk, 2),
            "net_r": round(net / risk, 4), "cost_r": round(cost / risk, 4)}


# ── R1 afternoon-dip carry ────────────────────────────────────────────────────────────────────────────────────
def carry_trades(d: Data, v: Variant, p: dict, pricer: Pricer) -> list[dict]:
    """R1 (owner best trades, 2 Nov review): one decision a session at the bar closing at carry_decision, exit
    next session by the gap plan; CARRY_ANY = the same trade every session with no conditions (control)."""
    q = p["owner"]
    side = v.arg[0]
    g = 1 if side == "CE" else -1
    out = []
    for k, i, ctx in carry_decisions(d, hm(q["carry_decision"])):
        a = d.first[k]
        hi, lo = max(d.h[a:i + 1]), min(d.l[a:i + 1])
        if v.family == "CARRY":
            since = d.c[i] / d.o[a] - 1
            m60 = d.c[i] / d.c[i - 12] - 1
            pos = (d.c[i] - lo) / (hi - lo) if hi > lo else 0.5
            pos = pos if g == 1 else 1 - pos
            if not (g * since > 0 and ctx["tsmom"] is not None and g * ctx["tsmom"] > 0
                    and g * m60 <= -q["carry_60m_move_pct"] / 100
                    and q["carry_range_pos"][0] <= pos <= q["carry_range_pos"][1]):
                continue
        row = carry_leg(d, k, i, side, v.vehicle, p["swing_min_expiry_days"], q, pricer)
        if row is not None:
            out.append(row)
    return out


def carry_decisions(d: Data, decide: time):
    """(session index, 5-minute index of the bar closing at ``decide``, that session's daily context) for every session
    with a next session at most 5 calendar days later and at least 12 bars before the decision bar."""
    for k in range(1, len(d.days) - 1):
        ctx = d.daily[k]
        if ctx is None or (d.days[k + 1] - d.days[k]).days > 5:
            continue
        a, z = d.first[k], d.last[k]
        i = next((x for x in range(a, z) if d.close_time(x) == decide), None)
        if i is None or i - 12 < a:
            continue
        yield k, i, ctx


def carry_leg(d: Data, k: int, i: int, side: str, vehicle: str, min_days: int, q: dict, pricer: Pricer) -> dict | None:
    """One overnight carry decided at the close of 5-minute bar ``i`` of session ``k`` (shared by R1 and T-2737 H1):
    entry at the next bar's open, stop = the underlying beyond the day's extreme so far or the premium down
    carry_premium_stop_pct % (an open through the level fills at the open), next session's exit by the gap plan
    (carry_gap_pct / carry_gap_partial at carry_first_exit, the rest at carry_last_exit)."""
    g = 1 if side == "CE" else -1
    first_exit, last_exit = hm(q["carry_first_exit"]), hm(q["carry_last_exit"])
    nxt, a, z = k + 1, d.first[k], d.last[k]
    hi, lo = max(d.h[a:i + 1]), min(d.l[a:i + 1])
    j = i + 1
    entry = d.o[j]
    session = d.days[k]
    got = pricer.contract(session, entry, side, vehicle, min_days)
    if got is None:
        return None
    contract, iv_source, lot_basis = got
    lot = contract.lot_size
    p0 = pricer.premium(contract, entry, d.ts[j])
    level = lo if g == 1 else hi                                  # underlying stop: the day's extreme so far
    p_level = pricer.premium(contract, level, d.ts[j])
    if not p0 or p_level is None:
        return None
    p_floor = p0 * (1 - q["carry_premium_stop_pct"] / 100)
    risk_prem = p0 - max(p_floor, p_level)
    if risk_prem <= 0:
        return None
    gap = d.o[d.first[nxt]] / d.c[z] - 1
    if g * gap >= q["carry_gap_pct"] / 100:
        plan = [(q["carry_gap_partial"], first_exit), (1 - q["carry_gap_partial"], last_exit)]
    elif g * gap <= -q["carry_gap_pct"] / 100:
        plan = [(1.0, first_exit)]
    else:
        plan = [(1.0, last_exit)]
    fills, left, outcome = [], 1.0, "TIME"
    fav = adv = 0.0
    for x in range(j, d.last[nxt] + 1):
        if left <= 1e-9:
            break
        at_o = d.ts[x]
        if x > j and ((d.o[x] - level) * g <= 0):
            fills.append((left, pricer.premium(contract, d.o[x], at_o), at_o)); left = 0; outcome = "STOP"; break
        worst = d.l[x] if g == 1 else d.h[x]
        pw = pricer.premium(contract, worst, at_o + STEP)
        if (worst - level) * g <= 0 or (pw is not None and pw <= p_floor):
            px = max(p_floor, pricer.premium(contract, level, at_o + STEP) or 0.0)
            fills.append((left, px, at_o + STEP)); left = 0; outcome = "STOP"; break
        best = d.h[x] if g == 1 else d.l[x]
        pb = pricer.premium(contract, best, at_o + STEP)
        if pb is not None and pw is not None:
            fav, adv = max(fav, (pb - p0) / risk_prem), max(adv, (p0 - pw) / risk_prem)
        if d.sess[x] == nxt:
            for frac, when in list(plan):
                if d.close_time(x) == when:
                    fills.append((min(frac, left), pricer.premium(contract, d.c[x], at_o + STEP), at_o + STEP))
                    left -= min(frac, left)
                    plan.remove((frac, when))
    if left > 1e-9:
        x = d.last[nxt]
        fills.append((left, pricer.premium(contract, d.c[x], d.ts[x] + STEP), d.ts[x] + STEP))
    if any(f[1] is None for f in fills):
        return None
    avg = sum(f * px for f, px, _ in fills)
    cost = pricer.cost(p0, avg, lot, session, contract.tradingsymbol)
    if cost is None:
        return None
    net = (avg - p0) * lot - cost
    risk = risk_prem * lot
    return {"session": session.isoformat(), "side": side, "entry_at": d.ts[j].isoformat(),
            "exit_at": fills[-1][2].isoformat(), "outcome": outcome, "underlying_r": None,
            "mfe_r": round(fav, 3), "mae_r": round(adv, 3), "premium_entry": round(p0, 2), "lot": lot,
            "lot_basis": lot_basis, "expiry": contract.expiry.isoformat(), "strike": contract.strike,
            "iv_source": iv_source, "cost_rupees": round(cost, 2), "net_rupees": round(net, 2),
            "risk_rupees": round(risk, 2), "net_r": round(net / risk, 4), "cost_r": round(cost / risk, 4),
            "gap_next": round(gap * 100, 3)}


# ── metrics ───────────────────────────────────────────────────────────────────────────────────────────────────
def metrics(rows: list[dict]) -> dict:
    """The EMA study's metrics (one formula set) plus R per session and its t, outcomes incl. SIGNAL."""
    from backtest.tools.index_study_common import metrics as base
    if not rows:
        return {"trades": 0}
    m = base([dict(x, underlying_r=x.get("underlying_r") or 0.0) for x in rows])
    by: dict = defaultdict(float)
    for x in rows:
        by[x["session"]] += x["net_r"]
    vals = list(by.values())
    mu = sum(vals) / len(vals)
    sd = math.sqrt(sum((x - mu) ** 2 for x in vals) / (len(vals) - 1)) if len(vals) > 1 else 0.0
    m["r_per_session"] = round(mu, 4)
    m["session_t"] = round(mu / sd * math.sqrt(len(vals)), 2) if sd > 0 else None
    und = [x["underlying_r"] for x in rows if x.get("underlying_r") is not None]
    m["underlying_gross_r_mean"] = round(sum(und) / len(und), 4) if und else None
    m["outcomes"] = {o: sum(1 for x in rows if x["outcome"] == o) for o in ("TARGET", "STOP", "TIME", "SIGNAL")}
    return m


def group(rows: list[dict], key) -> dict:
    g: dict = defaultdict(list)
    for x in rows:
        g[key(x)].append(x["net_r"])
    return {str(k): {"n": len(v), "mean_net_r": round(sum(v) / len(v), 4)} for k, v in sorted(g.items(), key=str)}


def status(sel: dict, oos: dict, pos_years: float | None) -> str:
    """The pre-registered verdict (prereg success_bar)."""
    if not sel.get("trades") or not oos.get("trades"):
        return "NOT PROVEN"
    lo = (oos.get("mean_net_r_ci95") or [None])[0]
    base = sel["mean_net_r"] > 0 and oos["mean_net_r"] > 0 and (pos_years or 0) >= 0.5
    if base and lo is not None and lo > 0:
        return "SUPPORTED"
    return "PROMISING" if base else "NOT PROVEN"


def session_times() -> tuple[str, str, str]:
    """The plan window (index_study_common.plan_window, shared.session) with the earliest entry = the close of the first
    5-minute bar after today's continuous open (shared.session.grid_open; 09:20, the EMA study's earliest entry)."""
    import shared.session
    from backtest.tools.index_study_common import plan_window
    from shared.contracts.session_date import ist_today
    today = ist_today()
    return plan_window((datetime.combine(today, shared.session.grid_open(today)) + STEP).strftime("%H:%M"))


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────
TIMEFRAMES = ("5m", "15m", "30m", "60m", "D")      # the matrix's timeframes in order (D = daily)
LIVE_PREREG = Path(__file__).resolve().parents[1] / "studies" / "t2770_live_timeframes_preregistration.json"
LIVE_LAYER = ("MODELLED", "5minute")               # the nightly backtest's searched layer (param_search.LAYER)


def tf_key(text: str) -> str:
    """'daily' / 'D' / '30m' -> the matrix's timeframe key; anything else is refused."""
    key = "D" if str(text).lower() in ("d", "daily", "day") else str(text)
    if key not in TIMEFRAMES:
        raise ValueError(f"unknown timeframe {text!r}: one of {', '.join(TIMEFRAMES)} or daily")
    return key


def walk_rows(d: Data, v: Variant, sigs: list[Signal], p: dict, times: dict, pricer: Pricer,
              extend=None, manage: dict | None = None) -> list[dict]:
    """The labelled trades of one variant's signals: one position at a time, intraday signals inside the plan window
    (the first of a session), each walked on 5-minute bars and priced as the MODELLED option. ``extend`` (optional,
    T-2737 winner carry) maps a finished Trade to the Trade actually held (e.g. kept overnight)."""
    rows, taken, busy_until = [], set(), -1
    for sig in sigs:
        k = d.sess[sig.i]
        if v.tf != "D":
            ct = d.close_time(sig.i)
            if k in taken or not times["from"] <= ct <= times["until"]:
                continue
            if v.cut1330 and ct > times["cut"]:
                continue
        elif sig.i <= busy_until:
            continue
        t = walk(d, sig, v, p, times, manage)
        if t is None:
            continue
        if extend is not None:
            t = extend(d, sig, t)
        priced = price_trade(d, t, v, pricer, p)
        if priced is None:
            continue
        taken.add(k)
        busy_until = t.i_exit
        rows.append({"session": t.session, "side": "CE" if t.side == 1 else "PE",
                     "entry_at": d.ts[t.i_entry].isoformat(),
                     "exit_at": at_of(d, t.i_exit, t.exit_at_open).isoformat(), "outcome": t.outcome,
                     "underlying_r": t.r, "mfe_r": t.mfe_r, "mae_r": t.mae_r, "adds": sum(1 for x in t.legs if x[1] != t.i_entry), **priced})
    return rows


def summarize(rows: list[dict], meta: dict) -> dict:
    """One variant's report entry from its labelled rows (part / regime set), the pre-registered verdict included."""
    from backtest.tools.index_study_common import SELECTION_END
    sel = [x for x in rows if x["session"] <= SELECTION_END]
    oos = [x for x in rows if x["session"] > SELECTION_END]
    years = group(sel, lambda x: x["session"][:4])
    yv = [y["mean_net_r"] for y in years.values()]
    pos_years = round(sum(y > 0 for y in yv) / len(yv), 3) if yv else None
    months: dict = defaultdict(list)
    by_sess: dict = defaultdict(float)
    for x in sel:
        by_sess[x["session"]] += x["net_r"]
    for s_, r_ in by_sess.items():
        months[s_[:7]].append(r_)
    ms, mo = metrics(sel), metrics(oos)
    return {**meta, "selection": ms, "oos": mo, "walk_forward_years": years, "positive_years": pos_years,
            "worst_year": min(yv) if yv else None, "by_side_selection": group(sel, lambda x: x["side"]),
            "by_side_oos": group(oos, lambda x: x["side"]), "by_regime_selection": group(sel, lambda x: x["regime"]),
            "status": status(ms, mo, pos_years),
            "_session_r_selection": [round(by_sess[s_], 4) for s_ in sorted(by_sess)],
            "_months": {m_: sum(v_) / len(v_) for m_, v_ in months.items()}}


def _label(rows: list[dict], name: str, regime, sink) -> None:
    from backtest.tools.index_study_common import SELECTION_END
    for x in rows:
        x["variant"] = name
        x["part"] = "selection" if x["session"] <= SELECTION_END else "oos"
        x["regime"] = regime(date.fromisoformat(x["session"]))
        sink.write(json.dumps(x) + "\n")


# ── T-2770: the live families' evidence re-sampled by timeframe (research rows; the live card keeps its own) ──────
def live_name(family: str, side: str, tf: str) -> str:
    return f"LIVE|{family} {side}|{tf}"


def live_entries(trades: Path, families: set, keep: set[str]) -> dict[str, list[tuple]]:
    """symbol -> [(entry_at, family, side)] of the nightly backtest's development trades of the live families (one
    streamed pass; a row outside the development sessions is dropped as it is read, so the holdout is never kept)."""
    import gzip
    opener = gzip.open if str(trades).endswith(".gz") else open
    out: dict = defaultdict(list)
    with opener(trades, "rt", encoding="utf-8") as handle:
        for line in handle:
            if '"family"' not in line:
                continue
            r = json.loads(line)
            if (r.get("layer"), r.get("interval")) != LIVE_LAYER or r.get("session") not in keep:
                continue
            if (r.get("family"), r.get("side")) in families and r.get("symbol") and r.get("entry_at"):
                out[r["symbol"]].append((r["entry_at"], r["family"], r["side"]))
    return out


def live_signals(d: Data, entries: list[tuple], family: str, side: str, tf: str, p: dict) -> list[Signal]:
    """The live family's signal on ``tf``: the decision bar (the 5-minute bar before the recorded entry) re-sampled to
    the COMPLETED ``tf`` bar that contains it, decided at that bar's close; stop atr_stop_mult x ATR(14) of ``tf``."""
    s = series(d, tf)
    atr = atr_of(s, p)
    idx = {t.replace(tzinfo=None): i for i, t in enumerate(d.ts)}
    g = 1 if side == "CE" else -1
    out = []
    for at, fam, sd in entries:
        if (fam, sd) != (family, side):
            continue
        j = idx.get(datetime.fromisoformat(at).replace(tzinfo=None))
        if j is None or j == 0 or d.sess[j - 1] != d.sess[j]:
            continue
        i0 = j - 1
        m = bisect_left(s.end, i0)
        if m >= len(s.end) or s.sess[m] != d.sess[i0] or atr[m] is None:
            continue
        out.append(Signal(s.end[m], g, s.c[m] - g * p["atr_stop_mult"] * atr[m]))
    return sorted(set(out), key=lambda x: x.i)


def live_variant_rows(ctx, cache, p: dict, lp: dict, times: dict, dev: set[str], trades: Path,
                      tfs: list[str]) -> tuple[dict, dict]:
    """name -> labelled rows over the pre-registered symbols (T-2770 pre-registration), plus the run's facts."""
    families = {tuple(x) for x in lp["families"]}
    entries = live_entries(trades, families, dev)
    ranked_symbols = sorted(entries, key=lambda s_: (-len(entries[s_]), s_))[:int(lp["symbols_top_n"])]
    rows: dict = defaultdict(list)
    failed = {}
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    for symbol in ranked_symbols:
        spot = INDEX_SPOT_NAMES.get(symbol, symbol)    # an index idea's symbol is its option root; bars are the spot's
        try:
            d = build_data(cache.bars("5minute", spot), dev, lp["min_session_bars"])
            if not d.ts:
                failed[symbol] = "no development 5-minute bars"
                continue
            pricer = Pricer(ctx, symbol, spot)
            for family, side in sorted(families):
                for tf in tfs:
                    v = Variant("LIVE", tf, (family, side))
                    rows[live_name(family, side, tf)] += walk_rows(d, v, live_signals(d, entries[symbol], family, side,
                                                                                      tf, p), p, times, pricer)
        except Exception as exc:  # noqa: BLE001 - recorded per symbol in the report, never silent
            failed[symbol] = f"{type(exc).__name__}: {exc}"[:200]
    return rows, {"symbols": ranked_symbols, "failed_symbols": failed, "timeframes": tfs,
                  "families": sorted(" ".join(f) for f in families)}


def run(out: Path, only: set[str] | None = None, timeframes: set[str] | None = None,
        trades: Path | None = None) -> dict:
    """The matrix (``timeframes``: only the variants of those timeframes, T-2770's nightly slice) and, when the
    backtest ``trades`` file is given, the live families re-sampled on the slice's live timeframes."""
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from backtest.tools.index_study_common import INSTRUMENTS, development_windows
    from strategy_lab.stats import deflated_sharpe_from_returns, pbo_cscv
    pre = load_prereg()
    p = pre["params"]
    tfs = {tf_key(t) for t in timeframes} if timeframes else set(TIMEFRAMES)
    config = load_config()
    cache = Cache(data_root(config), config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    entry_from, entry_until, exit_by = session_times()
    times = {"from": hm(entry_from), "until": hm(entry_until), "exit_by": hm(exit_by),
             "cut": hm(p["owner"]["last_entry"])}
    report = {"label": LABEL, "ticket": "T-2642", "prereg": str(PREREG.name), "times": [entry_from, entry_until, exit_by],
              "params": p, "windows": None, "variants": {}, "timeframes": [t for t in TIMEFRAMES if t in tfs]}
    sink = (out / "strategy_matrix_trades.jsonl").open("w", encoding="utf-8")
    dev: set[str] = set()
    for symbol, underlying in INSTRUMENTS.items():
        bars5 = cache.bars("5minute", symbol)
        windows = development_windows(sorted({b.ts.date().isoformat() for b in bars5}))
        dev = dev or windows["development"]
        report["windows"] = report["windows"] or {k: ([min(v), max(v), len(v)] if isinstance(v, set) and v else v)
                                                  for k, v in windows.items()}
        d = build_data(bars5, windows["development"], pre["data"]["min_session_bars"])   # holdout never read
        _, vix = engine.iv_inputs(ctx, d.days[-1] + timedelta(days=1))
        daily_context(d, p, vix, regime)
        pricer = Pricer(ctx, underlying, symbol)
        for v in grid():
            name = v.name(symbol)
            if (only and name not in only) or v.tf not in tfs:
                continue
            if v.family in ("CARRY", "CARRY_ANY"):
                rows = carry_trades(d, v, p, pricer)
            else:
                rows = walk_rows(d, v, signals(d, v, p), p, times, pricer)
            _label(rows, name, regime, sink)
            report["variants"][name] = summarize(rows, {
                "instrument": symbol, "family": v.family, "timeframe": v.tf, "filters": list(v.filters),
                "vehicle": v.vehicle, "owner_rules": [r for r, on in (("R2", v.min_hold), ("R4", v.cut1330),
                                                                     ("R5", v.add)) if on]})
    if trades is not None:
        lp = load_prereg(LIVE_PREREG)
        live_tfs = [t for t in lp["timeframes"] if t in tfs]
        if live_tfs:
            live, facts = live_variant_rows(ctx, cache, p, lp, times, dev, Path(trades), live_tfs)
            report["live"] = {**facts, "label": lp["label"], "prereg": LIVE_PREREG.name}
            for family, side in sorted(tuple(x) for x in lp["families"]):
                for tf in live_tfs:
                    name = live_name(family, side, tf)
                    if only and name not in only:
                        continue
                    rows = live.get(name, [])
                    _label(rows, name, regime, sink)
                    report["variants"][name] = summarize(rows, {
                        "instrument": f"{len(facts['symbols'])} stocks", "family": f"LIVE {family} {side}",
                        "timeframe": tf, "filters": [], "vehicle": "ATM", "owner_rules": [], "live_family": True})
    sink.close()
    # DSR over every registered study trial (+ this run's), PBO over this run's variants on selection months
    from backtest.trial_ledger import STUDY_REGISTER, read_rows
    names = list(report["variants"])
    prior = len(read_rows(STUDY_REGISTER))
    srs = []
    for n in names:
        r = report["variants"][n]["_session_r_selection"]
        if len(r) > 2:
            mu = sum(r) / len(r)
            sd = math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1))
            if sd > 0:
                srs.append(mu / sd)
    var = (sum((x - sum(srs) / len(srs)) ** 2 for x in srs) / (len(srs) - 1)) if len(srs) > 1 else 0.0
    trials = prior + len(names)          # the register before this run's rows + this run's variants
    for n in names:
        rep = report["variants"][n]
        rep["dsr"] = deflated_sharpe_from_returns(rep.pop("_session_r_selection"), trials, var) if var > 0 else None
    matrix = {n: report["variants"][n].pop("_months") for n in names}
    report["pbo"] = pbo_cscv(matrix, 10) if len(matrix) > 1 else None
    report["dsr_trials"] = trials
    (out / "strategy_matrix_report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


STATUS_ORDER = {"SUPPORTED": 0, "PROMISING": 1, "NOT PROVEN": 2}
CARD_FIELDS = ("trades", "sessions", "win_rate", "breakeven_win_rate", "avg_win_r", "avg_loss_r", "mean_net_r",
               "mean_net_r_ci95", "total_net_r", "r_per_session", "session_t", "profit_factor", "net_rupees_total",
               "max_drawdown_rupees", "longest_losing_streak", "holding_minutes_median", "cost_per_trade_r",
               "cost_per_trade_rupees", "mfe_r_mean", "mae_r_mean", "underlying_gross_r_mean", "outcomes")


def ranked(report: dict) -> list[tuple[str, dict]]:
    """The pre-registered ranking: status, then selection mean net R per trade (out of sample never chooses)."""
    return sorted(report["variants"].items(),
                  key=lambda kv: (STATUS_ORDER[kv[1]["status"]], -(kv[1]["selection"].get("mean_net_r") or -9)))


def card_json(report: dict) -> dict:
    """The compact matrix a Backtest Performance card can read (one row per variant, ranked)."""
    rows = []
    for rank, (name, v) in enumerate(ranked(report), 1):
        rows.append({"rank": rank, "variant": name, "instrument": v["instrument"], "family": v["family"],
                     "timeframe": v["timeframe"], "filters": v["filters"], "vehicle": v["vehicle"],
                     "owner_rules": v["owner_rules"], "live_family": bool(v.get("live_family")),
                     "status": v["status"], "positive_years": v["positive_years"],
                     "worst_year": v["worst_year"], "dsr": (v.get("dsr") or {}).get("dsr"),
                     "selection": {k: v["selection"].get(k) for k in CARD_FIELDS},
                     "oos": {k: v["oos"].get(k) for k in CARD_FIELDS}})
    return {"schema": "strategy_matrix/1", "ticket": "T-2642", "label": report["label"], "layer": "MODELLED",
            "evidence": "RESEARCH", "windows": report["windows"], "dsr_trials": report["dsr_trials"],
            "pbo": report["pbo"], "prereg": report["prereg"], "timeframes": report.get("timeframes"),
            "live": report.get("live"), "rows": rows}


def _f(x, w=7, nd=3, pct=False):
    if x is None:
        return " " * (w - 1) + "-"
    return f"{100 * x:{w}.1f}" if pct else f"{x:+{w}.{nd}f}" if isinstance(x, float) else f"{x:>{w}}"


def matrix_text(report: dict) -> str:
    lines = ["rank status      variant                                         | SEL:    n  sess  win%   BE%   avgW   avgL"
             "    R/tr        CI95          R/sess    t    PF    Rs tot   maxDD strk  hold  costR   MFE   MAE  undR yrs+"
             "   DSR | OOS:   n  win%    R/tr        CI95          PF    Rs tot"]
    for rank, (name, v) in enumerate(ranked(report), 1):
        s, o = v["selection"], v["oos"]
        ci = lambda m: "[" + ",".join(_f(x, 6) for x in (m.get("mean_net_r_ci95") or [None, None])) + "]"
        lines.append(
            f"{rank:4d} {v['status']:<11} {name:<47} | SEL:{_f(s.get('trades'), 5)}{_f(s.get('sessions'), 6)}"
            f"{_f(s.get('win_rate'), 6, pct=True)}{_f(s.get('breakeven_win_rate'), 6, pct=True)}{_f(s.get('avg_win_r'), 7, 2)}"
            f"{_f(s.get('avg_loss_r'), 7, 2)}{_f(s.get('mean_net_r'), 8)} {ci(s):<17}{_f(s.get('r_per_session'), 8)}"
            f"{_f(s.get('session_t'), 6, 1)}{_f(s.get('profit_factor'), 6, 2)}{_f(s.get('net_rupees_total'), 10)}"
            f"{_f(s.get('max_drawdown_rupees'), 8)}{_f(s.get('longest_losing_streak'), 5)}"
            f"{_f(s.get('holding_minutes_median'), 6, 0)}{_f(s.get('cost_per_trade_r'), 7, 2)}{_f(s.get('mfe_r_mean'), 6, 2)}"
            f"{_f(s.get('mae_r_mean'), 6, 2)}{_f(s.get('underlying_gross_r_mean'), 6, 2)}{_f(v['positive_years'], 6, 2)}"
            f"{_f((v.get('dsr') or {}).get('dsr'), 6, 2)} | OOS:{_f(o.get('trades'), 4)}{_f(o.get('win_rate'), 6, pct=True)}"
            f"{_f(o.get('mean_net_r'), 8)} {ci(o):<17}{_f(o.get('profit_factor'), 6, 2)}{_f(o.get('net_rupees_total'), 10)}")
    return "\n".join(lines)


def by_timeframe(report: dict) -> str:
    """Per timeframe: how many variants are net positive after costs in selection, out of sample and both."""
    g: dict = defaultdict(list)
    for name, v in report["variants"].items():
        g[v["timeframe"]].append((name, v))
    out = ["tf    variants  sel>0  oos>0  both  median sel R/tr  median oos R/tr  median cost R  best (selection) -> its oos"]
    for tf in ("5m", "15m", "30m", "60m", "D"):
        rows = [x for x in g.get(tf, []) if x[1]["selection"].get("trades")]
        if not rows:
            continue
        sel = sorted(x[1]["selection"]["mean_net_r"] for x in rows)
        oos = sorted(x[1]["oos"].get("mean_net_r", 0) or 0 for x in rows)
        cost = sorted(x[1]["selection"]["cost_per_trade_r"] for x in rows)
        best = max(rows, key=lambda x: x[1]["selection"]["mean_net_r"])
        both = sum(1 for _, v in rows if v["selection"]["mean_net_r"] > 0 and (v["oos"].get("mean_net_r") or 0) > 0)
        out.append(f"{tf:<5}{len(rows):9d}{sum(x > 0 for x in sel):7d}{sum(x > 0 for x in oos):7d}{both:6d}"
                   f"{sel[len(sel) // 2]:+17.3f}{oos[len(oos) // 2]:+17.3f}{cost[len(cost) // 2]:15.3f}  "
                   f"{best[0]} {best[1]['selection']['mean_net_r']:+.3f} -> {best[1]['oos'].get('mean_net_r')}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--timeframes", nargs="*", help="only these timeframes (5m 15m 30m 60m daily; T-2770 slice)")
    parser.add_argument("--trades", help="the nightly backtest trades file: also the live families by timeframe")
    parser.add_argument("--matrix", help="write the ranked matrix (TXT + card JSON) from an existing report JSON")
    args = parser.parse_args(argv)
    if args.matrix:
        report = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
        out = Path(args.out)
        out.with_suffix(".txt").write_text(by_timeframe(report) + "\n\n" + matrix_text(report) + "\n", encoding="utf-8")
        out.with_suffix(".json").write_text(json.dumps(card_json(report), indent=1, default=str), encoding="utf-8")
        return 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = run(out, set(args.only) if args.only else None, set(args.timeframes) if args.timeframes else None,
                 Path(args.trades) if args.trades else None)
    print(json.dumps({k: [v["status"], v["selection"].get("mean_net_r"), v["oos"].get("mean_net_r")]
                      for k, v in report["variants"].items()}, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
