"""Agent C comparison harness: production indicator code vs tools/C/oracle.py on real cached Kite data. READ-ONLY.

Run (as root in WSL, because the minute data is root-only):
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/mnt/d/Projects/MarketMind/mia \
  /opt/marketmind/mia/.venv/bin/python /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/C/compare.py > results.txt
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oracle as O  # noqa: E402

DATA = Path(os.environ.get("MIA_C_DATA", "/opt/marketmind/mia/replay_lab/data"))
MIN = DATA / "minute_history" / "minute"
HIST = DATA / "history"
IST = O.IST
NAN = float("nan")


def load_1m(sym):
    d = json.loads((MIN / f"{sym}.json").read_text())
    rows = [(O.parse_ts(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])) for r in d["candles"]]
    return sorted(rows, key=lambda r: r[0])


def load_hist(name):
    p = HIST / f"{name}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    return [(O.parse_ts(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])) for r in d["candles"]]


def cols(rows, start=1):
    return [[r[start + i] for r in rows] for i in range(5)]  # o,h,l,c,v


def isnum(x):
    return x is not None and x == x


def cmp(label, prod, ref, tols=(1e-9, 1e-6, 1e-4, 1e-2)):
    """Align two series (None/NaN = undefined). Report definedness, max abs/rel diff, mean abs, last index above each tol."""
    n = min(len(prod), len(ref))
    both = [i for i in range(n) if isnum(prod[i]) and isnum(ref[i])]
    pd_first = next((i for i in range(n) if isnum(prod[i])), None)
    rf_first = next((i for i in range(n) if isnum(ref[i])), None)
    only_p = sum(1 for i in range(n) if isnum(prod[i]) and not isnum(ref[i]))
    only_r = sum(1 for i in range(n) if isnum(ref[i]) and not isnum(prod[i]))
    if not both:
        print(f"  {label}: NO OVERLAP prod_first={pd_first} ref_first={rf_first} only_prod={only_p} only_ref={only_r}")
        return None
    ad = [abs(prod[i] - ref[i]) for i in both]
    rd = [abs(prod[i] - ref[i]) / max(abs(ref[i]), 1e-12) for i in both]
    out = {"n": len(both), "max_abs": max(ad), "mean_abs": sum(ad) / len(ad), "max_rel": max(rd)}
    conv = {}
    for t in tols:
        bad = [k for k, i in enumerate(both) if rd[k] > t]
        conv[t] = (both[bad[-1]] + 1) if bad else both[0]
    last = both[-1]
    print(f"  {label}: n={out['n']} defined prod@{pd_first} ref@{rf_first} only_prod={only_p} only_ref={only_r} | max_abs={out['max_abs']:.3e} "
          f"mean_abs={out['mean_abs']:.3e} max_rel={out['max_rel']:.3e} | converge(rel<tol from bar): "
          + " ".join(f"{t:g}->{conv[t]}" for t in tols) + f" | last: prod={prod[last]:.6f} ref={ref[last]:.6f}")
    return out


def section(t):
    print(f"\n=== {t} ===")


# ------------------------------------------------------------------------------------------------------------------ data
SYMS = ["NIFTY_50", "HDFCBANK", "RELIANCE", "ABB"]
D = {}
for s in SYMS:
    try:
        D[s] = load_1m(s)
    except Exception as e:  # noqa: BLE001
        print("load fail", s, e)
print("symbols loaded:", {s: len(v) for s, v in D.items()})
nifty1 = D["NIFTY_50"]
print("NIFTY_50 1m bars:", len(nifty1), "sessions:", len({r[0].astimezone(IST).date() for r in nifty1}),
      "nonzero-volume bars:", sum(1 for r in nifty1 if r[5] > 0))

# ------------------------------------------------------------------------------------------------------------------ production imports
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from signal_engine import indicators as SI  # noqa: E402
from signal_engine import bars as SB  # noqa: E402
from signal_engine import scanner as SS  # noqa: E402
from signal_engine.types import Bar as SBar  # noqa: E402
from signal_engine import variants as SV  # noqa: E402
from orchestrator import indicators as OI  # noqa: E402
from orchestrator.candles import Candle  # noqa: E402
from orchestrator.ideas import series as IS  # noqa: E402
from orchestrator.ideas import early_exit as EE  # noqa: E402
from insight_data import signals as IG  # noqa: E402
from replay_lab.selection import regime as RG  # noqa: E402

print("signal_engine.indicators active implementation:", SI.active_implementation())


def sig_bars(rows, tf="1m", symbol="X"):
    return [SBar(symbol, tf, r[0], r[1], r[2], r[3], r[4], int(r[5]), "HIST") for r in rows]


def orch_candles(rows, minutes):
    return [Candle(r[0].astimezone(timezone.utc), (r[0] + timedelta(minutes=minutes)).astimezone(timezone.utc), r[1], r[2], r[3], r[4],
                   int(r[5]), True, f"{minutes}m") for r in rows]


def ideas_bars(rows):
    return [IS.Bar(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows]


def ig_bars(rows):
    return [[r[1], r[2], r[3], r[4]] for r in rows]


def ser(f, candles, n):
    return f(candles, n)


# ------------------------------------------------------------------------------------------------------------------ T0 bars
section("T0 bars: 1m->5m aggregation, production vs oracle vs Kite native 5minute")
for s in ["HDFCBANK", "RELIANCE", "ABB"]:
    rows = D[s]
    mine = O.aggregate(rows, 5)
    prod = SB.aggregate(sig_bars(rows), "5m", include_partial=False)
    key = lambda t: t.astimezone(IST)  # noqa: E731
    pm = {key(b.ts_open): (b.o, b.h, b.l, b.c, b.v) for b in prod}
    om = {key(r[0]): (r[1], r[2], r[3], r[4], r[5]) for r in mine if r[6] >= 1}
    mism = [k for k in om if k in pm and any(abs(a - b) > 1e-9 for a, b in zip(om[k], pm[k]))]
    print(f"  {s}: oracle buckets={len(om)} prod buckets={len(pm)} only_in_oracle={len(set(om)-set(pm))} only_in_prod={len(set(pm)-set(om))} value_mismatch={len(mism)}")
    nat = load_hist(f"{s}_5minute")
    if nat:
        nm = {key(r[0]): r[1:6] for r in nat}
        common = [k for k in nm if k in pm]
        bad = {"o": 0, "h": 0, "l": 0, "c": 0, "v": 0}
        for k in common:
            for j, nme in enumerate("ohlcv"):
                if abs(nm[k][j] - pm[k][j]) > 1e-9:
                    bad[nme] += 1
        print(f"     vs Kite native 5minute: native={len(nm)} common={len(common)} only_native={len(set(nm)-set(pm))} only_agg={len(set(pm)-set(nm))} field mismatches={bad}")
    # short buckets (missing minutes inside a bucket)
    short = sum(1 for r in mine if r[6] < 5)
    print(f"     buckets with <5 constituent 1m bars (missing minutes): {short}")

# 5m series used below
rows5 = {s: O.aggregate(D[s], 5) for s in D}

# ------------------------------------------------------------------------------------------------------------------ T1 EMA
section("T1 EMA(9,20,21,44,50,200) on NIFTY_50 5m closes (%d bars)" % len(rows5["NIFTY_50"]))
r5 = rows5["NIFTY_50"]
o5, h5, l5, c5, v5 = [list(x) for x in zip(*[(r[1], r[2], r[3], r[4], r[5]) for r in r5])]
ts5 = [r[0] for r in r5]
candles5 = orch_candles(r5, 5)
for p in (9, 20, 21, 44, 50, 200):
    ref_sma = O.ema_sma_seed(c5, p)
    ref_first = O.ema_first_seed(c5, p)
    pdser = pd.Series(c5).ewm(span=p, adjust=False).mean().tolist()
    print(f" period {p}")
    cmp("oracle first-seed vs pandas ewm(adjust=False) (oracle self-check)", ref_first, pdser)
    cmp("signal_engine.ema vs oracle SMA-seed", SI.ema(c5, p), ref_sma)
    cmp("orchestrator.ema_series vs oracle SMA-seed", OI.ema_series(candles5, p), ref_sma)
    cmp("insight ema_series vs oracle SMA-seed", IG.ema_series(c5, p), ref_sma)
    cmp("ideas.series.ema vs oracle first-seed", IS.ema(c5, p), ref_first)
    cmp("ideas.series.ema vs oracle SMA-seed (convention gap)", IS.ema(c5, p), ref_sma)
    cmp("SMA-seed vs first-seed (convention gap, oracle only)", ref_sma, ref_first)

# ------------------------------------------------------------------------------------------------------------------ T2 streaming vs batch, numba vs python
section("T2 signal_engine IndicatorSeries: streaming push vs batch seed vs oracle; numba vs python backend")
bars5 = sig_bars(r5, "5m")
SI.set_backend("python")
st = SI.IndicatorSeries("5m", keep=len(bars5) + 5)
snaps = [st.push(b) for b in bars5]
sd = SI.IndicatorSeries("5m", keep=len(bars5) + 5)
sd.seed(bars5)
sn = list(sd.snapshots(len(bars5)))
for fld, ref in (("ema9", O.ema_sma_seed(c5, 9)), ("ema21", O.ema_sma_seed(c5, 21)), ("ema44", O.ema_sma_seed(c5, 44)),
                 ("ema200", O.ema_sma_seed(c5, 200)), ("rsi14", O.rsi_wilder(c5, 14)), ("atr14", O.atr_wilder(h5, l5, c5, 14))):
    cmp(f"streaming {fld} vs oracle", [getattr(s, fld) for s in snaps], ref)
    cmp(f"seed()   {fld} vs streaming", [getattr(s, fld) for s in sn], [getattr(s, fld) for s in snaps][-len(sn):], tols=(0.0, 1e-12))
# vol_ma20_prev: SMA of 20 bars BEFORE current
vm = [NAN] * len(v5)
for i in range(20, len(v5)):
    vm[i] = sum(v5[i - 20:i]) / 20
cmp("vol_ma20_prev vs oracle (SMA of the 20 PRIOR bars)", [s.vol_ma20_prev for s in snaps], vm)
SI.set_backend("auto")
try:
    sn2 = SI.IndicatorSeries("5m", keep=len(bars5) + 5)
    sn2.seed(bars5)
    nb = list(sn2.snapshots(len(bars5)))
    print("  numba active:", SI.active_implementation())
    for fld in ("ema9", "ema200", "rsi14", "atr14"):
        cmp(f"numba {fld} vs python streaming", [getattr(s, fld) for s in nb], [getattr(s, fld) for s in snaps])
except Exception as e:  # noqa: BLE001
    print("  numba comparison failed:", type(e).__name__, e)

# ------------------------------------------------------------------------------------------------------------------ T3 live-window EMA200
section("T3 EMA200 as the LIVE orchestrator computes it (last 300 closed 5m bars, SMA-seed restarts every bar) vs continuous EMA200")
cont = O.ema_sma_seed(c5, 200)           # continuous, SMA seed at bar 199
cont_first = O.ema_first_seed(c5, 200)
live_err, live_err_first, replay_err = [], [], []
atr_ref = O.atr_wilder(h5, l5, c5, 14)
for t in range(1000, len(c5)):           # skip first 1000 bars so the continuous series is itself converged (0.99^800 = 3e-4)
    w = candles5[max(0, t - 299):t + 1]
    live = OI.ema(w, 200)
    live_err.append(live - cont_first[t])
    live_err_first.append((live - cont[t]))
    wr = candles5[max(0, t - 749):t + 1]     # replay prefix of ~10 sessions (14 calendar days) is up to ~750 bars
    replay_err.append(OI.ema(wr, 200) - cont_first[t])
def stat(a):
    a2 = sorted(abs(x) for x in a)
    return f"max={a2[-1]:.2f} p95={a2[int(0.95*len(a2))]:.2f} mean={sum(a2)/len(a2):.2f}"
print(f"  n={len(live_err)} bars. |live300 - continuous|  (index points): {stat(live_err)};  mean ATR14(5m) on these bars = {sum(atr_ref[1000:])/len(atr_ref[1000:]):.2f}")
print(f"  |replay750 - continuous| (index points): {stat(replay_err)}")
print(f"  |live300 - replay750| (live vs replay of the SAME bar) : {stat([a-b for a,b in zip(live_err, replay_err)])}")
print(f"  continuous SMA-seed vs first-seed after 1000 bars: {stat([cont[t]-cont_first[t] for t in range(1000,len(c5))])}")
# in ATR units + sign flips of (close - ema200)
flips = sum(1 for k, t in enumerate(range(1000, len(c5))) if (c5[t] > OI.ema(candles5[max(0, t-299):t+1], 200)) != (c5[t] > cont_first[t]))
print(f"  bars where (close > EMA200) differs between live300 and continuous: {flips} of {len(live_err)} ({100*flips/len(live_err):.2f}%)")
# signal engine: how much history seeds the 15m EMA200 (warm 3*200 15m bars = 24 sessions + margin)?
r15 = O.aggregate(nifty1, 15)
c15 = [r[4] for r in r15]
print(f"  15m bars available: {len(c15)}")
full15 = O.ema_sma_seed(c15, 200)
for hist in (600, 700, 800):
    errs = []
    for t in range(max(hist, 800), len(c15)):
        w = c15[t - hist + 1:t + 1]
        e = O.ema_sma_seed(w, 200)[-1]
        errs.append(e - full15[t])
    if errs:
        print(f"  signal_engine 15m EMA200 seeded from the last {hist} 15m bars vs seeded from full history: {stat(errs)} (n={len(errs)})")

# ------------------------------------------------------------------------------------------------------------------ T4 RSI
section("T4 RSI(14) on NIFTY 5m closes")
ref = O.rsi_wilder(c5, 14)
cmp("signal_engine.rsi_wilder vs oracle", SI.rsi_wilder(c5, 14), ref)
cmp("orchestrator.rsi_series vs oracle", OI.rsi_series(candles5, 14), ref)
cmp("insight rsi_series vs oracle", IG.rsi_series(c5, 14), ref)
cmp("ideas.series.rsi (first-value seed, alpha 1/n) vs oracle", IS.rsi(c5, 14), ref)
cut = O.rsi_cutler(c5, 14)
cmp("Athena-style Cutler SMA RSI (oracle rsi_cutler) vs Wilder oracle", cut, ref, tols=(1e-2, 1, 5))
# Athena actual formula transcribed from market_data_service._rsi (pandas rolling mean)
def athena_rsi(close):
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, float("nan"))
    return (100 - 100 / (1 + rs))
ar = athena_rsi(pd.Series(c5)).tolist()
cmp("Athena market_data_service._rsi (transcribed) vs oracle Wilder", ar, ref, tols=(1e-2, 1, 5))
d = [abs(a - b) for a, b in zip(ar, ref) if isnum(a) and isnum(b)]
print(f"  Athena-vs-Wilder RSI abs difference: mean={sum(d)/len(d):.2f} p95={sorted(d)[int(.95*len(d))]:.2f} max={max(d):.2f} (RSI points)")
# daily-bar view (what Athena uses: daily)
daily = {}
for r in nifty1:
    daily.setdefault(r[0].astimezone(IST).date(), []).append(r)
dc = [daily[k][-1][4] for k in sorted(daily)]
print(f"  daily closes available: {len(dc)} (63 sessions: Wilder RSI barely converged)")
# edge cases
mono = [100 + i for i in range(40)]
print("  EDGE all-gains series: oracle", O.rsi_wilder(mono, 14)[-1], "| signal_engine", SI.rsi_wilder(mono, 14)[-1], "| orchestrator",
      OI.rsi_series(orch_candles([(r5[0][0] + timedelta(minutes=5*i), x, x+1, x-1, x, 1) for i, x in enumerate(mono)], 5), 14)[-1],
      "| ideas.series.rsi", IS.rsi(mono, 14)[-1], "| Athena _rsi", float(pd.Series(mono, dtype=float).pipe(lambda s: (lambda g, l: (100 - 100/(1+g/l.replace(0, float('nan')))).iloc[-1])(s.diff().clip(lower=0).rolling(14).mean(), (-s.diff().clip(upper=0)).rolling(14).mean()))))
flat = [100.0] * 40
print("  EDGE flat series (no gains no losses): oracle", O.rsi_wilder(flat, 14)[-1], "| signal_engine", SI.rsi_wilder(flat, 14)[-1], "| ideas.series.rsi", IS.rsi(flat, 14)[-1])

# ------------------------------------------------------------------------------------------------------------------ T5 ATR
section("T5 ATR(14) on NIFTY 5m (intraday) and on daily bars (option-stop input)")
ref = O.atr_wilder(h5, l5, c5, 14)
cmp("signal_engine.atr_wilder vs oracle", SI.atr_wilder(h5, l5, c5, 14), ref)
cmp("orchestrator.atr_series vs oracle", OI.atr_series(candles5, 14), ref)
cmp("signal_engine.variants.atr_wilder vs oracle", [SV.atr_wilder(sig_bars(r5, '5m'), 14).get(t.astimezone(IST), None) for t in ts5], ref)
cmp("ideas.series.atr (first-value seed) vs oracle", IS.atr(ideas_bars(r5), 14), ref)
cmp("insight atr_series (SMA of TR, documented for AlphaTrend) vs oracle Wilder", IG.atr_series([[0, h, l, c] for h, l, c in zip(h5, l5, c5)], 14), ref, tols=(1e-2, 1e-1))
ew = pd.Series(O.true_range(h5, l5, c5)).ewm(span=14, adjust=False).mean().tolist()
cmp("Athena style ewm(span=14) ATR vs Wilder oracle", ew, ref, tols=(1e-2, 1e-1, 0.3))
dh = [max(r[2] for r in daily[k]) for k in sorted(daily)]
dl = [min(r[3] for r in daily[k]) for k in sorted(daily)]
dcl = [daily[k][-1][4] for k in sorted(daily)]
dbars = [IS.Bar(daily[k][0][0].replace(hour=0, minute=0), daily[k][0][1], max(r[2] for r in daily[k]), min(r[3] for r in daily[k]), daily[k][-1][4], 1.0) for k in sorted(daily)]
refd = O.atr_wilder(dh, dl, dcl, 14)
cmp("daily ideas.series.atr vs oracle Wilder (63 sessions only)", IS.atr(dbars, 14), refd, tols=(1e-2, 5e-2, 0.1))
print(f"  daily NIFTY: ideas ATR last={IS.atr(dbars,14)[-1]:.2f} oracle Wilder last={refd[-1]:.2f}  (the daily ATR feeds option stop/target levels)")

# ------------------------------------------------------------------------------------------------------------------ T6 VWAP
section("T6 VWAP")
for s in ("HDFCBANK", "RELIANCE"):
    rows = D[s]
    t1, o1, h1, l1, c1, v1 = [list(x) for x in zip(*rows)]
    ref1 = O.vwap_session(t1, h1, l1, c1, v1)
    # last-of-day VWAP per session on 1m
    sc = SS.vwap_from_bars([SBar(s, "1m", r[0], r[1], r[2], r[3], r[4], int(r[5]), "HIST") for r in rows if r[0].astimezone(IST).date() == rows[-1][0].astimezone(IST).date()])
    print(f"  {s}: scanner.vwap_from_bars (last session) = {sc:.4f}; oracle session VWAP last bar = {ref1[-1]:.4f}; diff={sc-ref1[-1]:.2e}")
    ib = ideas_bars(rows)
    cmp(f"{s} 1m ideas.series.session_vwap vs oracle", [x if x is not None else NAN for x in IS.session_vwap(ib)], ref1)
    last_day = rows[-1][0].astimezone(IST).date()
    day_bars = [b for b in ib if b.session == last_day]
    cmp(f"{s} 1m early_exit.vwap_series (single session) vs oracle", [x if x is not None else NAN for x in EE.vwap_series(day_bars)],
        [x for x, r in zip(ref1, rows) if r[0].astimezone(IST).date() == last_day])
    # orchestrator.vwap with multi-day candle list vs per-session
    oc = orch_candles(rows, 1)
    whole = OI.vwap(oc)
    print(f"  {s}: orchestrator.vwap(ALL {len(oc)} candles, 63 sessions, no reset) = {whole:.2f} vs correct session VWAP = {ref1[-1]:.2f} (diff {whole-ref1[-1]:+.2f}); with session_candles as the pipeline passes it: "
          f"{OI.vwap([c for c in oc if c.open_time.astimezone(IST).date()==last_day]):.4f}")
    # 5m-bar VWAP vs 1m-bar VWAP at each 5m close, last 20 sessions
    r5s = O.aggregate(rows, 5)
    t5, o5s, h5s, l5s, c5s, v5s = [list(x) for x in zip(*[r[:6] for r in r5s])]
    ref5 = O.vwap_session(t5, h5s, l5s, c5s, v5s)
    one_at5 = {}
    for t, v in zip(t1, ref1):
        one_at5[t] = v
    diffs = []
    for t, v5_ in zip(t5, ref5):
        last_min = t + timedelta(minutes=4)
        if last_min in one_at5 and isnum(v5_) and isnum(one_at5[last_min]):
            diffs.append((v5_ - one_at5[last_min]) / one_at5[last_min] * 100)
    diffs_abs = sorted(abs(x) for x in diffs)
    print(f"  {s}: 5m-bar VWAP vs 1m-bar VWAP at the same close: n={len(diffs)} mean|diff|={sum(diffs_abs)/len(diffs_abs):.4f}% p95={diffs_abs[int(.95*len(diffs_abs))]:.4f}% max={diffs_abs[-1]:.4f}%")
    # bands
    one_day = [(r[0], r[2], r[3], r[4], r[5]) for r in rows if r[0].astimezone(IST).date() == last_day]
    bands = OI.vwap_bands(oc[-len(one_day):])
    ou, ol = O.vwap_sd_bands(*zip(*[(r[0], r[1], r[2], r[3], r[4]) for r in one_day]), 1.0)
    print(f"  {s}: vwap_bands upper_1 prod={bands['upper_1']:.4f} oracle={ou[-1]:.4f}; lower_1 prod={bands['lower_1']:.4f} oracle={ol[-1]:.4f}")
print(f"  NIFTY_50 index: volume>0 bars = {sum(1 for r in nifty1 if r[5] > 0)} of {len(nifty1)}  -> orchestrator.vwap(NIFTY candles) = "
      f"{OI.vwap(orch_candles(rows5['NIFTY_50'][-75:], 5))} ; ideas.session_vwap last = {IS.session_vwap(ideas_bars(nifty1[-375:]))[-1]}")

# ------------------------------------------------------------------------------------------------------------------ T7 Supertrend
section("T7 Supertrend(7,3) on NIFTY 5m: orchestrator vs oracle (both published variants) vs chart JS port vs Athena (10,3 ewm)")
val_p, dir_p, st_p = O.supertrend(h5, l5, c5, 7, 3.0, "prev")
val_c, dir_c, st_c = O.supertrend(h5, l5, c5, 7, 3.0, "cur")
pts = OI.supertrend_series(candles5, 7, 3.0)
pv = [p.value if p else NAN for p in pts]
pdir = [p.direction if p else 0 for p in pts]
first = next(i for i, p in enumerate(pts) if p)
cmp("orchestrator supertrend value vs oracle[compare=prev]", pv, val_p)
cmp("orchestrator supertrend value vs oracle[compare=cur] (Pine built-in)", pv, val_c, tols=(1e-9, 1e-6, 1e-4, 1e-2))
dis_prev = sum(1 for i in range(first, len(c5)) if pdir[i] != dir_p[i])
dis_cur = sum(1 for i in range(first, len(c5)) if pdir[i] != dir_c[i])
cross_p = sum(1 for p in pts if p and p.crossover)
cross_c = sum(1 for i in range(first + 1, len(c5)) if dir_c[i] != dir_c[i - 1])
print(f"  direction disagreements vs oracle prev={dis_prev}, vs oracle cur={dis_cur} of {len(c5)-first} bars; production crossovers={cross_p}, oracle[cur] crossovers={cross_c}")
print(f"  first exposed bar: production={first} (=2*period), oracle first ATR bar={st_p}")

def js_supertrend(h, l, c, period=7, mult=3.0):
    """Line-by-line transcription of mia/athena/app/client/lib/chartIndicators.js supertrend()."""
    n = len(c)
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i-1]), abs(l[i] - c[i-1])) for i in range(1, n)]
    atr = sum(tr[1:period + 1]) / period
    upper = lower = 0.0
    up = True
    out = [NAN] * n
    d = [0] * n
    for i in range(period, n):
        if i > period:
            atr = (atr * (period - 1) + tr[i]) / period
        mid = (h[i] + l[i]) / 2
        bu, bl = mid + mult * atr, mid - mult * atr
        pc = c[i - 1]
        upper = bu if (i == period or bu < upper or pc > upper) else upper
        lower = bl if (i == period or bl > lower or pc < lower) else lower
        if up and c[i] < lower:
            up = False
        elif (not up) and c[i] > upper:
            up = True
        out[i] = lower if up else upper
        d[i] = 1 if up else -1
    return out, d
jv, jd = js_supertrend(h5, l5, c5, 7, 3.0)
cmp("CHART JS supertrend value vs orchestrator supertrend", jv, pv, tols=(1e-9, 1e-6, 1e-4, 1e-2))
print(f"  direction disagreement chart-JS vs orchestrator: {sum(1 for i in range(first, len(c5)) if jd[i] != pdir[i])} of {len(c5)-first}")
# Athena backtest_service supertrend (10,3), ewm ATR
def athena_st(h, l, c, span=10, mult=3.0):
    hs, ls, cs = pd.Series(h), pd.Series(l), pd.Series(c)
    atr_v = pd.concat([hs - ls, (hs - cs.shift()).abs(), (ls - cs.shift()).abs()], axis=1).max(axis=1).ewm(span=span, adjust=False).mean().to_numpy(dtype=float)
    hl2 = ((hs + ls) / 2).to_numpy(dtype=float)
    cl = cs.to_numpy(dtype=float)
    up, lo = (hl2 + mult * atr_v).copy(), (hl2 - mult * atr_v).copy()
    tr = [1] * len(cl)
    for i in range(1, len(cl)):
        lo[i] = max(lo[i], lo[i-1]) if cl[i-1] > lo[i-1] else lo[i]
        up[i] = min(up[i], up[i-1]) if cl[i-1] < up[i-1] else up[i]
        tr[i] = (1 if cl[i] > up[i] else -1) if tr[i-1] == -1 else (-1 if cl[i] < lo[i] else 1)
    return tr
ad = athena_st(h5, l5, c5, 10, 3.0)
cmp_dir = sum(1 for i in range(first, len(c5)) if ad[i] != dir_c[i])
print(f"  Athena 'Supertrend (10,3)' (ewm span=10 ATR, current-band flip) vs Pine ta.supertrend(3,10): direction disagreements {cmp_dir} of {len(c5)-first}")
ref10, d10, _ = O.supertrend(h5, l5, c5, 10, 3.0, "cur")
print(f"  Athena (10,3) vs oracle (10,3,Wilder,cur): disagreements {sum(1 for i in range(first, len(c5)) if ad[i] != d10[i])} of {len(c5)-first}")

# ------------------------------------------------------------------------------------------------------------------ T8 ADX
section("T8 ADX(14): insight adx_value, replay regime.adx, Athena ewm ADX vs oracle (NIFTY 5m)")
adx_ref, pdi_ref, mdi_ref = O.adx_wilder(h5, l5, c5, 14)
bars_ig = [[0, h, l, c] for h, l, c in zip(h5, l5, c5)]
ins = [NAN] * len(c5)
for t in range(28, len(c5), 1):
    w = bars_ig[max(0, t - 399):t + 1]   # insight calls on a window; use a long window so only definition matters
    v = IG.adx_value(w, 14)
    ins[t] = v if v is not None else NAN
# insight rounds to 2 dp; only compare where window == full history is not feasible: compare on windows <=400 vs oracle on the same window
errs = []
for t in range(500, len(c5), 37):
    w = bars_ig[t - 399:t + 1]
    v = IG.adx_value(w, 14)
    ref_w = O.adx_wilder([b[1] for b in w], [b[2] for b in w], [b[3] for b in w], 14)[0][-1]
    errs.append(abs(v - ref_w))
print(f"  insight adx_value vs oracle on identical 400-bar windows: n={len(errs)} max_abs={max(errs):.4f} (insight rounds to 2dp)")
rb = [IS.Bar(t, o, h, l, c, v) for t, o, h, l, c, v in zip(ts5, o5, h5, l5, c5, v5)]
reg = RG.adx(rb, 14)
cmp("replay regime.adx (first-value seeded, alpha 1/n) vs oracle Wilder-sum ADX", reg, adx_ref, tols=(1e-2, 1e-1, 1.0))
# on daily
dr = [IS.Bar(daily[k][0][0], daily[k][0][1], max(r[2] for r in daily[k]), min(r[3] for r in daily[k]), daily[k][-1][4], 1.0) for k in sorted(daily)]
regd = RG.adx(dr, 14)
refd_adx = O.adx_wilder(dh, dl, dcl, 14)[0]
cmp("DAILY regime.adx vs oracle (63 sessions)", regd, refd_adx, tols=(1e-2, 1e-1, 1.0))
print(f"  daily last: regime.adx={regd[-1]:.2f} oracle={refd_adx[-1]:.2f}")
def athena_adx(hs, ls, cs, period=14):
    high, low, close = pd.Series(hs), pd.Series(ls), pd.Series(cs)
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    dm_pos, dm_neg = high.diff(), -low.diff()
    dm_pos = dm_pos.where((dm_pos > dm_neg) & (dm_pos > 0), 0.0)
    dm_neg = dm_neg.where((dm_neg > dm_pos) & (dm_neg > 0), 0.0)
    di_pos = 100 * dm_pos.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    di_neg = 100 * dm_neg.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    dx = 100 * (di_pos - di_neg).abs() / (di_pos + di_neg).replace(0, float("nan"))
    return dx.ewm(span=period, adjust=False).mean().tolist()
cmp("Athena market_regime._adx (ewm span=14, transcribed) vs oracle", athena_adx(h5, l5, c5), adx_ref, tols=(1e-2, 1.0, 3.0))
da = [abs(a - b) for a, b in zip(athena_adx(h5, l5, c5), adx_ref) if isnum(a) and isnum(b)]
print(f"  Athena ADX vs Wilder ADX abs difference (ADX points): mean={sum(da)/len(da):.2f} p95={sorted(da)[int(.95*len(da))]:.2f} max={max(da):.2f}")

# ------------------------------------------------------------------------------------------------------------------ T9 MACD
section("T9 MACD(12,26,9) histogram: ideas.series.macd_histogram vs oracle (pandas-style and TA-Lib style)")
hist_prod = IS.macd_histogram(dcl)
_, _, hf = O.macd(dcl, seed="first")
_, _, hs = O.macd(dcl, seed="sma")
cmp("daily NIFTY ideas.macd_histogram vs oracle first-seed (pandas style)", hist_prod, hf)
cmp("daily NIFTY ideas.macd_histogram vs oracle SMA-seed (TA-Lib style)", hist_prod, hs, tols=(1e-2, 1e-1, 1.0))
hist5 = IS.macd_histogram(c5)
_, _, hs5 = O.macd(c5, seed="sma")
_, _, hf5 = O.macd(c5, seed="first")
cmp("5m NIFTY ideas.macd_histogram vs oracle SMA-seed", hist5, hs5, tols=(1e-4, 1e-2, 1e-1))
cmp("5m NIFTY ideas.macd_histogram vs oracle first-seed", hist5, hf5)
print(f"  daily: prod last hist={hist_prod[-1]:.4f}, TA-Lib-style last={hs[-1]:.4f} (63 daily bars); defined from bar 0 in production (no warm-up gate)")

# ------------------------------------------------------------------------------------------------------------------ T10 Bollinger
section("T10 Bollinger(20,2): orchestrator (population std) vs oracle; Athena pandas std (ddof=1)")
mid_o, up_o, lo_o = O.bollinger(c5, 20, 2.0, 0)
bb = [OI.bollinger_bands(candles5[:i + 1], 20, 2.0) for i in range(0, len(c5), 1)]
cmp("orchestrator.bollinger_bands upper vs oracle ddof=0", [b.upper if b else NAN for b in bb], up_o)
cmp("orchestrator.bollinger_bands lower vs oracle ddof=0", [b.lower if b else NAN for b in bb], lo_o)
sd1 = pd.Series(c5).rolling(20).std()
up_a = (pd.Series(c5).rolling(20).mean() + 2 * sd1).tolist()
cmp("Athena pandas rolling.std (ddof=1) upper vs oracle ddof=0", up_a, up_o, tols=(1e-4, 1e-3, 1e-2))
w0 = [u - l for u, l in zip(up_o, lo_o) if isnum(u)]
w1 = [u - l for u, l in zip(up_a, [m - 2 * s for m, s in zip(pd.Series(c5).rolling(20).mean(), sd1)]) if isnum(u)]
print(f"  band width ratio Athena/orchestrator mean = {sum(a/b for a,b in zip(w1,w0))/len(w0):.5f} (theory sqrt(20/19) = {math.sqrt(20/19):.5f})")

# ------------------------------------------------------------------------------------------------------------------ T11 OTT & AlphaTrend
section("T11 OTT(2,1.4) and AlphaTrend(14,1): insight_data.signals vs oracle ports")
for name, rows in (("NIFTY 5m", None), ("HDFCBANK 5m", rows5["HDFCBANK"])):
    rr = r5 if rows is None else rows
    cc = [r[4] for r in rr]
    hh = [r[2] for r in rr]
    ll = [r[3] for r in rr]
    mv, ot = O.ott(cc, 2, 1.4)
    p = IG.ott_series(cc, 2, 1.4)
    cmp(f"{name} OTT mavg", p["mavg"], mv)
    cmp(f"{name} OTT line", p["ott"], ot)
    at = O.alphatrend(hh, ll, cc, 14, 1.0)
    pa = IG.alphatrend_line([[0, h, l, c] for h, l, c in zip(hh, ll, cc)], 14, 1.0)
    cmp(f"{name} AlphaTrend line", [x if x is not None else NAN for x in pa], at)
print("  NOTE: the oracle OTT/AlphaTrend are ports written from the Pine logic; they confirm internal consistency with the public script rules, "
      "NOT numerical agreement with TradingView (no TradingView export available offline). UNVERIFIED against TV.")

# ------------------------------------------------------------------------------------------------------------------ T12 RVOL
section("T12 time-of-day relative volume: scanner.build_rvol_profile / rel_volume vs oracle")
class _D: pass
for s in ("HDFCBANK", "RELIANCE", "ABB"):
    rows = D[s]
    days = sorted({r[0].astimezone(IST).date() for r in rows})
    day = days[-1]
    by_day = {}
    for r in rows:
        by_day.setdefault(r[0].astimezone(IST).date(), []).append((r[0], r[5]))
    prof_o = O.rvol_profile(by_day, day, 10, 5)
    hist_bars = sig_bars([r for r in rows if r[0].astimezone(IST).date() < day], "1m", s)
    prof_p = SS.build_rvol_profile(hist_bars, day, 10, 5)
    mism = 0
    maxrel = 0.0
    for i in range(375):
        a, b = prof_p.avg[i], prof_o[i]
        if (a is None) != (b is None):
            mism += 1
        elif a is not None:
            maxrel = max(maxrel, abs(a - b) / max(abs(b), 1e-9))
    print(f"  {s} {day}: profile definedness mismatches={mism}, max rel diff={maxrel:.2e}, sessions used={prof_p.sessions}")
    # rel volume at several closes today
    today = [r for r in rows if r[0].astimezone(IST).date() == day]
    from signal_engine.config import load_config  # noqa: E402,F401
    for k in (15, 60, 150, 300):
        sub = today[:k]
        cum = sum(r[5] for r in sub)
        last_off = int((sub[-1][0].astimezone(IST) - datetime.combine(day, datetime.min.time(), IST) - timedelta(minutes=9*60+15)).total_seconds() // 60)
        base = prof_o[last_off]
        o_rv = cum / base if base else None
        class _Cfg:  # minimal DayTracker config
            orb_minutes = 15
        tr = SS.DayTracker(_Cfg(), day)
        for b in sig_bars(sub, "1m", s):
            tr.on_1m(b)
        p_rv = SS.rel_volume(prof_p, tr)
        print(f"     after {k} minutes: prod rel_volume={p_rv:.4f} oracle={o_rv:.4f}")
    # Cumulative-volume equality with the bar-by-bar sum
# Equity daily volume ratio check
from orchestrator.ideas.equity import daily_contexts, expected_volume_share  # noqa: E402
vols = [100.0 + (i * 37) % 51 for i in range(60)]
bs = [IS.Bar(datetime(2026, 1, 1, tzinfo=IST) + timedelta(days=i), 10, 11, 9, 10, vols[i]) for i in range(60)]
dc_ = daily_contexts("T", bs)
for i in (25, 59):
    ref_avg = sum(vols[i - 20:i]) / 20
    print(f"  equity daily volume_ratio[{i}] prod={dc_[i].volume_ratio:.6f} oracle={vols[i]/ref_avg:.6f}")
print("  expected_volume_share(15 min, 60 min, 375) =", [round(expected_volume_share(m), 3) for m in (15, 60, 375)], "(power-law 0.7, an assumed curve)")
# empirical share from data
shares = {15: [], 60: [], 180: []}
for s in ("HDFCBANK", "RELIANCE", "ABB"):
    by = {}
    for r in D[s]:
        by.setdefault(r[0].astimezone(IST).date(), []).append(r)
    for d_, rr in by.items():
        tot = sum(r[5] for r in rr)
        if tot <= 0 or len(rr) < 370:
            continue
        for m in shares:
            shares[m].append(sum(r[5] for r in rr[:m]) / tot)
print("  empirical cumulative volume share (mean over sessions x 3 stocks): " + ", ".join(f"{m}min={sum(v)/len(v):.3f}" for m, v in shares.items()) +
      f"  vs power-law curve: 15={expected_volume_share(15):.3f} 60={expected_volume_share(60):.3f} 180={expected_volume_share(180):.3f}")

# ------------------------------------------------------------------------------------------------------------------ T13 PDH/PDL/PDC, ORB
section("T13 PDH/PDL/PDC and opening range vs Kite DAILY candles and oracle")
tot = {"days": 0, "pdh_bad": 0, "pdl_bad": 0, "close_bad": 0}
closegap = []
for s in ("HDFCBANK", "RELIANCE", "ABB", "NIFTY_50"):
    dd = load_hist(f"{s}_day")
    if not dd:
        print("  no daily history for", s)
        continue
    kd = {r[0].astimezone(IST).date(): r for r in dd}
    rows = D[s]
    byday = {}
    for r in rows:
        byday.setdefault(r[0].astimezone(IST).date(), []).append(r)
    bad = [0, 0, 0, 0]
    gaps = []
    for d_, rr in byday.items():
        if d_ not in kd:
            continue
        bad[3] += 1
        k = kd[d_]
        if abs(max(r[2] for r in rr) - k[2]) > 1e-9:
            bad[0] += 1
        if abs(min(r[3] for r in rr) - k[3]) > 1e-9:
            bad[1] += 1
        if abs(rr[-1][4] - k[4]) > 1e-9:
            bad[2] += 1
            gaps.append((rr[-1][4] - k[4]) / k[4] * 100)
    print(f"  {s}: sessions compared={bad[3]}  day-high differs from max(1m high) in {bad[0]}, day-low differs in {bad[1]}, official close differs from last 1m close in {bad[2]}"
          + (f" (mean |gap| {sum(abs(g) for g in gaps)/len(gaps):.4f}%, max {max(abs(g) for g in gaps):.4f}%)" if gaps else ""))
    # scanner.prev_day_levels for the last session
    days = sorted(byday)
    last = days[-1]
    lv = SS.prev_day_levels(sig_bars([r for rr in byday.values() for r in rr], "1m", s), last, expected_prev=days[-2])
    k = kd.get(days[-2])
    if k:
        print(f"     prev_day_levels({last}): pdh={lv['pdh']} pdl={lv['pdl']} close(last 1m)={lv['close']} | Kite daily {days[-2]}: H={k[2]} L={k[3]} C={k[4]}")
# stale-history guard
b_ = sig_bars(D["HDFCBANK"], "1m", "HDFCBANK")
days = sorted({r[0].astimezone(IST).date() for r in D["HDFCBANK"]})
lv = SS.prev_day_levels(b_, days[-1] + timedelta(days=3), expected_prev=days[-1] + timedelta(days=2))
print("  stale guard: expected_prev != stored last session ->", {k: lv[k] for k in ("pdh", "pdl", "stale")})
# ORB
class _C2:
    orb_minutes = 15
for s in ("HDFCBANK", "RELIANCE"):
    rows = D[s]
    day = rows[-1][0].astimezone(IST).date()
    today = [r for r in rows if r[0].astimezone(IST).date() == day]
    tr = SS.DayTracker(_C2(), day)
    for b in sig_bars(today, "1m", s):
        tr.on_1m(b)
    first15 = today[:15]
    print(f"  {s} ORB high/low prod=({tr.orb_high},{tr.orb_low}) oracle=({max(r[2] for r in first15)},{min(r[3] for r in first15)}) formed={tr.orb_formed}")
# orchestrator opening range: first three 5m candles (< 09:15 + 15 min) == first 15 minutes
print("  orchestrator pipeline opening range = candles with open_time < 09:15+15min of 5m bars = 09:15,09:20,09:25 bars = same 15 minutes (code reading).")

# ------------------------------------------------------------------------------------------------------------------ T14 forming candle / duplicates
section("T14 forming-candle and duplicate/missing-bar behaviour (deterministic probes)")
rows = D["HDFCBANK"]
day = rows[-1][0].astimezone(IST).date()
today = [r for r in rows if r[0].astimezone(IST).date() == day]
b1 = sig_bars(today, "1m", "HDFCBANK")
partial = SB.aggregate(b1[:7], "5m", include_partial=False)
print(f"  aggregate(7 minutes, include_partial=False) -> {len(partial)} 5m bars (second bucket 09:20 has 2 of 5 minutes; must be excluded) ")
dup = SB.aggregate(b1[:10] + b1[3:6], "5m")
print(f"  aggregate with duplicated minutes keeps {len(dup)} bars; volumes {[b.v for b in dup]} vs clean {[b.v for b in SB.aggregate(b1[:10], '5m')]}")
gapped = b1[:5] + b1[6:10]    # missing 09:20 minute
g = SB.aggregate(gapped, "5m", include_partial=False)
print(f"  aggregate with one missing minute (09:20) -> {len(g)} bars; second bucket volume {g[1].v if len(g)>1 else None} (bucket treated as complete: its last minute 09:24 present) -> bucket silently built from 4 of 5 minutes")
# Orchestrator: is_closed from wall clock; CandleBuffer cap
from orchestrator.candles import CandleBuffer, parse_zerodha_candles  # noqa: E402
raw = [["2026-10-05T10:00:00+0530", 1, 2, 0.5, 1.5, 10], ["2026-10-05T10:05:00+0530", 1.5, 2, 1, 1.8, 7]]
now = datetime(2026, 10, 5, 10, 8, tzinfo=IST).astimezone(timezone.utc)
pc = parse_zerodha_candles(raw, "5m", 5, now)
print("  parse_zerodha_candles at 10:08: is_closed =", [c.is_closed for c in pc], "(10:05 bar still forming)")
buf = CandleBuffer()
print("  CandleBuffer.MAX_SIZE =", CandleBuffer.MAX_SIZE)
print("\nDONE")
