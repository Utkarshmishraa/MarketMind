"""G5: does the regime label separate the outcomes of MIA's own modelled option ideas (stats trades.jsonl, MODELLED 5m)?
Per-session aggregates exported by a read-only root script. Regime labels known pre-open: gate (g2) and independent reference.
The sample is 66 sessions (2026-07-01..10-01): the question is IDENTIFIABILITY (how many sessions per regime, regime vs calendar confound)."""
import json, pickle, collections, datetime as dt
import numpy as np
from common import *
T = json.load(open(os.path.join(DATA, "trades_session.json"))); L = pickle.load(open(os.path.join(DATA, "g2_labels.pkl"), "rb"))
gate = {k: (t, v) for k, t, v in zip(L["ks"], L["sys"], L["vix"])}; ref = dict(zip(L["ks"], L["ref"]))
ks, da = daily(); oc = {k: np.log(r[3] / r[0]) for k, r in zip(ks, da)}
rows = [(dt.date.fromisoformat(s), f, sd, n, net, nr, gr) for s, f, sd, n, net, nr, gr in T["rows"]]
sess = sorted({r[0] for r in rows}); print("sessions", len(sess), sess[0], sess[-1])
print("gate trend per session:", collections.Counter(gate[s][0] for s in sess)); print("gate vol per session:", collections.Counter(gate[s][1] for s in sess))
print("reference trend per session:", collections.Counter(ref[s] for s in sess))
print("calendar confound (gate trend by month):")
for m in (7, 8, 9, 10):
    c = collections.Counter(gate[s][0] for s in sess if s.month == m); print("  month", m, dict(c))
print("NIFTY o->c mean by session regime (gate):")
for t in ("RANGE", "TREND_DOWN", "TREND_UP"):
    v = [oc[s] for s in sess if gate[s][0] == t]
    if v: print(f"  {t:10s} sessions={len(v)} mean o->c={1e4*np.mean(v):.1f}bp")
# per-session mean net R per family-side, by regime
fams = sorted({(r[1], r[2]) for r in rows})
def per_sess(f, sd):
    d = collections.defaultdict(lambda: [0, 0.0, 0.0])
    for s, ff, ss, n, net, nr, gr in rows:
        if (ff, ss) == (f, sd): d[s][0] += n; d[s][1] += nr; d[s][2] += gr
    return {s: (v[1] / v[0], v[2] / v[0], v[0]) for s, v in d.items()}
print("\nper-family mean netR per TRADE, session-cluster CI, by gate trend / reference trend (n = trades, k = sessions):")
for f, sd in fams:
    ps = per_sess(f, sd)
    print(f"-- {f} {sd}")
    for nm, lab in (("gate", lambda s: gate[s][0]), ("ref", lambda s: ref[s]), ("gatevol", lambda s: gate[s][1])):
        for val in sorted({lab(s) for s in ps}):
            ss = [s for s in ps if lab(s) == val]
            if len(ss) < 3: print(f"   {nm}={val:11s} k={len(ss)} (too few sessions)"); continue
            w = np.array([ps[s][2] for s in ss]); x = np.array([ps[s][0] for s in ss]); g = np.array([ps[s][1] for s in ss])
            idx = np.arange(len(ss)); rng = np.random.default_rng(0); bs = []
            for _ in range(2000):
                p = rng.integers(0, len(ss), len(ss)); bs.append((x[p] * w[p]).sum() / w[p].sum())
            print(f"   {nm}={val:11s} k={len(ss):2d} n={int(w.sum()):5d} netR={(x*w).sum()/w.sum():6.3f} CI[{np.percentile(bs,2.5):6.3f},{np.percentile(bs,97.5):6.3f}] grossR={(g*w).sum()/w.sum():6.3f}")
# beta check: session mean netR vs NIFTY o->c across all PE and CE trades
for f, sd in fams:
    ps = per_sess(f, sd); ss = sorted(ps); x = np.array([oc[s] for s in ss]); y = np.array([ps[s][0] for s in ss])
    print(f"corr(session netR, NIFTY o->c) {f} {sd}: {np.corrcoef(x, y)[0,1]:.2f} over {len(ss)} sessions")
