"""Agent A oracle: reward:risk in R that staged_levels() produces (ideas.yaml staged block at c2a4309),
re-implemented independently with Black-Scholes (r=6.5%, entry IV held constant, as staged.py:291-305 does).
Then break-even T1 hit rate under the labelling policy t1_or_stop with costs.yaml option costs."""
import math

def ncdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
def bs(S, K, T, v, r, typ):
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    return S * ncdf(d1) - K * math.exp(-r * T) * ncdf(d2) if typ == "CE" else K * math.exp(-r * T) * ncdf(-d2) - S * ncdf(-d1)

TGT, STOP, MINRISK = (0.28, 0.52, 0.76), 0.44, 12.0
def nice(v):
    step = 0.05 if v < 10 else 0.5 if v < 50 else 1.0 if v < 200 else 5.0
    return round(math.floor(v / step + 0.5) * step, 2)

print("case | entry | stop | T1 T2 T3 | R to T1 T2 T3 | stop % of entry")
rows = []
for name, S, K, atr_pct, iv, dte in [
    ("stock 1st OTM, ATR 2%, IV 30%, 20d", 1000, 1010, 2.0, 0.30, 20),
    ("stock 1st OTM, ATR 3%, IV 45%, 10d", 1000, 1020, 3.0, 0.45, 10),
    ("stock 1st OTM, ATR 1.5%, IV 25%, 25d", 1000, 1010, 1.5, 0.25, 25),
    ("NIFTY ITM 100-strike, ATR 0.9%, IV 12%, 3d", 25060, 25000, 0.9, 0.12, 3),
    ("NIFTY ITM 100-strike, ATR 0.9%, IV 12%, 6d", 25060, 25000, 0.9, 0.12, 6),
]:
    atr, T = S * atr_pct / 100, dte / 365
    e = bs(S, K, T, iv, 0.065, "CE")
    tg = [nice(bs(S + m * atr, K, T, iv, 0.065, "CE")) for m in TGT]
    st = nice(min(bs(S - STOP * atr, K, T, iv, 0.065, "CE"), e * (1 - MINRISK / 100)))
    R = e - st
    rr = [(t - e) / R for t in tg]
    rows.append((name, e, st, tg, rr))
    print(f"{name} | {e:.2f} | {st:.2f} | {tg} | {rr[0]:.2f} {rr[1]:.2f} {rr[2]:.2f} | {100*(e-st)/e:.1f}%")

print("\nBreak-even T1 hit rate (exit all at T1 or stop): p* = (1 + c)/(1 + rr1), c = round-trip cost in R")
for name, e, st, tg, rr in rows:
    R = e - st
    for slip_pct in (0.5, 1.0):     # costs.yaml fallback 0.5% of premium per side; 1% stress
        c_pts = e * (2 * slip_pct / 100) + e * 0.0015 + 2 * e * 0.0003553 * 1.18 + e * 0.00003
        c_r = c_pts / R
        print(f"{name}: slip {slip_pct}%/side cost {c_r:.3f}R -> p* = {(1 + c_r) / (1 + rr[0]):.3f}"
              f" (brokerage Rs 40+GST per lot extra)")
