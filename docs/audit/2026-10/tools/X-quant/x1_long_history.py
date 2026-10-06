"""X-quant cross-exam tool 1 (read-only, no production imports).
Independent recomputation of J-018 (10-year, 28-stock MODELLED option test) from the raw trade rows
tools/J/out_baseline_long8.jsonl, plus artefact probes:
  - gross vs net vs cost decomposition (is the loss gross or cost?)
  - lot-size-invariant cost (flat brokerage removed) because rows use TODAY's lot sizes
  - drift-neutral gross (CE/PE average cancels market/survivorship drift)
  - per-year sign counts (gross and net)
  - outlier / corporate-action robustness (trim |gross R| > 3, winsorise, drop worst symbol-days)
  - exit-session split (same session vs carried overnight)
  - entry-hour buckets (15:xx entries)
  - per-symbol sign counts (is it a few symbols?)
Usage: python x1_long_history.py [rows.jsonl]
"""
import json, sys, os, collections
import numpy as np

H = os.path.dirname(os.path.abspath(__file__))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(H, "..", "J", "out_baseline_long8.jsonl")
CUT = sys.argv[2] if len(sys.argv) > 2 else "2026-07-01"   # J-018 used sessions before 1 Jul 2026

rows = []
for line in open(SRC):
    r = json.loads(line)
    if r.get("session", "9999") >= CUT: continue
    if not r.get("risk_rupees") or r.get("gross_rupees") is None or r.get("net_rupees") is None: continue
    rows.append(r)

FLAT_BROKERAGE = 2 * 20 * 1.18  # Rs 20/order x 2 + 18% GST: the only lot-size dependent cost term

def cl_ci(vals, cl, n=2000, seed=7):
    v = np.asarray(vals, float); u, inv = np.unique(np.asarray(cl), return_inverse=True)
    s = np.bincount(inv, v); c = np.bincount(inv); k = len(u)
    if k < 3: return v.mean(), np.nan, np.nan
    rng = np.random.default_rng(seed); idx = rng.integers(0, k, (n, k))
    m = s[idx].sum(1) / c[idx].sum(1); return v.mean(), *np.percentile(m, [2.5, 97.5])

def stats(rs, label):
    if not rs: print(f"{label:52s} n=0"); return None
    g = [r["gross_rupees"] / r["risk_rupees"] for r in rs]
    nt = [r["net_rupees"] / r["risk_rupees"] for r in rs]
    c = [r["cost_rupees"] / r["risk_rupees"] for r in rs]
    ci = [(r["cost_rupees"] - FLAT_BROKERAGE) / r["risk_rupees"] for r in rs]  # lot-invariant cost
    ses = [r["session"] for r in rs]
    gm, gl, gh = cl_ci(g, ses); nm, nl, nh = cl_ci(nt, ses)
    t1 = np.mean([r["outcome"] == "T1_BEFORE_STOP" for r in rs])
    print(f"{label:52s} n={len(rs):6d} sess={len(set(ses)):5d} T1={t1:.3f} grossR={gm:+.3f} [{gl:+.3f},{gh:+.3f}] "
          f"costR={np.mean(c):.3f} (lot-inv {np.mean(ci):.3f}) netR={nm:+.3f} [{nl:+.3f},{nh:+.3f}] "
          f"net_lotinv={gm-np.mean(ci):+.3f} cost_share_of_loss={np.mean(c)/max(1e-9,-nm):.0%}")
    return gm, nm

fam = collections.defaultdict(list)
for r in rows: fam[r["family"]].append(r)
print(f"source {os.path.relpath(SRC, H)} rows={len(rows)} (sessions < {CUT}); symbols={len(set(r['symbol'] for r in rows))}")
print("\n== A. Headline by family (own code; session-cluster bootstrap 95%) ==")
res = {}
for f in sorted(fam): res[f] = stats(fam[f], f)

