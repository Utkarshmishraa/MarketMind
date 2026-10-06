"""X-quant tool 5 (own code): live-exit 10-year rows -> net R at zero slippage (with/without flat brokerage) and the
break-even slippage %/side. Slippage in rows = pct x (entry+exit premium) x qty, pct = 0.5 %."""
import json, sys, collections, numpy as np
FLAT = 2 * 20 * 1.18
for name in sys.argv[1:]:
    fam = collections.defaultdict(list)
    for l in open(name):
        r = json.loads(l)
        if r.get("session", "9") >= "2026-07-01" or not r.get("risk_rupees") or r.get("gross_rupees") is None: continue
        fam[r["family"]].append(r)
    print("==", name)
    for f in sorted(fam):
        rs = fam[f]; risk = np.array([r["risk_rupees"] for r in rs])
        g = np.array([r["gross_rupees"] for r in rs]) / risk; slip = np.array([r["slippage_rupees"] for r in rs]) / risk
        stat = np.array([r["cost_rupees"] - r["slippage_rupees"] for r in rs]) / risk
        stat_li = stat - FLAT / risk
        per_pct = slip.mean() / 0.5   # R per 1 %/side
        be = (g.mean() - stat.mean()) / per_pct; be_li = (g.mean() - stat_li.mean()) / per_pct
        print(f"  {f:20s} gross {g.mean():+.3f} statutory {stat.mean():.3f} (lot-inv {stat_li.mean():.3f}) slippage@0.5% {slip.mean():.3f} "
              f"| net@0slip {g.mean()-stat.mean():+.3f} (lot-inv {g.mean()-stat_li.mean():+.3f}) | break-even slippage {be:.2f} %/side (lot-inv {be_li:.2f})")
