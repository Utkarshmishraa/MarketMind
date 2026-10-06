"""Agent J: independent recomputation of the T-190 backtest aggregates from raw trade rows.

No production imports. Reads trades.jsonl and stats.json read-only (root-only path, run via scripts/.tmp_J.sh).
Usage: python3 recompute.py [trades.jsonl] [stats.json]
"""
import json, math, random, sys, collections, statistics as st

D = "/opt/marketmind/mia/replay_lab/data/backtest"
TR = sys.argv[1] if len(sys.argv) > 1 else f"{D}/trades.jsonl"
SJ = sys.argv[2] if len(sys.argv) > 2 else f"{D}/stats.json"
LAB = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}
CAL = {"2026-09-29", "2026-09-30", "2026-10-01"}
INDEX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}

rows = [json.loads(l) for l in open(TR) if l.strip()]
rows = [r for r in rows if r["outcome"] in LAB and r.get("net_rupees") is not None]
for r in rows:
    q = r["lot_size"]
    r["risk"] = (r["entry"] - r["stop"]) * q
    r["rr"] = (r["t1"] - r["entry"]) / (r["entry"] - r["stop"]) if r["entry"] > r["stop"] else None
    r["gR"] = r["gross_rupees"] / r["risk"] if r["risk"] > 0 else None
    r["cR"] = r["cost_rupees"] / r["risk"] if r["risk"] > 0 else None
    r["nR"] = r["net_rupees"] / r["risk"] if r["risk"] > 0 else None
    r["lk"] = f"{r['layer']}|{r['interval']}"

sessions = sorted({r["session"] for r in rows})
n = len(sessions)
k = math.ceil(n * 0.25 - 1e-9)
DEV_OLD, HOLD_OLD = set(sessions[: n - k]), set(sessions[n - k:])           # what stats.json used (no calibration move)
HOLD_CLEAN = HOLD_OLD - CAL                                                  # calibration sessions removed
print(f"sessions {n} {sessions[0]}..{sessions[-1]}; stats-split dev {len(DEV_OLD)} {min(DEV_OLD)}..{max(DEV_OLD)}; "
      f"hold {len(HOLD_OLD)} {min(HOLD_OLD)}..{max(HOLD_OLD)}; calibration inside hold: {sorted(CAL & HOLD_OLD)}; "
      f"clean hold {len(HOLD_CLEAN)} {min(HOLD_CLEAN)}..{max(HOLD_CLEAN)}")


def wilson(p, m, z=1.96):
    if m == 0:
        return (None, None)
    d = 1 + z * z / m
    c = (p + z * z / (2 * m)) / d
    h = z * math.sqrt(p * (1 - p) / m + z * z / (4 * m * m)) / d
    return (c - h, c + h)


def cluster_boot(items, key="net_rupees", B=2000, seed=7):
    by = collections.defaultdict(list)
    for r in items:
        by[r["session"]].append(r[key])
    ss = list(by.values())
    if len(ss) < 2:
        return (None, None, None)
    sums = [sum(v) for v in ss]
    cnts = [len(v) for v in ss]
    rng = random.Random(seed)
    means = []
    for _ in range(B):
        idx = [rng.randrange(len(ss)) for _ in ss]
        means.append(sum(sums[i] for i in idx) / sum(cnts[i] for i in idx))
    means.sort()
    return (means[int(0.025 * B)], means[int(0.975 * B) - 1], sum(m <= 0 for m in means) / B)


def icc_deff(items):
    """Design effect for the T1 rate from the one-way ANOVA ICC over sessions."""
    by = collections.defaultdict(list)
    for r in items:
        by[r["session"]].append(1.0 if r["outcome"] == "T1_BEFORE_STOP" else 0.0)
    g = [v for v in by.values()]
    N = sum(len(v) for v in g)
    if len(g) < 2 or N <= len(g):
        return None, None
    mean = sum(sum(v) for v in g) / N
    ssb = sum(len(v) * (sum(v) / len(v) - mean) ** 2 for v in g)
    ssw = sum((x - sum(v) / len(v)) ** 2 for v in g for x in v)
    msb, msw = ssb / (len(g) - 1), ssw / (N - len(g))
    m0 = (N - sum(len(v) ** 2 for v in g) / N) / (len(g) - 1)
    icc = (msb - msw) / (msb + (m0 - 1) * msw) if (msb + (m0 - 1) * msw) > 0 else 0.0
    mbar = N / len(g)
    return icc, 1 + (mbar - 1) * max(icc, 0.0)


