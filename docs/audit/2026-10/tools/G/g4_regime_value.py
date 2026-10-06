"""G4: does the gate regime (trend x vol known BEFORE the open) change the performance of the family the gate itself
maps to it (S5 opening-range breakout, strategies.yaml: eligible TREND_*, ineligible RANGE)? NIFTY 5m, 2016-10..2026-10.
Also session-type tests: gap, expiry weekday, event dates, whipsaw (both OR sides broken).
ORB rule (strategies.yaml S5 params or_minutes 30, exit session_close): OR = 09:15-09:45 high/low; first 5m CLOSE after 09:45
above OR high -> long (below OR low -> short), entry = that close, stop = other side of the OR, exit at the stop (stop-first on
touch) or the 15:25 close. R = pnl/OR width. Index points, no costs (gross); cost sensitivity printed separately."""
import pickle, collections
import numpy as np
from common import *

L = pickle.load(open(os.path.join(DATA, "g2_labels.pkl"), "rb"))
lab = {k: (t, v) for k, t, v in zip(L["ks"], L["sys"], L["vix"])}
ref = {k: t for k, t in zip(L["ks"], L["ref"])}
day, hm, a = bars5()
ks, da = daily()
prev_close = {ks[i]: da[i - 1, 3] for i in range(1, len(ks))}
rows = []
for d in sorted(set(day)):
    m = np.where(day == d)[0]
    if len(m) < 70 or hm[m[0]] != 555: continue
    bh, bl, bc, bo = a[m, 1], a[m, 2], a[m, 3], a[m, 0]; t = hm[m]
    orm = t < 585  # 09:15..09:40 bars -> OR through 09:45
    if orm.sum() < 6: continue
    orh, orl = bh[orm].max(), bl[orm].min(); w = orh - orl
    if w <= 0: continue
    side = 0; entry = None; res = None
    both = False
    after = np.where(~orm)[0]
    hi_b = (bh[after] > orh).any(); lo_b = (bl[after] < orl).any(); both = bool(hi_b and lo_b)
    for j in after:
        if bc[j] > orh: side, entry = 1, bc[j]; break
        if bc[j] < orl: side, entry = -1, bc[j]; break
    if side == 0: res = None
    else:
        stop = orl if side == 1 else orh; ex = bc[-1]
        for k in range(j + 1, len(m)):
            if side == 1 and bl[k] <= stop: ex = stop; break
            if side == -1 and bh[k] >= stop: ex = stop; break
        pnl = side * (ex - entry); res = (pnl / w, pnl / entry * 1e4, abs(entry - stop) / entry * 1e4)
    gap = (bo[0] / prev_close[d] - 1) if d in prev_close else np.nan
    rows.append(dict(d=d, side=side, res=res, both=both, gap=gap, rng=(bh.max() - bl.min()) / bo[0], oc=bc[-1] / bo[0] - 1,
                     trend=lab.get(d, ("NA", "NA"))[0], vol=lab.get(d, ("NA", "NA"))[1], ref=ref.get(d, "NA"),
                     last30=bc[-1] / bc[-7] - 1 if len(m) > 7 else np.nan, first30=bc[5] / bo[0] - 1, ormove=(orh - orl) / bo[0]))
