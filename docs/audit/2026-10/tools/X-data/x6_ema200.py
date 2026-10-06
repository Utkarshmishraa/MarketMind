"""X: re-derive C-001. NIFTY 50 1m (minute_history) -> 5m buckets (09:15 anchored). Compare
 (a) live: ema(last 300 closed 5m bars, 200) with SMA seed on the window's first 200 (indicators.ema / pipeline.py latest_closed(5m,300))
 (b) continuous EMA200 seeded once at the start of the file (Jul 1).
Report |diff| stats and the share of bars where close>EMA200 differs. Also the analytic seed weight."""
import json, statistics as st
D = "/opt/marketmind/mia/replay_lab/data/minute_history/minute/NIFTY_50.json"
c = json.load(open(D))["candles"]
b5 = {}
for r in c:
    ts = r[0]; m = int(ts[14:16]); key = ts[:14] + f"{m//5*5:02d}"
    if key not in b5: b5[key] = [r[1], r[2], r[3], r[4]]
    else:
        x = b5[key]; x[1] = max(x[1], r[2]); x[2] = min(x[2], r[3]); x[3] = r[4]
keys = sorted(b5); closes = [b5[k][3] for k in keys]
P = 200; a = 2 / (P + 1)
def ema_win(xs):
    cur = sum(xs[:P]) / P
    for p in xs[P:]: cur = a * p + (1 - a) * cur
    return cur
cont = [None] * len(closes); cur = sum(closes[:P]) / P
for i in range(P, len(closes)):
    cur = a * closes[i] + (1 - a) * cur; cont[i] = cur
diffs = []; flips = 0; n = 0; per_day = {}
for i in range(1000, len(closes)):   # continuous EMA well past its own seed (800 bars burn-in)
    w = ema_win(closes[i - 299:i + 1])
    d = w - cont[i]; diffs.append(abs(d)); n += 1
    f = (closes[i] > w) != (closes[i] > cont[i]); flips += f
ad = sorted(diffs)
print("bars compared", n, "from", keys[1000], "to", keys[-1])
print("seed weight after 100 steps (1-a)^100 =", round((1 - a) ** 100, 4))
print("|live300 - continuous| points: median", round(st.median(ad), 2), "p95", round(ad[int(.95 * n)], 2), "max", round(ad[-1], 2))
print("close>EMA200 disagreement:", flips, "of", n, f"= {flips/n*100:.2f}%")