def summ(items, boot=True):
    items = sorted(items, key=lambda r: r["entry_at"])
    m = len(items)
    if not m:
        return {"n": 0}
    nets = [r["net_rupees"] for r in items]
    t1 = sum(r["outcome"] == "T1_BEFORE_STOP" for r in items)
    stp = sum(r["outcome"] == "STOP_FIRST" for r in items)
    eq = pk = dd = 0.0
    for v in nets:
        eq += v; pk = max(pk, eq); dd = max(dd, pk - eq)
    pos = sum(v for v in nets if v > 0); neg = -sum(v for v in nets if v < 0)
    rr = [r["rr"] for r in items if r["rr"] is not None]
    cr = [r["cR"] for r in items if r["cR"] is not None]
    out = {"n": m, "sess": len({r["session"] for r in items}), "t1": t1 / m, "stop": stp / m,
           "neither": (m - t1 - stp) / m, "exp": sum(nets) / m, "total": sum(nets), "pf": pos / neg if neg else None,
           "dd": dd, "netpos": sum(v > 0 for v in nets) / m,
           "gR": st.mean(r["gR"] for r in items), "cR": st.mean(cr), "nR": st.mean(r["nR"] for r in items),
           "med_rr": st.median(rr), "med_cR": st.median(cr),
           "be_t1": (1 + st.median(cr)) / (1 + st.median(rr)),
           "wilson": wilson(t1 / m, m), "amb": sum(bool(r["ambiguous"]) for r in items)}
    icc, deff = icc_deff(items)
    out["icc"], out["deff"] = icc, deff
    if deff:
        meff = m / deff
        out["wilson_clustered"] = wilson(t1 / m, max(1, int(meff)))
        out["n_eff"] = meff
    if boot:
        out["boot"] = cluster_boot(items)
        out["bootR"] = cluster_boot(items, key="nR", seed=11)
        out["bootG"] = cluster_boot(items, key="gR", seed=13)
    return out


def fmt(s):
    if not s.get("n"):
        return "n=0"
    b = s.get("boot") or (None, None, None)
    bR = s.get("bootR") or (None, None, None)
    bG = s.get("bootG") or (None, None, None)
    f = lambda x, d=0: "NA" if x is None else f"{x:.{d}f}"
    return (f"n={s['n']} sess={s['sess']} T1={s['t1']:.3f} [W {f(s['wilson'][0],3)}-{f(s['wilson'][1],3)}; "
            f"clustered {f((s.get('wilson_clustered') or (None,None))[0],3)}-{f((s.get('wilson_clustered') or (None,None))[1],3)}"
            f" n_eff={f(s.get('n_eff'))} icc={f(s.get('icc'),3)}] stop={s['stop']:.3f} nei={s['neither']:.3f} "
            f"exp=Rs{s['exp']:.0f} [boot95 {f(b[0])}..{f(b[1])} p<=0 {f(b[2],3)}] PF={f(s['pf'],2)} DD=Rs{s['dd']:.0f} "
            f"netpos={s['netpos']:.3f} grossR={s['gR']:+.3f} [{f(bG[0],3)}..{f(bG[1],3)}] costR={s['cR']:.3f} "
            f"netR={s['nR']:+.3f} [{f(bR[0],3)}..{f(bR[1],3)}] medRR={s['med_rr']:.3f} BE_T1={s['be_t1']:.3f} amb={s['amb']}")


groups = collections.defaultdict(list)
for r in rows:
    groups[(r["lk"], r["family"], r["side"])].append(r)

