"""G3: analysis of the reconstructed LIVE intraday regime (g1 output): distribution, flicker/persistence, dependence on the
broken inputs, agreement with an independent reference, forward value, lag at turning points."""
import pickle, collections, sys
import numpy as np
from common import *

TF = sys.argv[1] if len(sys.argv) > 1 else "5m"
r = pickle.load(open(os.path.join(DATA, f"g1_{TF}.pkl"), "rb"))
n = len(r["i"]); day = r["day"]; hmv = r["hm"]; close = r["close"]; reg = r["regime"]
per_sess = 75 if TF == "5m" else 25
print(f"=== timeframe {TF}: bars={n} sessions={len(set(day))} {min(day)}..{max(day)}")
def dist(x):
    c = collections.Counter(x); t = sum(c.values()); return {k: f"{v} ({100*v/t:.1f}%)" for k, v in c.most_common()}
print("regime dist:", dist(reg)); print("volatility_category dist:", dist(r["vol"])); print("confidence dist (all bars):", dist(r["conf"]))
print("trend_score dist:", dict(sorted(collections.Counter(r["score"].astype(int)).items())))
print("supertrend crossover bars:", int(np.nansum(r["st_cross"])), f"({100*np.nanmean(r['st_cross']):.2f}% of bars) -> each forces UNCERTAIN for 1 bar")
# ---- flicker / persistence (within the live label stream)
def runs(lbl, sess):
    out = []; cur = lbl[0]; ln = 1
    for i in range(1, len(lbl)):
        if lbl[i] == cur and sess[i] == sess[i - 1]: ln += 1
        else: out.append((cur, ln)); cur, ln = lbl[i], 1
    out.append((cur, ln)); return out
rr = runs(list(reg), list(day)); L = np.array([x[1] for x in rr])
chg = sum(1 for i in range(1, n) if reg[i] != reg[i - 1] and day[i] == day[i - 1]); ns = len(set(day))
print(f"label changes WITHIN sessions: {chg} = {chg/ns:.1f} per session ({chg/(n-ns)*100:.1f}% of consecutive bar pairs)")
print(f"run length bars: median={np.median(L):.0f} mean={L.mean():.1f} share of runs of 1 bar={100*(L==1).mean():.1f}% <=2={100*(L<=2).mean():.1f}% <=3={100*(L<=3).mean():.1f}%")
byl = collections.defaultdict(list)
for lb, ln in rr: byl[lb].append(ln)
for lb, v in sorted(byl.items(), key=lambda x: -len(x[1])): print(f"   {lb:18s} runs={len(v):6d} median={np.median(v):.0f} mean={np.mean(v):.1f} 1-bar={100*(np.array(v)==1).mean():.0f}%")
# directional flips (bull <-> bear without passing a long neutral): count sign reversals within a session
def sgn(l): return 1 if l in ("TRENDING_BULLISH", "BREAKOUT_FORMING", "BREAKOUT") else -1 if l in ("TRENDING_BEARISH", "BREAKDOWN_FORMING", "BREAKDOWN") else 0
S = np.array([sgn(l) for l in reg])
rev = 0; last = 0
for i in range(n):
    if i and day[i] != day[i - 1]: last = 0
    if S[i] != 0:
        if last != 0 and S[i] == -last: rev += 1
        last = S[i]
print(f"direction reversals (bull<->bear, skipping neutral bars) within a session: {rev} = {rev/ns:.2f} per session")
sess_changes = []
for d in sorted(set(day)):
    m = day == d; idx = np.where(m)[0]; sess_changes.append(sum(1 for i in idx[1:] if reg[i] != reg[i - 1]))
