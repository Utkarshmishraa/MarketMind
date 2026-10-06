"""G2: the backtest gate's daily regime (replay_lab/selection/regime.py trend()+vix_state()) vs independent reference,
over 10 years of NIFTY daily. Persistence, flicker, lag, agreement, forward value."""
import sys, datetime as dt, json, collections
import numpy as np, yaml
from common import *
from orchestrator.ideas.series import Bar
from replay_lab.selection import regime as R
CFG = yaml.safe_load(open(os.path.join(H, "../../../../../mia/config/selection.yaml")))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ks, a = daily()
bars = [Bar(dt.datetime(k.year, k.month, k.day, tzinfo=IST), *map(float, r), 0.0) for k, r in zip(ks, a)]
vk, va = daily("vix_day")
vix = [Bar(dt.datetime(k.year, k.month, k.day, tzinfo=IST), *map(float, r), 0.0) for k, r in zip(vk, va)]
n = len(bars)
close = a[:, 3]
sysl, adxv, slope = [], [], []
for i in range(n):
    s = R.trend(bars[:i], CFG) if i else {"trend": "UNAVAILABLE", "adx": None, "ema_slope_atr": None}
    sysl.append(s["trend"]); adxv.append(s["adx"]); slope.append(s["ema_slope_atr"])
vsl = []
for i in range(n):
    v = R.vix_state(vix, ks[i], CFG); vsl.append(v["vix_status"])
sysl = np.array(sysl); vsl = np.array(vsl)
def dist(x):
    c = collections.Counter(x); t = sum(c.values()); return {k: f"{v} ({100*v/t:.1f}%)" for k, v in c.most_common()}
print("N sessions", n, ks[0], ks[-1])
print("SYSTEM trend dist:", dist(sysl))
print("SYSTEM vix dist:", dist(vsl))
def runs(lbl):
    r = []; cur = lbl[0]; ln = 1
    for x in lbl[1:]:
        if x == cur: ln += 1
        else: r.append((cur, ln)); cur, ln = x, 1
    r.append((cur, ln)); return r
def flick(lbl, name):
    valid = [x for x in lbl if x != "UNAVAILABLE"]
    r = runs(valid); L = np.array([x[1] for x in r])
    print(f"{name}: changes={len(r)-1} per100={100*(len(r)-1)/len(valid):.2f} median_run={np.median(L):.0f} mean_run={L.mean():.1f} runs<=2={100*(L<=2).mean():.0f}% runs<=5={100*(L<=5).mean():.0f}% (run count {len(L)})")
    bad = sum(1 for i in range(1, len(r)-1) if r[i][1] <= 3 and r[i-1][0] == r[i+1][0]); print("   A-B-A whipsaw flips (middle run<=3):", bad)
    return r
rt = flick(sysl, "gate trend")
rv = flick(vsl, "gate vix_status")
comb = np.array([f"{x}|{y}" for x, y in zip(sysl, vsl)])
print("combined dist:", dist(comb))
yr = np.array([k.year for k in ks])
for y in sorted(set(yr)):
    m = (yr == y); print(y, dist(sysl[m]))
def sma(x, n):
    o = np.full(len(x), np.nan); c = np.cumsum(np.insert(x, 0, 0)); o[n-1:] = (c[n:] - c[:-n]) / n; return o
sma50 = sma(close, 50)
ret = np.diff(np.log(close), prepend=np.nan)
def rv20(i): return np.nanstd(ret[i-19:i+1], ddof=1) * np.sqrt(252) if i >= 20 else np.nan
rvol = np.array([rv20(i) for i in range(n)])
def er(i, w=20):
    if i < w: return np.nan
    return abs(close[i] - close[i-w]) / np.abs(np.diff(close[i-w:i+1])).sum()
ER = np.array([er(i) for i in range(n)])
ref = []
for i in range(n):
    j = i - 1
    if j < 60 or np.isnan(sma50[j]): ref.append("UNAVAILABLE"); continue
    r20 = close[j] / close[j-20] - 1
    if ER[j] >= 0.25 and ((close[j] > sma50[j] and r20 > 0) or (close[j] < sma50[j] and r20 < 0)):
        ref.append("TREND_UP" if r20 > 0 else "TREND_DOWN")
    else: ref.append("RANGE")
ref = np.array(ref)
print("REFERENCE trend dist:", dist(ref)); rr = flick(ref, "reference trend")
rvref = []
for i in range(n):
    j = i - 1
    if j < 272: rvref.append("UNAVAILABLE"); continue
    w = rvol[j-251:j+1]; p = (w < rvol[j]).mean(); rvref.append("HIGH_VOL" if p >= 0.8 else "NORMAL_VOL")
