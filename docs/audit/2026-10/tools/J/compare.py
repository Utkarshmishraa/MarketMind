"""Agent J: compare re-run outputs (rerun.py) with the published trades.jsonl and with each other. Own statistics.
Usage: python3 compare.py  (reads tools/J/out_*.jsonl and, if readable, the published trades.jsonl)
"""
import json, math, random, collections, statistics as st, os, sys
T = os.path.dirname(os.path.abspath(__file__))
PUB = "/opt/marketmind/mia/replay_lab/data/backtest/trades.jsonl"
LAB = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}


def load(p, hi="2026-10-01", lo="0000"):
    out = []
    if not os.path.exists(p):
        return out
    for l in open(p):
        if not l.strip() or l.startswith("#"):
            continue
        try:
            r = json.loads(l)
        except ValueError:
            continue                       # a partially written last line of a running job
        if r.get("outcome") in LAB and r.get("net_rupees") is not None and lo <= r["session"] <= hi:
            q = r["lot_size"]; risk = (r["entry"] - r["stop"]) * q
            if risk <= 0:
                continue
            r["gR"], r["nR"] = r["gross_rupees"] / risk, r["net_rupees"] / risk
            out.append(r)
    return out


def boot(items, key, B=1000, seed=3):
    by = collections.defaultdict(list)
    for r in items:
        by[r["session"]].append(r[key])
    g = list(by.values())
    if len(g) < 3:
        return (float("nan"), float("nan"))
    s = [sum(v) for v in g]; c = [len(v) for v in g]; rng = random.Random(seed); m = []
    for _ in range(B):
        idx = [rng.randrange(len(g)) for _ in g]
        m.append(sum(s[i] for i in idx) / sum(c[i] for i in idx))
    m.sort()
    return (m[int(0.025 * B)], m[int(0.975 * B) - 1])


def line(items, b=True):
    if not items:
        return "n=0"
    n = len(items); t1 = sum(r["outcome"] == "T1_BEFORE_STOP" for r in items) / n
    e = st.mean(r["net_rupees"] for r in items)
    bn = boot(items, "nR") if b else (float("nan"),) * 2
    bg = boot(items, "gR", seed=5) if b else (float("nan"),) * 2
    return (f"n={n} sess={len({r['session'] for r in items})} T1={t1:.3f} exp=Rs{e:.0f} grossR={st.mean(r['gR'] for r in items):+.3f} "
            f"[{bg[0]:+.3f},{bg[1]:+.3f}] netR={st.mean(r['nR'] for r in items):+.3f} [{bn[0]:+.3f},{bn[1]:+.3f}]")


key = lambda r: (r["symbol"], r["session"], r["family"], r["entry_at"])  # noqa: E731
base = load(f"{T}/out_baseline_win.jsonl")
caus = load(f"{T}/out_causal_win.jsonl")
syms_done = sorted({r["symbol"] for r in base} & {r["symbol"] for r in caus})
# drop the last (possibly incomplete) symbol of each running job
if syms_done and not os.environ.get("FULL"):
    syms_done = syms_done[:-1]
S = set(syms_done)
print(f"== 1. Reproducibility: re-run (c2a4309 code, 5 Oct data) vs published trades.jsonl, MODELLED|5minute, {len(S)} complete symbols ==")
try:
    pub = [r for r in load(PUB) if r["layer"] == "MODELLED" and r["interval"] == "5minute" and r["symbol"] in S]
except OSError:
    pub = []
b = [r for r in base if r["symbol"] in S]
pk, bk = {key(r): r for r in pub}, {key(r): r for r in b}
common = set(pk) & set(bk)
same_net = sum(abs(pk[k]["net_rupees"] - bk[k]["net_rupees"]) < 0.01 for k in common)
print(f"published {len(pk)} rerun {len(bk)} common {len(common)} identical net {same_net}; published-only {len(set(pk)-set(bk))}; rerun-only {len(set(bk)-set(pk))}")
print("published:", line(pub)); print("rerun    :", line(b))
for fam in sorted({r["family"] for r in b}):
    print(f"  {fam:18s} pub {line([r for r in pub if r['family']==fam], False)}")
    print(f"  {fam:18s} rer {line([r for r in b if r['family']==fam], False)}")

print(f"\n== 2. F-013 magnitude: causal path choice vs baseline (same {len(S)} symbols, same code otherwise) ==")
c = [r for r in caus if r["symbol"] in S]
ck = {key(r): r for r in c}
for fam in sorted({r["family"] for r in b} | {r["family"] for r in c}):
    bb = [r for r in b if r["family"] == fam]; cc = [r for r in c if r["family"] == fam]
    kb, kc = {key(r) for r in bb}, {key(r) for r in cc}
    print(f"{fam:18s} baseline {line(bb)}")
    print(f"{fam:18s} causal   {line(cc)}")
    print(f"{'':18s} trades only in baseline {len(kb-kc)} ({line([bk[k] for k in kb-kc], False)}); only in causal {len(kc-kb)} ({line([ck[k] for k in kc-kb], False)}); shared {len(kb&kc)}")

for name in ("target_first", "no_slippage", "vol100", "vol130", "horizon1", "slip2x"):
    v = load(f"{T}/out_{name}_win.jsonl")
    if v:
        vs = {r["symbol"] for r in v}
        vs = (vs if os.environ.get("FULL") else set(sorted(vs)[:-1])) & S
        print(f"\n== variant {name} on {len(vs)} symbols: variant vs baseline ==")
        for fam in sorted({r["family"] for r in v}):
            print(f"{fam:18s} base {line([r for r in b if r['family']==fam and r['symbol'] in vs])}")
            print(f"{fam:18s} var  {line([r for r in v if r['family']==fam and r['symbol'] in vs])}")

L = load(f"{T}/out_baseline_long8.jsonl", hi="2026-06-30")
if L:
    Ls = sorted({r["symbol"] for r in L})[: None if os.environ.get("FULL") else -1]
    L = [r for r in L if r["symbol"] in set(Ls)]
    print(f"\n== 3. Long history (every 8th underlying, {len(Ls)} complete symbols: {Ls}), sessions before 2026-07-01 (never used for calibration) ==")
    for fam in sorted({r["family"] for r in L}):
        it = [r for r in L if r["family"] == fam]
        print(f"{fam:18s} ALL {line(it)}")
        for y in sorted({r["session"][:4] for r in it}):
            print(f"{fam:18s} {y} {line([r for r in it if r['session'][:4]==y], False)}")
        for reg in sorted({str(r.get('regime')) for r in it}):
            print(f"{fam:18s} regime {reg:10s} {line([r for r in it if str(r.get('regime'))==reg])}")
    pos_years = collections.Counter()
    for fam in sorted({r["family"] for r in L}):
        ys = sorted({r["session"][:4] for r in L if r["family"] == fam})
        pos_years[fam] = sum(st.mean(r["nR"] for r in L if r["family"] == fam and r["session"][:4] == y) > 0 for y in ys), len(ys)
    print("years with positive mean net R per family:", dict(pos_years))