sc = np.array(sess_changes); print(f"per-session label changes: median={np.median(sc):.0f} p90={np.percentile(sc,90):.0f} max={sc.max()}  sessions with >=10 changes={100*(sc>=10).mean():.0f}%")
# ---- dependence on broken inputs
c1 = (reg != r["regime_cont"]).mean(); print(f"\n[C-001] label differs between live sliding-300 EMA200 and a continuous EMA200: {100*c1:.2f}% of bars; score differs {100*(r['score']!=r['score_cont']).mean():.2f}%")
d_sgn = (np.sign(close - r["ema200"]) != np.sign(close - r["ema200_cont"]))
print(f"        close>EMA200 side differs on {100*np.nanmean(d_sgn):.2f}% of bars; |ema200 - cont| median={np.nanmedian(np.abs(r['ema200']-r['ema200_cont'])):.1f} p95={np.nanpercentile(np.abs(r['ema200']-r['ema200_cont']),95):.1f} NIFTY pts")
ch = reg != r["regime_cont"]; print("        changed-label transitions:", dict(collections.Counter(zip(reg[ch], r["regime_cont"][ch])).most_common(6)))
sc_ = r["score"]
for k in (1, 2):
    # missing factors (VWAP +-1, breadth +-1) could move score by up to +-k: label would change if crossing thresholds (>=3, 2, -2, <=-3)
    def lab_of(s): return 3 if s >= 3 else 2 if s == 2 else -2 if s == -2 else -3 if s <= -3 else 0
    base = np.array([lab_of(s) for s in sc_]); frag = np.zeros(n, bool)
    for dlt in range(-k, k + 1): frag |= np.array([lab_of(s + dlt) for s in sc_]) != base
    print(f"[A-001/C-002] share of bars whose trend class could change if the two missing factors (VWAP, breadth) moved the score by +-{k}: {100*frag.mean():.1f}%")
print("        score range reachable without VWAP/breadth: [-4,+4]; STRONG needs |score|>=4: share of bars at |score|>=4: %.2f%%" % (100 * (np.abs(sc_) >= 4).mean()))
# ---- independent reference (intraday): efficiency ratio of last W bars + slope sign; rv expansion
W = 24 if TF == "5m" else 12
cl_all = None
ret = np.diff(np.log(close), prepend=np.nan)
ER = np.full(n, np.nan); SL = np.full(n, np.nan)
for i in range(W, n):
    if day[i - W] != day[i]:  # allow crossing the overnight gap for the first bars? use only same-session window; need >=W bars in session
        continue
    seg = close[i - W:i + 1]; d = np.abs(np.diff(seg)).sum()
    ER[i] = abs(seg[-1] - seg[0]) / d if d > 0 else 0.0; SL[i] = seg[-1] - seg[0]
ref = np.array(["NA"] * n, dtype=object)
ok = ~np.isnan(ER)
ref[ok & (ER >= 0.30) & (SL > 0)] = "UP"; ref[ok & (ER >= 0.30) & (SL < 0)] = "DOWN"; ref[ok & (ER < 0.30)] = "RANGE"
print(f"\nreference classifier (window {W} bars same-session; trend if efficiency ratio>=0.30): dist {dist(ref)}")
syst = np.array(["UP" if s > 0 else "DOWN" if s < 0 else "NONTREND" for s in S], dtype=object)
m = ref != "NA"
rc = np.array(["TREND" if x in ("UP", "DOWN") else "RANGE" for x in ref[m]]); sc2 = np.array(["TREND" if x in ("UP", "DOWN") else "RANGE" for x in syst[m]])
po = (rc == sc2).mean(); pe = sum((rc == l).mean() * (sc2 == l).mean() for l in ("TREND", "RANGE")); print(f"agreement trend-vs-nontrend: raw={po:.3f} kappa={(po-pe)/(1-pe):.3f} (n={m.sum()})")
both = m & (syst != "NONTREND") & ((ref == "UP") | (ref == "DOWN"));
print(f"when BOTH call a trend, direction agrees on {100*np.mean(syst[both]==ref[both]):.1f}% (n={both.sum()})")
ct = collections.Counter(zip(syst[m], ref[m]))
for (p, q), c in sorted(ct.items()): print(f"    sys={p:9s} ref={q:6s} {c}")
# ---- forward value
H1 = 6 if TF == "5m" else 2  # 30 minutes
fwd = np.full(n, np.nan); fwd_close = np.full(n, np.nan)
last_idx = {}
for i in range(n): last_idx[day[i]] = i
for i in range(n - H1):
    if day[i + H1] == day[i]: fwd[i] = np.log(close[i + H1] / close[i])
    li = last_idx[day[i]]
    if li > i: fwd_close[i] = np.log(close[li] / close[i])
cl = np.array([d.toordinal() for d in day])
def tab(mask, y, name, sign=1):
    v = (sign * y)[mask]; c = cl[mask]; k = ~np.isnan(v); v, c = v[k], c[k]
    if len(v) < 10: print(f"  {name}: n={len(v)}"); return
    mu, lo, hi = cluster_ci(v, c); print(f"  {name:44s} n={len(v):6d} (sessions {len(set(c))}) mean={1e4*mu:7.2f}bp CI[{1e4*lo:7.2f},{1e4*hi:7.2f}] hit={100*(v>0).mean():.1f}%")