print("\n== B. Drift-neutral gross (mean of CE family and PE family of the same type; cancels market/survivorship drift) ==")
for a, b in [("STAGED_BREAKOUT", "STAGED_BREAKDOWN"), ("INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN")]:
    print(f"  {a}/{b}: gross {res[a][0]:+.3f} / {res[b][0]:+.3f} -> drift-neutral {0.5*(res[a][0]+res[b][0]):+.3f}")
    # session-matched: per session difference CE-PE removes nothing; instead per-session average of both sides
    by = collections.defaultdict(lambda: [[], []])
    for r in fam[a]: by[r["session"]][0].append(r["gross_rupees"] / r["risk_rupees"])
    for r in fam[b]: by[r["session"]][1].append(r["gross_rupees"] / r["risk_rupees"])
    both = [0.5 * (np.mean(x) + np.mean(y)) for x, y in by.values() if x and y]
    v = np.array(both); rng = np.random.default_rng(3); bs = [rng.choice(v, len(v)).mean() for _ in range(2000)]
    print(f"     sessions with both sides n={len(v)}: mean of (CE+PE)/2 gross R {v.mean():+.3f} [{np.percentile(bs,2.5):+.3f},{np.percentile(bs,97.5):+.3f}]")

print("\n== C. Per-year sign counts (gross and net; lot-invariant net) ==")
for f in sorted(fam):
    yr = collections.defaultdict(list)
    for r in fam[f]: yr[r["session"][:4]].append(r)
    out = []; pg = pn = pl = 0
    for y in sorted(yr):
        rs = yr[y]; g = np.mean([r["gross_rupees"] / r["risk_rupees"] for r in rs]); n = np.mean([r["net_rupees"] / r["risk_rupees"] for r in rs])
        li = g - np.mean([(r["cost_rupees"] - FLAT_BROKERAGE) / r["risk_rupees"] for r in rs])
        pg += g > 0; pn += n > 0; pl += li > 0; out.append(f"{y}:{g:+.3f}/{n:+.3f}")
    print(f"  {f:20s} years={len(yr)} gross>0 in {pg}, net>0 in {pn}, lot-invariant net>0 in {pl} | " + " ".join(out))

print("\n== D. Corporate-action / outlier robustness ==")
for f in sorted(fam):
    rs = fam[f]; g = np.array([r["gross_rupees"] / r["risk_rupees"] for r in rs])
    big = np.abs(g) > 3
    print(f"  {f:20s} |grossR|>3: {big.sum()} rows (sum {g[big].sum():+.1f} R of total {g.sum():+.1f} R); min {g.min():+.2f} max {g.max():+.2f}")
    stats([r for r, b in zip(rs, big) if not b], f"    {f} trimmed |gR|<=3")
    gw = np.clip(g, -1.5, np.percentile(g, 99)); print(f"    winsorised [-1.5R, p99] gross mean {gw.mean():+.3f}")
# drop every symbol-session that has a >= 20 % premium-implied gap (stop filled far below stop)
print("  gap-through-stop rows (gross < -1.05R):", sum(1 for r in rows if r["gross_rupees"] / r["risk_rupees"] < -1.05))

print("\n== E. Exit session: resolved on the entry session vs carried (2-session horizon) ==")
for f in sorted(fam):
    same = [r for r in fam[f] if (r.get("first_touch_at") or r.get("horizon_end") or "")[:10] == r["session"] and r["outcome"] != "NEITHER"]
    carried = [r for r in fam[f] if r not in same]
    stats(same, f"  {f} resolved same session")
    stats(carried, f"  {f} carried / NEITHER")

print("\n== F. Entry hour ==")
for f in sorted(fam):
    hb = collections.defaultdict(list)
    for r in fam[f]: hb[r["entry_at"][11:13]].append(r)
    print(f"  {f:20s} " + " ".join(f"{h}h:{np.mean([r['gross_rupees']/r['risk_rupees'] for r in hb[h]]):+.3f}(n{len(hb[h])})" for h in sorted(hb)))
    stats([r for r in fam[f] if r["entry_at"][11:13] < "15"], f"    {f} entries before 15:00")

print("\n== G. Per-symbol: how many of 28 symbols have positive gross / net (all families pooled) ==")
sy = collections.defaultdict(list)
for r in rows: sy[r["symbol"]].append(r)
g_pos = [s for s in sy if np.mean([r["gross_rupees"] / r["risk_rupees"] for r in sy[s]]) > 0]
n_pos = [s for s in sy if np.mean([r["net_rupees"] / r["risk_rupees"] for r in sy[s]]) > 0]
print(f"  symbols {len(sy)}; gross>0: {len(g_pos)} {g_pos}; net>0: {len(n_pos)} {n_pos}")
first = {s: min(r['session'] for r in sy[s]) for s in sy}
print("  first session per symbol (survivorship / PIT listing):", {s: first[s] for s in sorted(first, key=first.get)[-8:]})