print("\n== A. Universe cells: stats.json split (as published) and clean split (calibration sessions removed) ==")
stats = json.load(open(SJ))
uni = stats["universe"]
for g in sorted(groups):
    lk, fam, side = g
    items = groups[g]
    for name, sel in (("dev", DEV_OLD), ("hold", HOLD_OLD), ("hold_clean", HOLD_CLEAN), ("all", set(sessions))):
        s = summ([r for r in items if r["session"] in sel])
        pub = None
        if name in ("dev", "hold"):
            p = (uni.get(f"{fam}|{side}") or {}).get(lk, {}).get("development" if name == "dev" else "holdout") or {}
            if p:
                ok = (p.get("n") == s.get("n") and abs((p.get("expectancy_rupees") or 0) - s.get("exp", 0)) < 0.01
                      and abs((p.get("t1_rate") or 0) - s.get("t1", 0)) < 1e-4
                      and abs((p.get("max_drawdown_rupees") or 0) - s.get("dd", 0)) < 0.01)
                pub = (f"PUBLISHED n={p.get('n')} T1={p.get('t1_rate')} exp={p.get('expectancy_rupees')} "
                       f"dd={p.get('max_drawdown_rupees')} -> {'REPRODUCED' if ok else 'MISMATCH'}")
        print(f"{lk:20s} {fam:18s} {side} {name:10s} {fmt(s)}")
        if pub:
            print(f"{'':45s}{pub}")

print("\n== B. Pooled by layer and side (all option families) ==")
for lk in sorted({r["lk"] for r in rows}):
    for side in ("CE", "PE"):
        for name, sel in (("dev", DEV_OLD), ("hold_clean", HOLD_CLEAN), ("all", set(sessions))):
            print(f"{lk:20s} {side} {name:10s} {fmt(summ([r for r in rows if r['lk']==lk and r['side']==side and r['session'] in sel]))}")

M5 = [r for r in rows if r["lk"] == "MODELLED|5minute"]
print("\n== C. Regime (NIFTY daily trend as of previous close, field 'regime'), MODELLED|5minute, all sessions ==")
for (fam, side) in sorted({(r["family"], r["side"]) for r in M5}):
    for reg in sorted({str(r["regime"]) for r in M5}):
        it = [r for r in M5 if r["family"] == fam and r["side"] == side and str(r["regime"]) == reg]
        if it:
            print(f"{fam:18s} {side} {reg:10s} {fmt(summ(it, boot=len(it) >= 30))}")

print("\n== D. Time of day of entry (IST hour), MODELLED|5minute, by side ==")
for side in ("CE", "PE"):
    for h in range(9, 16):
        it = [r for r in M5 if r["side"] == side and int(r["entry_at"][11:13]) == h]
        if it:
            print(f"{side} {h:02d}h {fmt(summ(it, boot=False))}")

print("\n== E. Month, MODELLED|5minute, by side ==")
for side in ("CE", "PE"):
    for mo in sorted({r["session"][:7] for r in M5}):
        it = [r for r in M5 if r["side"] == side and r["session"][:7] == mo]
        print(f"{side} {mo} {fmt(summ(it, boot=False))}")

print("\n== F. Index underlyings vs stocks (A-001/A-014 impact), MODELLED|5minute ==")
for fam, side in sorted({(r["family"], r["side"]) for r in M5}):
    for name, cond in (("INDEX", lambda r: r["symbol"] in INDEX), ("STOCK", lambda r: r["symbol"] not in INDEX)):
        it = [r for r in M5 if r["family"] == fam and r["side"] == side and cond(r)]
        syms = collections.Counter(r["symbol"] for r in it if r["symbol"] in INDEX)
        print(f"{fam:18s} {side} {name} {dict(syms) if name=='INDEX' else ''} {fmt(summ(it, boot=len(it)>=30))}")
print("index rows in all layers:", collections.Counter((r["lk"], r["symbol"], r["family"]) for r in rows if r["symbol"] in INDEX))