print("\n== signed forward return: 30-minute and to-session-close; sign = +1 bullish label / -1 bearish label (session-cluster bootstrap) ==")
for lbl_sets, nm in ((("TRENDING_BULLISH",), "TRENDING_BULLISH"), (("BREAKOUT_FORMING",), "BREAKOUT_FORMING"), (("TRENDING_BEARISH",), "TRENDING_BEARISH"), (("BREAKDOWN_FORMING",), "BREAKDOWN_FORMING")):
    mk = np.isin(reg, lbl_sets); s = 1 if nm in ("TRENDING_BULLISH", "BREAKOUT_FORMING") else -1
    tab(mk, fwd, nm + " 30m", s); tab(mk, fwd_close, nm + " to close", s)
mk = S != 0; tab(mk, fwd, "ANY directional label 30m (signed)", S); tab(mk, fwd_close, "ANY directional label to close (signed)", S)
mk2 = (S != 0) & (hmv >= 600); tab(mk2, fwd, "  ...excluding first 45min, 30m", S)
for lb in ("RANGE_BOUND", "LOW_VOLATILITY", "UNCERTAIN"):
    mk = reg == lb; tab(mk, fwd, lb + " 30m (unsigned drift)", 1)
    v = np.abs(fwd[mk]); v = v[~np.isnan(v)]; print(f"       |30m move| mean={1e4*v.mean():.1f}bp")
mk = np.ones(n, bool); tab(mk, fwd, "ALL bars 30m (drift baseline)", 1)
v = np.abs(fwd[~np.isnan(fwd)]); print(f"  baseline |30m move| mean={1e4*v.mean():.1f}bp")
# baselines
look = 12 if TF == "5m" else 4
mom = np.full(n, 0.0)
for i in range(look, n):
    if day[i - look] == day[i]: mom[i] = np.sign(close[i] - close[i - look])
tab(mom != 0, fwd, "NAIVE sign of last 60min return, 30m (signed)", mom)
tab(mom != 0, fwd_close, "NAIVE sign of last 60min return, to close", mom)
e2044 = np.sign(r["ema200"] * 0)  # placeholder
# ---- lag at turning points (intraday swings): zigzag within each session at 0.35% (about 80 NIFTY points at 22,500)
TH = 0.0035
lag_sys, lag_ref, lag_st = [], [], []
for d in sorted(set(day)):
    idx = np.where(day == d)[0]
    if len(idx) < 20: continue
    c = close[idx]; hi = lo = 0; dr = 0; piv = []
    for j in range(1, len(c)):
        if dr >= 0 and c[j] > c[hi]: hi = j
        if dr <= 0 and c[j] < c[lo]: lo = j
        if dr >= 0 and c[j] < c[hi] * (1 - TH): piv.append((hi, -1)); dr = -1; lo = j
        elif dr <= 0 and c[j] > c[lo] * (1 + TH): piv.append((lo, 1)); dr = 1; hi = j
    for p, newdir in piv:
        f = [j for j in range(p, len(idx)) if S[idx[j]] == newdir]; lag_sys.append(f[0] - p if f else np.nan)
        f = [j for j in range(p, len(idx)) if (ref[idx[j]] == ("UP" if newdir == 1 else "DOWN"))]; lag_ref.append(f[0] - p if f else np.nan)
        st = r["st"][idx[p]:idx[-1] + 1]
        f = [j for j in range(len(st)) if st[j] == ("BULLISH" if newdir == 1 else "BEARISH")]; lag_st.append(f[0] if f else np.nan)
ls, lr, lt = map(np.array, (lag_sys, lag_ref, lag_st))
print(f"\nturning points (intraday zigzag {TH*100:.2f}%): {len(ls)}; bars from pivot to first MATCHING label: system median={np.nanmedian(ls):.0f} (never in session {100*np.isnan(ls).mean():.0f}%) | reference ER median={np.nanmedian(lr):.0f} (never {100*np.isnan(lr).mean():.0f}%) | supertrend-only median={np.nanmedian(lt):.0f} (never {100*np.isnan(lt).mean():.0f}%)   [1 bar = {5 if TF=='5m' else 15} min]")
# time-of-day profile of directional labels
print("\nshare of bars with a directional label by hour (IST):")
for h in range(9, 16):
    m_ = (hmv // 60 == h); print(f"  {h:02d}h {100*np.mean(S[m_]!=0):.0f}%", end=";")
print()
