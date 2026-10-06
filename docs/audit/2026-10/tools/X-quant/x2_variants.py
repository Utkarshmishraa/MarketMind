"""X-quant cross-exam tool 2 (read-only, no production imports).
Own statistics on Agent J's one-factor re-run rows (66-session window, MODELLED 5m, 218 underlyings):
baseline (2-session horizon, IV proxy x1.15), horizon1 (same-session exit = live policy), vol130 (IV x1.30).
Questions: (1) is the sign an artefact of the 2-session exit? (2) does the IV-proxy bias (J-007b: stock proxy IV
~1.06-1.14x market IV) flip the sign if corrected? Linear extrapolation of the x1.15 -> x1.30 slope to x1.05.
"""
import json, os, collections
import numpy as np
H = os.path.dirname(os.path.abspath(__file__)); J = os.path.join(H, "..", "J")

def load(name):
    out = []
    for line in open(os.path.join(J, name)):
        r = json.loads(line)
        if r.get("risk_rupees") and r.get("gross_rupees") is not None and r.get("net_rupees") is not None \
                and r.get("session", "") >= "2026-07-15": out.append(r)
    return out

def cl(vals, ses, n=2000, seed=5):
    v = np.asarray(vals, float); u, inv = np.unique(ses, return_inverse=True)
    s = np.bincount(inv, v); c = np.bincount(inv); k = len(u); rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, (n, k)); m = s[idx].sum(1) / c[idx].sum(1)
    return v.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5)

V = {k: load(f"out_{k}_win.jsonl") for k in ("baseline", "horizon1", "vol130")}
res = collections.defaultdict(dict)
for k, rows in V.items():
    fam = collections.defaultdict(list)
    for r in rows: fam[r["family"]].append(r)
    print(f"== {k}: rows {len(rows)} sessions {len(set(r['session'] for r in rows))}")
    for f in sorted(fam):
        rs = fam[f]; ses = [r["session"] for r in rs]
        g = cl([r["gross_rupees"] / r["risk_rupees"] for r in rs], ses)
        n = cl([r["net_rupees"] / r["risk_rupees"] for r in rs], ses)
        c = np.mean([r["cost_rupees"] / r["risk_rupees"] for r in rs])
        res[f][k] = (g[0], n[0], c)
        print(f"  {f:20s} n={len(rs):5d} gross {g[0]:+.3f} [{g[1]:+.3f},{g[2]:+.3f}] cost {c:.3f} net {n[0]:+.3f} [{n[1]:+.3f},{n[2]:+.3f}]")
print("\n== IV-proxy sensitivity: slope per +0.15 multiplier and linear extrapolation to x1.05 (stock proxy/market ~1.10) ==")
for f in sorted(res):
    b, v = res[f]["baseline"], res[f]["vol130"]
    dg, dn = v[0] - b[0], v[1] - b[1]
    eg, en = b[0] - dg * (0.10 / 0.15), b[1] - dn * (0.10 / 0.15)
    print(f"  {f:20s} d(gross)/0.15 = {dg:+.3f}, d(net)/0.15 = {dn:+.3f} -> extrapolated x1.05: gross {eg:+.3f}, net {en:+.3f}")
print("\n== Live exit policy (horizon1) combined with IV correction (additive, approximate) ==")
for f in sorted(res):
    b, v, h = res[f]["baseline"], res[f]["vol130"], res[f]["horizon1"]
    dn = (v[1] - b[1]) * (0.10 / 0.15)
    print(f"  {f:20s} horizon1 net {h[1]:+.3f} - IV adj {dn:+.3f} -> {h[1]-dn:+.3f} (cost {h[2]:.3f}; gross {h[0]:+.3f})")
