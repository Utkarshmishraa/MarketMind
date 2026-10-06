"""G4b: does the LIVE intraday regime label at the moment of an opening-range breakout (same ORB rule as g4) separate outcomes?
Labels from g1_5m.pkl (2022-01..2026-10, live-faithful, VWAP None / breadth NEUTRAL)."""
import pickle, collections
import numpy as np
from common import *
r = pickle.load(open(os.path.join(DATA, "g1_5m.pkl"), "rb"))
lab = {(d, int(h)): (g, c, s) for d, h, g, c, s in zip(r["day"], r["hm"], r["regime"], r["conf"], r["score"])}
day, hm, a = bars5(); rows = []
for d in sorted(set(day)):
    if d < dt.date(2022, 1, 4): continue
    m = np.where(day == d)[0]
    if len(m) < 70 or hm[m[0]] != 555: continue
    bh, bl, bc = a[m, 1], a[m, 2], a[m, 3]; t = hm[m]; orm = t < 585
    orh, orl = bh[orm].max(), bl[orm].min(); w = orh - orl
    if w <= 0: continue
    side = 0
    for j in np.where(~orm)[0]:
        if bc[j] > orh: side, entry = 1, bc[j]; break
        if bc[j] < orl: side, entry = -1, bc[j]; break
    if not side: continue
    stop = orl if side == 1 else orh; ex = bc[-1]
    for k in range(j + 1, len(m)):
        if side == 1 and bl[k] <= stop: ex = stop; break
        if side == -1 and bh[k] >= stop: ex = stop; break
    g = lab.get((d, int(t[j])))
    if g: rows.append((d, side, side * (ex - entry) / w, g[0], g[1], g[2]))
print("ORB trades with a label at entry:", len(rows))
def sgn(l): return 1 if l in ("TRENDING_BULLISH", "BREAKOUT_FORMING", "BREAKOUT") else -1 if l in ("TRENDING_BEARISH", "BREAKDOWN_FORMING", "BREAKDOWN") else 0
def blk(name, f):
    x = [(q[0].toordinal(), q[2]) for q in rows if f(q)]
    if len(x) < 10: print(name, len(x)); return
    mu, lo, hi = cluster_ci([v for _, v in x], [c for c, _ in x]); print(f"{name:42s} n={len(x):4d} meanR={mu:6.3f} CI[{lo:6.3f},{hi:6.3f}]")
blk("ALL", lambda q: True)
blk("label ALIGNED with breakout side", lambda q: sgn(q[3]) == q[1])
blk("label AGAINST breakout side", lambda q: sgn(q[3]) == -q[1])
blk("label NEUTRAL (RANGE/LOWVOL/UNCERTAIN)", lambda q: sgn(q[3]) == 0)
blk("aligned & STRONG", lambda q: sgn(q[3]) == q[1] and q[4] == "STRONG")
blk("aligned & MODERATE", lambda q: sgn(q[3]) == q[1] and q[4] == "MODERATE")
for l in ("TRENDING_BULLISH", "TRENDING_BEARISH", "BREAKOUT_FORMING", "BREAKDOWN_FORMING", "LOW_VOLATILITY", "UNCERTAIN"): blk("label=" + l, lambda q, l=l: q[3] == l)
