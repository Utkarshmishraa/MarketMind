"""W6 analysis (own code, no production imports). Reads run.py JSONL outputs, writes a small summary JSON + text.
Units: R = rupees / ((entry - stop) x qty). Primary unit is NOTIONAL: qty = NOTIONAL / entry premium (fractional), so
lot-size history (NIFTY and BANKNIFTY lots changed several times since 2016) does not matter; the only size-dependent
cost is the flat Rs 20/order brokerage. Costs re-implemented from config/costs.yaml (c2a4309) and checked against the
production cost_rupees on the current-lot basis. Current (2026) rates applied to all years (options STT was lower
before Oct 2024 and Apr 2026: current STT slightly overstates old costs; < 0.1 % of exit premium).
Usage: analyse.py <out_dir> <summary.json> variant [variant...]"""
import json, sys, math, collections
import numpy as np

NOTIONAL = 10000.0     # Rs of premium per trade (~1 current NIFTY ATM weekly lot)
BRK, STT, EXCH, SEBI, IPFT, STAMP, GST, TICK = 40.0, 0.15, 0.03553, 10.0, 0.01, 0.003, 18.0, 0.05
CUTOFF = "2026-07-01"  # main window = sessions before this (as X-quant); later sessions reported separately


def cost(entry, exitp, q, slip_pct, flat=True):
    buy, sell = entry * q, exitp * q
    t = buy + sell
    brk = BRK if flat else 0.0
    ex = t * EXCH / 100
    sb = t * SEBI / 1e7
    ip = t * IPFT / 1e7
    stat = brk + sell * STT / 100 + ex + sb + ip + buy * STAMP / 100 + (brk + ex + sb + ip) * GST / 100
    slip = (max(entry * slip_pct / 100, TICK) + max(exitp * slip_pct / 100, TICK)) * q if slip_pct > 0 else 0.0
    return stat, slip


def load(path):
    rows = []
    for line in open(path):
        r = json.loads(line)
        if r.get("late_entry") or r.get("outcome") in (None, "NO_DATA") or not r.get("risk_rupees") or r["risk_rupees"] <= 0:
            continue
        r["exit"] = r["entry"] + r["gross_rupees"] / r["quantity"]
        rows.append(r)
    return rows


def unit_r(r, slip_pct=0.5, basis="notional", flat=True):
    q = NOTIONAL / r["entry"] if basis == "notional" else r["quantity"]
    risk = (r["entry"] - r["stop"]) * q
    g = (r["exit"] - r["entry"]) * q
    stat, slip = cost(r["entry"], r["exit"], q, slip_pct, flat)
    return g / risk, (g - stat - slip) / risk, stat / risk, ((r["entry"] + r["exit"]) * q / 100) / risk


def cluster(vals, ses, seed=11, n=2000):
    v = np.asarray(vals, float)
    u, inv = np.unique(np.asarray(ses), return_inverse=True)
    m = float(v.mean())
    k = len(u)
    if k < 3:
        return m, None, None, None
    s = np.bincount(inv, v - m)
    c = np.bincount(inv)
    se = math.sqrt(float((s ** 2).sum())) / len(v)          # session-cluster-robust standard error
    p = 0.5 * math.erfc((m / se) / math.sqrt(2)) if se > 0 else (0.0 if m > 0 else 1.0)   # one-sided H1: mean > 0
    sv = np.bincount(inv, v)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, (n, k))
    bm = sv[idx].sum(1) / c[idx].sum(1)
    return m, float(np.percentile(bm, 2.5)), float(np.percentile(bm, 97.5)), p


def wilson(k, n, z=1.96):
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def block(rs, slip=0.5):
    if not rs:
        return {"n": 0, "sessions": 0, "gross_R": None, "net_R": None, "net_ci95": None, "net_R_zero_slip": None}
    ses = [r["session"] for r in rs]
    u = [unit_r(r, slip) for r in rs]
    g = [x[0] for x in u]; nt = [x[1] for x in u]; st = [x[2] for x in u]; per = [x[3] for x in u]
    li = [unit_r(r, slip, flat=False)[1] for r in rs]
    lot = [unit_r(r, slip, basis="lot")[1] for r in rs]
    t1 = sum(r["outcome"] == "T1_BEFORE_STOP" for r in rs)
    gm, gl, gh, _ = cluster(g, ses)
    nm, nl, nh, np_ = cluster(nt, ses)
    net0 = float(np.mean(g) - np.mean(st))
    return {"n": len(rs), "sessions": len(set(ses)), "t1_rate": round(t1 / len(rs), 3),
            "t1_wilson95": [round(x, 3) for x in wilson(t1, len(rs))],
            "gross_R": round(gm, 4), "gross_ci95": [round(gl, 4), round(gh, 4)] if gl is not None else None,
            "net_R": round(nm, 4), "net_ci95": [round(nl, 4), round(nh, 4)] if nl is not None else None,
            "p_net_gt0": round(np_, 6) if np_ is not None else None,
            "statutory_R": round(float(np.mean(st)), 4), "slippage_R": round(float(np.mean(per)) * slip, 4),
            "net_R_no_flat_brokerage": round(float(np.mean(li)), 4), "net_R_current_lot": round(float(np.mean(lot)), 4),
            "net_R_zero_slip": round(net0, 4),
            "breakeven_slip_pct_per_side": round(net0 / float(np.mean(per)), 3),
            "median_entry_premium": round(float(np.median([r["entry"] for r in rs])), 2),
            "median_risk_pct_of_premium": round(float(np.median([(r["entry"] - r["stop"]) / r["entry"] * 100 for r in rs])), 1),
            "median_days_to_expiry": float(np.median([(np.datetime64(r["expiry"]) - np.datetime64(r["session"])).astype(int) for r in rs])),
            "outcomes": dict(collections.Counter(r["outcome"] for r in rs))}


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    m = len(ps); adj = [None] * m; run = 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (m - rank) * ps[i])); adj[i] = run
    return adj


