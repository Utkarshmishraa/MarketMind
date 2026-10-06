"""G1: reconstruct the Orchestrator LIVE intraday regime (production indicators.compute_snapshot + regime.classify_regime,
imported read-only) for every closed NIFTY 5m and 15m bar since START, with the live conditions:
  * window = last 300 closed bars (CandleBuffer.MAX_SIZE / latest_closed(...,300)) -> sliding-window EMA200 (C-001)
  * VWAP = None (index volume 0, A-001/C-002): session candles passed with real data volume=0
  * breadth = NEUTRAL (historic NIFTY-50 constituent snapshots are not available): contributes 0
Also stores the 'continuous' EMA200 (streaming from the start of the whole history) for the C-001 dependence test.
Output: _data/g1_{5m,15m}.pkl  (arrays per bar).  Usage: python g1_live_regime.py [START=2024-01-01]
"""
import sys, pickle, datetime as dt, time
import numpy as np
from common import *
from orchestrator.candles import Candle
from orchestrator.indicators import compute_snapshot
from orchestrator.regime import classify_regime

START = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date(2024, 1, 1)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
day, hm, ohlc = bars5()

def resample15(day, hm, a):
    out_d, out_h, out_a = [], [], []
    i, n = 0, len(day)
    while i < n:
        j = i
        k = (hm[i] - 555) // 15
        while j + 1 < n and day[j + 1] == day[i] and (hm[j + 1] - 555) // 15 == k: j += 1
        out_d.append(day[i]); out_h.append(555 + 15 * k)
        out_a.append([a[i, 0], a[i:j + 1, 1].max(), a[i:j + 1, 2].min(), a[j, 3]]); i = j + 1
    return np.array(out_d), np.array(out_h), np.array(out_a)

def cont_ema(c, p):
    out = np.full(len(c), np.nan); k = 2 / (p + 1); e = c[:p].mean(); out[p - 1] = e
    for i in range(p, len(c)): e = k * c[i] + (1 - k) * e; out[i] = e
    return out

def run(day, hm, a, minutes, label):
    n = len(day)
    ct = cont_ema(a[:, 3], 200)
    candles = []
    for i in range(n):
        o = dt.datetime(day[i].year, day[i].month, day[i].day, hm[i] // 60, hm[i] % 60, tzinfo=IST).astimezone(dt.timezone.utc)
        candles.append(Candle(o, o + dt.timedelta(minutes=minutes), a[i, 0], a[i, 1], a[i, 2], a[i, 3], 0, True, label))
    res = {k: [] for k in ("i", "day", "hm", "close", "regime", "conf", "score", "vol", "ema_al", "st", "rsi_zone", "ema200", "ema200_cont", "atr_pct", "regime_cont", "score_cont", "st_cross")}
    t0 = time.time()
    first = next(i for i in range(n) if day[i] >= START)
    for i in range(max(first, 5), n):
        w = candles[max(0, i - 299): i + 1]
        sess = [c for c in w if (c.open_time.astimezone(IST).date() == day[i])]
        s = compute_snapshot(w, "NIFTY", session_candles=sess)
        kw = dict(close=s.close, ema_20=s.ema_20, ema_44=s.ema_44, supertrend_direction=s.supertrend_direction,
                  supertrend_crossover=s.supertrend_crossover, rsi=s.rsi, vwap=s.vwap, atr=s.atr, atr_pct=s.atr_pct, breadth_signal="NEUTRAL")
        r = classify_regime(ema_200=s.ema_200, **kw)
        rc = classify_regime(ema_200=ct[i] if not np.isnan(ct[i]) else None, **kw)
        for k, v in (("i", i), ("day", day[i]), ("hm", hm[i]), ("close", a[i, 3]), ("regime", r.regime.value), ("conf", r.confidence),
                     ("score", r.trend_score), ("vol", r.volatility_category), ("ema_al", r.ema_alignment), ("st", r.supertrend_signal),
                     ("rsi_zone", r.rsi_zone), ("ema200", s.ema_200), ("ema200_cont", ct[i]), ("atr_pct", s.atr_pct),
                     ("regime_cont", rc.regime.value), ("score_cont", rc.trend_score), ("st_cross", s.supertrend_crossover)):
            res[k].append(v)
        if (i - first) % 5000 == 0: print(label, i - first, "of", n - first, f"{time.time()-t0:.0f}s", flush=True)
    return {k: np.array(v, dtype=object if k in ("regime", "conf", "vol", "ema_al", "st", "rsi_zone", "regime_cont", "day") else float) for k, v in res.items()}

if __name__ == "__main__":
    r5 = run(day, hm, ohlc, 5, "5m"); pickle.dump(r5, open(os.path.join(DATA, "g1_5m.pkl"), "wb"))
    d15, h15, a15 = resample15(day, hm, ohlc)
    r15 = run(d15, h15, a15, 15, "15m"); pickle.dump(r15, open(os.path.join(DATA, "g1_15m.pkl"), "wb"))
    print("done")