rvref = np.array(rvref)
def agree(x, y, name):
    m = (x != "UNAVAILABLE") & (y != "UNAVAILABLE"); xs, ys = x[m], y[m]
    po = (xs == ys).mean(); labs = sorted(set(xs) | set(ys))
    pe = sum((xs == l).mean() * (ys == l).mean() for l in labs); kap = (po - pe) / (1 - pe)
    print(f"AGREE {name}: n={m.sum()} raw={po:.3f} cohen_kappa={kap:.3f}")
    ct = collections.Counter(zip(xs, ys))
    for (p, q), c in sorted(ct.items()): print(f"    sys={p:10s} ref={q:10s} {c}")
agree(sysl, ref, "trend gate vs ER/SMA ref")
agree(vsl, rvref, "vol gate(VIX pct>=.8) vs realised-vol pct>=.8")
oc = np.log(a[:, 3] / a[:, 0])
cc = ret
print("\n== session i return by label known before open ==")
def tab(lbl, y, name):
    for l in sorted(set(lbl)):
        m = lbl == l; v = y[m]; v = v[~np.isnan(v)]
        if len(v) < 3: continue
        mu, lo, hi = cluster_ci(v, np.arange(len(v)) // 20)
        print(f"  {name} {l:11s} n={len(v):5d} mean={1e4*mu:7.2f}bp  CI[{1e4*lo:7.2f},{1e4*hi:7.2f}] hit_up={100*(v>0).mean():.1f}%  abs_mean={1e4*np.abs(v).mean():.1f}bp")
tab(sysl, oc, "gate o->c"); tab(ref, oc, "ref  o->c")
tab(sysl, cc, "gate c->c"); tab(ref, cc, "ref  c->c")
print("\n== session range (H-L)/O in bp by vol state (value of the volatility dimension) ==")
rng = (a[:, 1] - a[:, 2]) / a[:, 0]
tab(vsl, rng, "gate vix"); tab(rvref, rng, "ref rv ")
prev_rng = np.append(np.nan, rng[:-1]); v_ok = ~np.isnan(prev_rng)
print("corr(range_t, prev_range)=%.3f" % np.corrcoef(rng[v_ok], prev_rng[v_ok])[0, 1])
vixlev = np.array([R.vix_state(vix, k, CFG)["vix_level"] or np.nan for k in ks])
ok = ~np.isnan(vixlev); print("corr(range_t, VIX_{t-1})=%.3f" % np.corrcoef(rng[ok], vixlev[ok])[0, 1])
def zigzag(c, th):
    piv = []; hi = lo = 0; d = 0
    for i in range(1, len(c)):
        if d >= 0 and c[i] > c[hi]: hi = i
        if d <= 0 and c[i] < c[lo]: lo = i
        if d >= 0 and c[i] < c[hi] * (1 - th):
            piv.append((hi, "TOP")); d = -1; lo = i
        elif d <= 0 and c[i] > c[lo] * (1 + th):
            piv.append((lo, "BOTTOM")); d = 1; hi = i
    return piv
for th in (0.05, 0.08):
    piv = zigzag(close, th); lagS, lagR = [], []
    for p, kind in piv:
        want = "TREND_UP" if kind == "BOTTOM" else "TREND_DOWN"
        for lab, store in ((sysl, lagS), (ref, lagR)):
            f = [i for i in range(p, min(p + 120, n)) if lab[i] == want]
            store.append(f[0] - p if f else np.nan)
    ls, lr = np.array(lagS), np.array(lagR)
    print(f"turning points (zigzag {th*100:.0f}%): {len(piv)}; gate lag to matching TREND label: median={np.nanmedian(ls):.0f} sessions, never within 120 sess={np.isnan(ls).mean()*100:.0f}% | ref median={np.nanmedian(lr):.0f}, never={np.isnan(lr).mean()*100:.0f}%")
    mv = []
    for (p, kind), l in zip(piv, ls):
        if not np.isnan(l):
            q = int(p + l); mv.append((close[q] / close[p] - 1) * (1 if kind == "BOTTOM" else -1))
    nxt = [piv[i+1][0] - piv[i][0] for i in range(len(piv)-1)]
    print(f"   price already moved at gate label flip (median) = {100*np.median(mv):.1f}%; median swing duration {np.median(nxt):.0f} sessions")
fw20 = np.full(n, np.nan); fw20[:-20] = close[20:] / close[:-20] - 1
print("\n== forward 20-session return by label (overlapping; 20-session blocks as clusters) ==")
tab(sysl, fw20, "gate f20"); tab(ref, fw20, "ref  f20")
import pickle
pickle.dump({"ks": ks, "sys": sysl, "vix": vsl, "ref": ref, "rvref": rvref}, open(os.path.join(DATA, "g2_labels.pkl"), "wb"))