print("sessions", len(rows), "with ORB trade", sum(1 for r in rows if r["res"]))
def ci(v, c): return cluster_ci(np.array(v), np.array(c))
def block(name, sel):
    rs = [r for r in rows if sel(r) and r["res"]]
    if len(rs) < 5: print(f"{name:34s} n={len(rs)}"); return
    R = np.array([r["res"][0] for r in rs]); bp = np.array([r["res"][1] for r in rs]); cl = [r["d"].toordinal() // 30 for r in rs]
    mu, lo, hi = ci(R, cl); mb, lb, hb = ci(bp, cl)
    print(f"{name:34s} n={len(rs):5d} meanR={mu:6.3f} CI[{lo:6.3f},{hi:6.3f}]  mean_bp={mb:6.2f} CI[{lb:6.2f},{hb:6.2f}] win={100*(R>0).mean():.1f}% stop_bp~{np.mean([r['res'][2] for r in rs]):.0f}")
block("ALL", lambda r: True)
print("-- by gate trend (label known pre-open)")
for t in ("TREND_UP", "TREND_DOWN", "RANGE"): block("trend=" + t, lambda r, t=t: r["trend"] == t)
print("-- by gate vol")
for v in ("NORMAL_VOL", "HIGH_VOL"): block("vol=" + v, lambda r, v=v: r["vol"] == v)
print("-- alignment of ORB side with gate trend")
block("aligned (long&UP / short&DOWN)", lambda r: (r["side"] == 1 and r["trend"] == "TREND_UP") or (r["side"] == -1 and r["trend"] == "TREND_DOWN"))
block("against", lambda r: (r["side"] == 1 and r["trend"] == "TREND_DOWN") or (r["side"] == -1 and r["trend"] == "TREND_UP"))
block("RANGE any side", lambda r: r["trend"] == "RANGE")
print("-- long vs short")
block("long", lambda r: r["side"] == 1); block("short", lambda r: r["side"] == -1)
print("-- same split by the independent reference (ER/SMA)")
for t in ("TREND_UP", "TREND_DOWN", "RANGE"): block("ref trend=" + t, lambda r, t=t: r["ref"] == t)
block("ref aligned", lambda r: (r["side"] == 1 and r["ref"] == "TREND_UP") or (r["side"] == -1 and r["ref"] == "TREND_DOWN"))
block("ref against", lambda r: (r["side"] == 1 and r["ref"] == "TREND_DOWN") or (r["side"] == -1 and r["ref"] == "TREND_UP"))
print("-- by year (stability of the regime effect: gate eligible = TREND_*, ineligible RANGE)")
for y in range(2016, 2027):
    e = [r for r in rows if r["d"].year == y and r["res"] and r["trend"] in ("TREND_UP", "TREND_DOWN")]
    i = [r for r in rows if r["d"].year == y and r["res"] and r["trend"] == "RANGE"]
    f = lambda z: (np.mean([x["res"][0] for x in z]), len(z)) if z else (np.nan, 0)
    print(f"  {y}: eligible(TREND) meanR={f(e)[0]:6.3f} n={f(e)[1]:3d} | ineligible(RANGE) meanR={f(i)[0]:6.3f} n={f(i)[1]:3d}")
# difference eligible - ineligible with block bootstrap by 30-session blocks
def diff(sel_a, sel_b, n=3000, seed=3):
    A = [(r["d"].toordinal() // 30, r["res"][0]) for r in rows if r["res"] and sel_a(r)]
    B = [(r["d"].toordinal() // 30, r["res"][0]) for r in rows if r["res"] and sel_b(r)]
    blocks = sorted({b for b, _ in A + B}); rng = np.random.default_rng(seed); out = []
    ad = collections.defaultdict(list); bd = collections.defaultdict(list)
    for b, v in A: ad[b].append(v)
    for b, v in B: bd[b].append(v)
    for _ in range(n):
        pick = rng.choice(blocks, len(blocks))
        x = np.concatenate([ad[b] for b in pick if ad[b]] or [[np.nan]]); y = np.concatenate([bd[b] for b in pick if bd[b]] or [[np.nan]])
        out.append(np.nanmean(x) - np.nanmean(y))
    return np.nanmean([r["res"][0] for r in rows if r["res"] and sel_a(r)]) - np.nanmean([r["res"][0] for r in rows if r["res"] and sel_b(r)]), np.percentile(out, [2.5, 97.5])
d, c = diff(lambda r: r["trend"] in ("TREND_UP", "TREND_DOWN"), lambda r: r["trend"] == "RANGE")
print(f"DIFF meanR(TREND eligible) - meanR(RANGE ineligible) = {d:.3f}, 95% block-bootstrap CI [{c[0]:.3f},{c[1]:.3f}]")
d, c = diff(lambda r: (r["side"] == 1 and r["trend"] == "TREND_UP") or (r["side"] == -1 and r["trend"] == "TREND_DOWN"), lambda r: (r["side"] == 1 and r["trend"] == "TREND_DOWN") or (r["side"] == -1 and r["trend"] == "TREND_UP"))
print(f"DIFF aligned - against = {d:.3f}, CI [{c[0]:.3f},{c[1]:.3f}]")
d, c = diff(lambda r: r["vol"] == "HIGH_VOL", lambda r: r["vol"] == "NORMAL_VOL")
print(f"DIFF HIGH_VOL - NORMAL_VOL meanR = {d:.3f}, CI [{c[0]:.3f},{c[1]:.3f}]")
# whole-regime economic test: cost sensitivity (2 bp round trip, index futures-like)
rs = [r for r in rows if r["res"]]; bp = np.array([r["res"][1] for r in rs]); print("ALL mean bp gross %.2f ; after 2bp %.2f ; after 4bp %.2f" % (bp.mean(), bp.mean() - 2, bp.mean() - 4))
print("\n== session types (does a regime label or the pre-open state anticipate them?) ==")
rg = np.array([r["rng"] for r in rows]); oc = np.abs(np.array([r["oc"] for r in rows]))
gap = np.array([r["gap"] for r in rows]); d_ = [r["d"] for r in rows]
big = np.abs(gap) > 0.005
print(f"gap sessions |gap|>0.5%: n={big.sum()} ({100*big.mean():.1f}%) meanRange={1e4*rg[big].mean():.0f}bp vs {1e4*rg[~big & ~np.isnan(gap)].mean():.0f}bp normal; mean|o->c|={1e4*oc[big].mean():.0f} vs {1e4*oc[~big].mean():.0f}")
for lbl in ("TREND_UP", "TREND_DOWN", "RANGE"):
    m = np.array([r["trend"] == lbl for r in rows]); print(f"   share of gap sessions labelled {lbl}: {100*(big & m).sum()/big.sum():.0f}% (base {100*m.mean():.0f}%)")
for name, fn in (("pre-2025-09 Thursday", lambda x: x < dt.date(2025, 9, 1) and x.weekday() == 3), ("from 2025-09 Tuesday", lambda x: x >= dt.date(2025, 9, 1) and x.weekday() == 1)):
    m = np.array([fn(x) for x in d_]); n_ = np.array([not (x < dt.date(2025, 9, 1) and x.weekday() == 3) and not (x >= dt.date(2025, 9, 1) and x.weekday() == 1) for x in d_])
    print(f"weekly-expiry weekday ({name}; holidays shift ignored): n={m.sum()} meanRange={1e4*rg[m].mean():.0f}bp vs {1e4*rg[n_].mean():.0f}bp; mean|o->c| {1e4*oc[m].mean():.0f} vs {1e4*oc[n_].mean():.0f}; last30min |move| ")
ev = {dt.date(2017, 2, 1): "budget", dt.date(2018, 2, 1): "budget", dt.date(2019, 2, 1): "interim budget", dt.date(2019, 7, 5): "budget", dt.date(2020, 2, 1): "budget", dt.date(2021, 2, 1): "budget", dt.date(2022, 2, 1): "budget",
      dt.date(2023, 2, 1): "budget", dt.date(2024, 2, 1): "interim budget", dt.date(2024, 7, 23): "budget", dt.date(2024, 6, 4): "election result", dt.date(2025, 2, 1): "budget", dt.date(2016, 11, 9): "demonetisation (next day)",
      dt.date(2020, 3, 23): "covid crash", dt.date(2020, 3, 13): "covid crash"}
print("event dates (my hand list, NOT verified against a calendar; budgets/election/covid):")
for r in rows:
    if r["d"] in ev: print(f"   {r['d']} {ev[r['d']]:24s} range={1e4*r['rng']:.0f}bp o->c={1e4*r['oc']:.0f}bp gate={r['trend']}|{r['vol']} orb_R={r['res'][0] if r['res'] else None}")
er_ = [r for r in rows if r["d"] in ev]; print("   event sessions labelled HIGH_VOL by gate: %d of %d" % (sum(r["vol"] == "HIGH_VOL" for r in er_), len(er_)))
print("\n== whipsaw sessions (price breaks BOTH OR high and OR low after 09:45) ==")
bt = np.array([r["both"] for r in rows]); print(f"share of sessions with a two-sided OR break: {100*bt.mean():.1f}% (n={bt.sum()})")
for lbl in ("TREND_UP", "TREND_DOWN", "RANGE"):
    m = np.array([r["trend"] == lbl for r in rows]); print(f"   P(two-sided | gate={lbl}) = {100*bt[m].mean():.1f}%  n={m.sum()}")
for lbl in ("NORMAL_VOL", "HIGH_VOL"):
    m = np.array([r["vol"] == lbl for r in rows]); print(f"   P(two-sided | gate={lbl}) = {100*bt[m].mean():.1f}%  n={m.sum()}")
tb = [r["res"][0] for r in rows if r["res"] and r["both"]]; ntb = [r["res"][0] for r in rows if r["res"] and not r["both"]]
print(f"ORB meanR on two-sided sessions {np.mean(tb):.3f} (n={len(tb)}) vs one-sided {np.mean(ntb):.3f} (n={len(ntb)})  [two-sided is only known AFTER the fact]")
# AUC-like: can the pre-open gate trend/vol label predict a two-sided (whipsaw) session? logistic-free: compare to reference via simple rate spreads above.

# ---- alignment exactly as the gate defines it (symbol's own daily trend: close > EMA20 > EMA50 etc.; here symbol = NIFTY)
import yaml, datetime as _dt
from orchestrator.ideas.series import Bar
from replay_lab.selection import regime as RG
CFG = yaml.safe_load(open(os.path.join(H, "../../../../../mia/config/selection.yaml")))
_IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
dbars = [Bar(_dt.datetime(k.year, k.month, k.day, tzinfo=_IST), *map(float, r), 0.0) for k, r in zip(ks, da)]
own = {ks[i]: RG.own_trend_sign(dbars[:i], CFG) for i in range(len(ks))}
for r in rows: r["own"] = own.get(r["d"], 0)
print("\n== alignment as the gate defines it (own EMA20/EMA50 stack of the traded instrument) ==")
block("own-aligned", lambda r: r["side"] != 0 and r["own"] == r["side"])
block("own-AGAINST", lambda r: r["side"] != 0 and r["own"] == -r["side"])
block("own-NEUTRAL (no stack)", lambda r: r["own"] == 0)
d, c = diff(lambda r: r["side"] != 0 and r["own"] == r["side"], lambda r: r["side"] != 0 and r["own"] == -r["side"])
print(f"DIFF own-aligned - own-against = {d:.3f}, CI [{c[0]:.3f},{c[1]:.3f}]")
# S1 as in strategies.yaml (all lookbacks 252,126 positive & close>SMA200): direction filter
from orchestrator.ideas.backtest_gate import s1_direction
lib = yaml.safe_load(open(os.path.join(H, "../../../../../mia/config/strategies.yaml")))
par = lib["classes"]["S1_TSMOM"]["params"]
s1 = {ks[i]: s1_direction(dbars[:i], par) for i in range(len(ks))}
for r in rows: r["s1"] = s1.get(r["d"])
print("S1 value counts:", collections.Counter(r["s1"] for r in rows))
block("S1-aligned (long&S1=+1 / short&S1=-1)", lambda r: r["side"] != 0 and r["s1"] == r["side"])
block("S1-against", lambda r: r["side"] != 0 and r["s1"] == -r["side"])
block("S1 mixed (0)", lambda r: r["s1"] == 0)
d, c = diff(lambda r: r["side"] != 0 and r["s1"] == r["side"], lambda r: r["side"] != 0 and r["s1"] != r["side"])
print(f"DIFF S1-allowed - S1-not-allowed = {d:.3f}, CI [{c[0]:.3f},{c[1]:.3f}]")