def period(y):
    return "2016-2020" if y <= "2020" else "2021-2023" if y <= "2023" else "2024-2026H1"


out_dir, summary_path, variants = sys.argv[1], sys.argv[2], sys.argv[3:]
S = {"notional_rupees": NOTIONAL, "cutoff": CUTOFF, "variants": {}}
tests = []
for v in variants:
    allrows = load(f"{out_dir}/w6_{v}.jsonl")
    rows = [r for r in allrows if r["session"] < CUTOFF]
    late = [r for r in allrows if r["session"] >= CUTOFF]
    V = S["variants"][v] = {"rows_main": len(rows), "rows_after_cutoff": len(late), "cells": {}}
    diffs = [abs(sum(cost(r["entry"], r["exit"], r["quantity"], 0.5)) - r["cost_rupees"]) for r in rows]
    V["cost_check_max_abs_diff_rupees"] = round(max(diffs), 2) if diffs else None
    groups = collections.defaultdict(list)
    for r in rows:
        for key in ((r["symbol"], r["family"]), ("BOTH", r["family"]), (r["symbol"], "ALL"), ("BOTH", "ALL")):
            groups[key].append(r)
    for (sym, fam), rs in sorted(groups.items()):
        key = f"{sym}|{fam}"
        b = block(rs)
        C = V["cells"][key] = {"all": b}
        if sym != "BOTH" and fam != "ALL" and b["n"] >= 30:
            tests.append((v, key, b["p_net_gt0"]))
        yr = collections.defaultdict(list)
        for r in rs:
            yr[r["session"][:4]].append(r)
        C["by_year"] = {y: {k: block(yr[y])[k] for k in ("n", "gross_R", "net_R", "net_R_zero_slip")} for y in sorted(yr)}
        per = collections.defaultdict(list)
        for r in rs:
            per[period(r["session"][:4])].append(r)
        C["by_period"] = {p: {k: block(per[p])[k] for k in ("n", "sessions", "gross_R", "net_R", "net_ci95", "net_R_zero_slip")} for p in sorted(per)}
        for dim in ("market_trend", "market_vol"):
            reg = collections.defaultdict(list)
            for r in rs:
                reg[str(r.get(dim))].append(r)
            C[f"by_{dim}"] = {g: {k: block(reg[g])[k] for k in ("n", "gross_R", "net_R", "net_ci95")} for g in sorted(reg)}
        C["slippage_sweep_net_R"] = {str(s): block(rs, s)["net_R"] for s in (0.0, 0.05, 0.1, 0.2, 0.3, 0.5)}
    lg = collections.defaultdict(list)
    for r in late:
        lg[f"{r['symbol']}|{r['family']}"].append(r)
    V["after_cutoff"] = {k: {kk: block(x)[kk] for kk in ("n", "gross_R", "net_R")} for k, x in sorted(lg.items())}
adj = holm([t[2] for t in tests])
S["holm"] = [{"variant": t[0], "cell": t[1], "p_one_sided": t[2], "p_holm": round(a, 6)} for t, a in zip(tests, adj)]
S["holm_m"] = len(tests)
json.dump(S, open(summary_path, "w"), indent=1, default=float)
for v, V in S["variants"].items():
    print(f"== {v}: rows {V['rows_main']} (+{V['rows_after_cutoff']} after {CUTOFF}); cost check max diff Rs {V['cost_check_max_abs_diff_rupees']}")
    for key, C in V["cells"].items():
        b = C["all"]
        if not b["n"]:
            continue
        print(f"  {key:28s} n={b['n']:5d} ses={b['sessions']:5d} T1={b['t1_rate']:.3f} gross={b['gross_R']:+.3f} {b['gross_ci95']} "
              f"net={b['net_R']:+.3f} {b['net_ci95']} p={b['p_net_gt0']} net0slip={b['net_R_zero_slip']:+.3f} "
              f"noflat={b['net_R_no_flat_brokerage']:+.3f} lot={b['net_R_current_lot']:+.3f} BEslip={b['breakeven_slip_pct_per_side']:+.2f}% "
              f"prem={b['median_entry_premium']} risk%={b['median_risk_pct_of_premium']} dte={b['median_days_to_expiry']} {b['outcomes']}")
        print("     years g/n: " + " ".join(f"{y}:{d['gross_R']:+.2f}/{d['net_R']:+.2f}" for y, d in C["by_year"].items()))
        print("     periods: " + " | ".join(f"{p}: n{d['n']} g{d['gross_R']:+.3f} n{d['net_R']:+.3f} {d['net_ci95']}" for p, d in C["by_period"].items()))
        print("     trend: " + " | ".join(f"{g}: n{d['n']} g{d['gross_R']:+.3f} n{d['net_R']:+.3f}" for g, d in C["by_market_trend"].items()))
        print("     vix:   " + " | ".join(f"{g}: n{d['n']} g{d['gross_R']:+.3f} n{d['net_R']:+.3f}" for g, d in C["by_market_vol"].items()))
        print(f"     slip sweep net: {C['slippage_sweep_net_R']}")
    print("  after cutoff:", V["after_cutoff"])
print("== Holm (m=%d), smallest:" % S["holm_m"])
for h in sorted(S["holm"], key=lambda x: x["p_one_sided"])[:10]:
    print("  ", h)
