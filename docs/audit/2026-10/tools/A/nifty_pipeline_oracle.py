"""Agent A oracle on cached Kite NIFTY 50 minute bars (read-only).
1) Is index volume zero (=> orchestrator VWAP None)?  2) 5m/15m ATR% distribution vs regime.py bands 0.3/0.8/1.5.
3) Independent re-implementation of the pipeline's core trend score WITHOUT VWAP/breadth (unavailable) and
   forward 30-min NIFTY return conditional on the score sign: does the score carry directional information?
Usage: python nifty_pipeline_oracle.py <path to NIFTY_50.json>
"""
import json, sys, math, statistics as st
from collections import defaultdict

path = sys.argv[1]
d = json.load(open(path))
c = d["candles"]
print("bars", len(c), d["from"], d["to"], "nonzero-volume bars:", sum(1 for x in c if x[5]), "of", len(c))

def resample(c, m):
    out, cur, key = [], None, None
    for t, o, h, l, cl, v in c:
        day, hh, mm = t[:10], int(t[11:13]), int(t[14:16])
        mins = (hh * 60 + mm - 555) // m
        k = (day, mins)
        if k != key:
            if cur: out.append(cur)
            cur, key = [t, o, h, l, cl], k
        else:
            cur[2] = max(cur[2], h); cur[3] = min(cur[3], l); cur[4] = cl
    if cur: out.append(cur)
    return out

def wilder_atr(b, n=14):
    tr = [b[0][2] - b[0][3]] + [max(x[2] - x[3], abs(x[2] - p[4]), abs(x[3] - p[4])) for p, x in zip(b, b[1:])]
    a = [None] * len(b); s = sum(tr[:n]) / n; a[n - 1] = s
    for i in range(n, len(b)):
        s = (s * (n - 1) + tr[i]) / n; a[i] = s
    return a

def ema(vals, n):
    out = [None] * len(vals); k = 2 / (n + 1)
    if len(vals) < n: return out
    e = sum(vals[:n]) / n; out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1 - k); out[i] = e
    return out

def rsi(vals, n=14):
    out = [None] * len(vals); g = l = 0.0
    for i in range(1, n + 1):
        ch = vals[i] - vals[i - 1]; g += max(ch, 0); l += max(-ch, 0)
    g /= n; l /= n; out[n] = 100 - 100 / (1 + g / l) if l else 100
    for i in range(n + 1, len(vals)):
        ch = vals[i] - vals[i - 1]
        g = (g * (n - 1) + max(ch, 0)) / n; l = (l * (n - 1) + max(-ch, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l else 100
    return out

for m in (5, 15):
    b = resample(c, m)
    a = wilder_atr(b)
    pct = [100 * x / bb[4] for x, bb in zip(a, b) if x]
    q = st.quantiles(pct, n=100)
    print(f"{m}m ATR14 % of close: p1 {q[0]:.3f} p50 {q[49]:.3f} p99 {q[98]:.3f} max {max(pct):.3f}; "
          f"share < 0.3 (LOW): {sum(p < 0.3 for p in pct)/len(pct):.3f}; share >= 0.8 (HIGH+): {sum(p >= 0.8 for p in pct)/len(pct):.4f}")

# 3) core-score forward-return test on 5m bars (score = EMA alignment(+-1) + RSI zone(+-1); signals only on agreement)
b = resample(c, 5)
cl = [x[4] for x in b]
e20, e44, e200, r = ema(cl, 20), ema(cl, 44), ema(cl, 200), rsi(cl)
H = 6  # 6 bars = 30 minutes forward
res = defaultdict(list)
for i in range(200, len(b) - H):
    if b[i][0][:10] != b[i + H][0][:10]:
        continue  # same session only
    ema_s = 1 if e20[i] > e44[i] > e200[i] else (-1 if e20[i] < e44[i] < e200[i] else 0)
    rz = 1 if 55 <= r[i] <= 70 else (-1 if 30 <= r[i] < 45 else 0)
    fwd = 1e4 * (cl[i + H] / cl[i] - 1)  # bp
    if ema_s == 1 and rz == 1: res["CE"].append(fwd)
    elif ema_s == -1 and rz == -1: res["PE"].append(-fwd)
    res["ALL"].append(abs(fwd))
for k in ("CE", "PE"):
    v = res[k]
    if len(v) > 2:
        mu, sd = st.mean(v), st.stdev(v)
        print(f"{k}: n={len(v)} (overlapping bars) mean signed 30m fwd {mu:+.2f} bp sd {sd:.1f} naive t {mu/(sd/math.sqrt(len(v))):+.2f}; "
              f"hit {sum(x>0 for x in v)/len(v):.3f}")
print(f"mean |30m move| all bars {st.mean(res['ALL']):.1f} bp (NIFTY index; ATM option delta ~0.5 converts to ~half in index pts)")
sess = sorted({x[0][:10] for x in b})
print("sessions", len(sess), sess[0], sess[-1])