print("\n== G. Interval robustness: same (symbol, session, family) in MODELLED 5minute vs minute ==")
a = {(r["symbol"], r["session"], r["family"]): r for r in M5}
b = {(r["symbol"], r["session"], r["family"]): r for r in rows if r["lk"] == "MODELLED|minute"}
common = set(a) & set(b)
agree = sum(a[x]["outcome"] == b[x]["outcome"] for x in common)
same_entry = sum(abs(a[x]["entry"] - b[x]["entry"]) < 1e-9 for x in common)
print(f"5m keys {len(a)} 1m keys {len(b)} common {len(common)} ({len(common)/max(1,len(set(a)|set(b))):.3f} of union); "
      f"outcome agree {agree}/{len(common)}; identical entry premium {same_entry}/{len(common)}")
print("5m-only exp", fmt(summ([a[x] for x in set(a) - set(b)], boot=False)))
print("1m-only exp", fmt(summ([b[x] for x in set(b) - set(a)], boot=False)))

print("\n== H. Session clustering: per-session mean net by side, MODELLED|5minute (beta check) ==")
per = collections.defaultdict(lambda: collections.defaultdict(list))
for r in M5:
    per[r["session"]][r["side"]].append(r["net_rupees"])
ce = [st.mean(per[s]["CE"]) for s in sessions if per[s]["CE"] and per[s]["PE"]]
pe = [st.mean(per[s]["PE"]) for s in sessions if per[s]["CE"] and per[s]["PE"]]
cnt = [len(per[s]["CE"]) - len(per[s]["PE"]) for s in sessions if per[s]["CE"] and per[s]["PE"]]
print(f"sessions with both {len(ce)}; corr(CE mean, PE mean) = {st.correlation(ce, pe):.3f}")
print("trades per session (all sides): min/median/max",
      min(len(per[s]['CE']) + len(per[s]['PE']) for s in per), st.median(len(per[s]['CE']) + len(per[s]['PE']) for s in per),
      max(len(per[s]['CE']) + len(per[s]['PE']) for s in per))
pos_sess = {side: sum(st.mean(per[s][side]) > 0 for s in sessions if per[s][side]) for side in ("CE", "PE")}
print("sessions with positive mean net:", pos_sess, "of", {side: sum(1 for s in sessions if per[s][side]) for side in ("CE", "PE")})

print("\n== I. Ambiguous bars and gap fills, MODELLED by interval ==")
for lk in ("MODELLED|5minute", "MODELLED|minute", "REAL_OPTION|minute"):
    it = [r for r in rows if r["lk"] == lk]
    amb = sum(bool(r["ambiguous"]) for r in it)
    gapstop = sum(1 for r in it if r["outcome"] == "STOP_FIRST" and r["gross_rupees"] < (r["stop"] - r["entry"]) * r["lot_size"] - 1)
    overnight = sum(1 for r in it if r.get("first_touch_at") and r["first_touch_at"][:10] > r["session"])
    print(f"{lk}: n={len(it)} ambiguous={amb} ({amb/len(it):.3%}); stops filled worse than the stop (gap)={gapstop}; "
          f"exits on a later session={overnight} ({overnight/len(it):.1%})")

print("\n== J. Cost share: cost per trade vs premium; cost R by family (MODELLED|5minute) ==")
for fam, side in sorted({(r["family"], r["side"]) for r in M5}):
    it = [r for r in M5 if r["family"] == fam and r["side"] == side]
    prem = [r["entry"] * r["lot_size"] for r in it]
    print(f"{fam:18s} {side} median entry premium value Rs{st.median(prem):.0f} median cost Rs{st.median(r['cost_rupees'] for r in it):.0f} "
          f"median costR {st.median(r['cR'] for r in it):.3f} median risk Rs{st.median(r['risk'] for r in it):.0f} "
          f"median rr {st.median(r['rr'] for r in it):.3f} median IV {st.median(r['iv'] for r in it if r.get('iv')):.3f}")
