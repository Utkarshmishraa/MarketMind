"""Agent A oracle: break-even win rate and sample size for intraday NSE option trades.
Throwaway audit utility; never imported by production. Run: python breakeven.py
Cost schedule (Zerodha published charges, F&O options; values marked in report):
  brokerage Rs20/executed order; STT on sell-side premium (0.10% pre-Apr-2026, 0.15% proposed Budget 2026: UNVERIFIED);
  NSE txn 0.03503% of premium turnover; SEBI Rs10/crore; GST 18% on brokerage+txn+SEBI; stamp 0.003% buy side.
"""
import math

def costs(prem_in, prem_out, qty, stt=0.001):
    buy, sell = prem_in * qty, prem_out * qty
    brk = 40.0
    txn = 0.0003503 * (buy + sell)
    sebi = 10e-7 * (buy + sell)
    gst = 0.18 * (brk + txn + sebi)
    return brk + txn + sebi + gst + stt * sell + 0.00003 * buy

def z(p):  # inverse normal via bisection
    lo, hi = -10, 10
    for _ in range(100):
        m = (lo + hi) / 2
        if 0.5 * (1 + math.erf(m / math.sqrt(2))) < p: lo = m
        else: hi = m
    return m

print("== Round-trip cost, ATM NIFTY weekly option (points per unit) ==")
for prem in (60, 120, 200):
    for qty in (65, 75):
        for stt in (0.001, 0.0015):
            c = costs(prem, prem, qty, stt) / qty
            for slip in (0.5, 1.0, 2.0):  # half-spread+slippage per side, points
                tot = c + 2 * slip
                print(f"prem {prem:>4} qty {qty} stt {stt:.4f} slip/side {slip}: fees {c:.2f}pt total {tot:.2f}pt = {100*tot/prem:.2f}% of premium")

print("\n== Break-even win rate for target/stop in premium %, with round-trip cost k% ==")
for tgt, stp in ((20, 20), (30, 15), (40, 20), (50, 25), (25, 25)):
    for k in (1.0, 2.0, 3.0):
        p = (stp + k) / (tgt + stp)
        print(f"target +{tgt}% stop -{stp}% cost {k}%: break-even p = {p:.3f}")

print("\n== In R units: win = +bR, loss = -1R, cost c R per trade: p* = (1+c)/(1+b) ==")
for b in (1.0, 1.5, 2.0):
    for c in (0.05, 0.1, 0.2):
        print(f"b={b} c={c}R: p*={(1+c)/(1+b):.3f}")

print("\n== Trades needed: one-sided test H0 p=p0 vs H1 p=p0+d, alpha 0.05, power 0.8 ==")
za, zb = z(0.95), z(0.80)
for p0 in (0.45, 0.5, 0.55):
    for d in (0.03, 0.05, 0.10):
        p1 = p0 + d
        n = ((za * math.sqrt(p0 * (1 - p0)) + zb * math.sqrt(p1 * (1 - p1))) / d) ** 2
        print(f"p0={p0} edge +{d}: n={math.ceil(n)}")

print("\n== Expectancy significance in R: n for t-test of mean mu with sd s (alpha .05 one-sided, power .8) ==")
for mu in (0.05, 0.1, 0.2):
    for s in (1.0, 1.3):
        n = ((za + zb) * s / mu) ** 2
        print(f"mu={mu}R sd={s}R: n={math.ceil(n)}")

print("\n== Bonferroni: one-sided z threshold for m tested variants at family alpha 0.05 ==")
for m in (1, 5, 19, 20, 50, 100):
    print(f"m={m}: z>{z(1-0.05/m):.2f}")

print("\n== Expected max of m null Sharpe-like z-scores (approx E[max] of m iid N(0,1)) ==")
g = 0.5772156649
for m in (5, 19, 50):
    e = (1 - g) * z(1 - 1 / m) + g * z(1 - 1 / (m * math.e))
    print(f"m={m}: E[max z] ~ {e:.2f}")
