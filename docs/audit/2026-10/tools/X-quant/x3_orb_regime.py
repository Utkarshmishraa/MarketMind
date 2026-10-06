"""X-quant cross-exam tool 3 (own code, no production imports; reads Agent G's read-only export
tools/G/_data/nifty_5m.json, Kite NIFTY 50 5-minute bars 2016-10..2026-10).
Independent re-derivation of G-004's NIFTY ORB baseline (+0.089 R gross) and a SIDE-CONTROLLED test of
whether trend alignment helps or hurts (G's aligned-vs-against is confounded with long/short).
ORB: OR = 09:15-09:45 (bars stamped 09:15..09:40); first 5m close after 09:45 beyond OR -> entry at that close,
stop = other side of OR (stop-first on touch, fill at stop), else exit at the last bar <= 15:25 close.
Trend (own, causal): daily closes built from the 5m file (last bar per day), EMA20 vs EMA50 of PREVIOUS day,
plus 20-day return sign of previous day. Costs: NIFTY futures, round trip in bp (parameter sweep).
"""
import json, os, collections
import numpy as np
H = os.path.dirname(os.path.abspath(__file__))
rows = json.load(open(os.path.join(H, "..", "G", "_data", "nifty_5m.json")))
days = collections.OrderedDict()
for r in rows:
    d = r[0][:10]; hm = int(r[0][11:13]) * 60 + int(r[0][14:16])
    days.setdefault(d, []).append((hm, float(r[1]), float(r[2]), float(r[3]), float(r[4])))
D = sorted(days)
close = np.array([sorted(days[d])[-1][4] for d in D])
def ema(x, n):
    a = 2 / (n + 1); out = np.empty_like(x); out[0] = x[0]
    for i in range(1, len(x)): out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out
e20, e50 = ema(close, 20), ema(close, 50)
trades = []
for i, d in enumerate(D):
    if i < 60: continue
    b = sorted(days[d])
    orb = [x for x in b if x[0] < 585]
    if len(orb) < 6: continue
    orh = max(x[2] for x in orb); orl = min(x[3] for x in orb); w = orh - orl
    if w <= 0: continue
    rest = [x for x in b if 585 <= x[0] <= 925]
    side = 0; k0 = None
    for k, x in enumerate(rest):
        if x[4] > orh: side, k0 = 1, k; break
        if x[4] < orl: side, k0 = -1, k; break
    if not side: continue
    entry = rest[k0][4]; stop = orl if side == 1 else orh; ex = rest[-1][4]
    for x in rest[k0 + 1:]:
        if side == 1 and x[3] <= stop: ex = stop; break
        if side == -1 and x[2] >= stop: ex = stop; break
    pnl = side * (ex - entry); risk = abs(entry - stop)
    up = e20[i - 1] > e50[i - 1]; mom = close[i - 1] > close[i - 21]
    trades.append(dict(d=d, y=d[:4], side=side, R=pnl / risk, bp=pnl / entry * 1e4, riskbp=risk / entry * 1e4,
                       aligned=(side == 1) == up, mom_aligned=(side == 1) == mom))

def ci(v, n=4000, seed=11):
    v = np.asarray(v); rng = np.random.default_rng(seed)
    m = [v[rng.integers(0, len(v), len(v))].mean() for _ in range(n)]  # one trade per session -> session bootstrap
    return v.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5)

def show(name, ts):
    if not ts: print(f"{name:40s} n=0"); return
    m, l, h = ci([t["R"] for t in ts]); mb, lb, hb = ci([t["bp"] for t in ts])
    print(f"{name:40s} n={len(ts):5d} meanR={m:+.3f} [{l:+.3f},{h:+.3f}] mean_bp={mb:+.2f} [{lb:+.2f},{hb:+.2f}] risk_bp~{np.mean([t['riskbp'] for t in ts]):.0f}")

print(f"sessions {len(D)}, trades {len(trades)}")
show("ALL", trades)
for s, nm in ((1, "long"), (-1, "short")): show(nm, [t for t in trades if t["side"] == s])
print("-- alignment (own EMA20>EMA50 previous day), side-controlled")
for s, nm in ((1, "long"), (-1, "short")):
    show(f"{nm} aligned", [t for t in trades if t["side"] == s and t["aligned"]])
    show(f"{nm} against", [t for t in trades if t["side"] == s and not t["aligned"]])
def diff(a, b, key="R", n=4000, seed=13):
    a = np.array([t[key] for t in a]); b = np.array([t[key] for t in b]); rng = np.random.default_rng(seed)
    m = [a[rng.integers(0, len(a), len(a))].mean() - b[rng.integers(0, len(b), len(b))].mean() for _ in range(n)]
    return a.mean() - b.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5)
al = [t for t in trades if t["aligned"]]; ag = [t for t in trades if not t["aligned"]]
print("pooled aligned - against: %+.3f [%+.3f,%+.3f]" % diff(al, ag))
# side-balanced: average of within-side differences
dl = diff([t for t in al if t["side"] == 1], [t for t in ag if t["side"] == 1])
ds = diff([t for t in al if t["side"] == -1], [t for t in ag if t["side"] == -1])
print("within long  aligned - against: %+.3f [%+.3f,%+.3f]" % dl)
print("within short aligned - against: %+.3f [%+.3f,%+.3f]" % ds)
print("side-balanced mean difference: %+.3f" % (0.5 * (dl[0] + ds[0])))
print("-- 20-day momentum alignment, side-controlled")
for s, nm in ((1, "long"), (-1, "short")):
    a = [t for t in trades if t["side"] == s and t["mom_aligned"]]; b = [t for t in trades if t["side"] == s and not t["mom_aligned"]]
    print(f"within {nm} mom-aligned - against: %+.3f [%+.3f,%+.3f] (n {len(a)}/{len(b)})" % diff(a, b))
print("-- by year (meanR)")
yr = collections.defaultdict(list)
for t in trades: yr[t["y"]].append(t["R"])
print(" ".join(f"{y}:{np.mean(v):+.3f}" for y, v in sorted(yr.items())), "| positive years", sum(np.mean(v) > 0 for v in yr.values()), "of", len(yr))
print("-- after futures costs (round trip bp; NIFTY futures: STT 2bp sell + exchange/stamp/GST/brokerage ~0.5bp + spread/slippage)")
for c in (1.0, 2.0, 2.5, 3.0, 4.0):
    m, l, h = ci([t["bp"] - c for t in trades]); print(f"  cost {c:.1f} bp: net {m:+.2f} bp [{l:+.2f},{h:+.2f}]  net R {np.mean([t['R'] - c / t['riskbp'] for t in trades]):+.3f}")
