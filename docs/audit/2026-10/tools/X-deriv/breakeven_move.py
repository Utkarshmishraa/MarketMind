"""X-deriv: independent breakeven-move calculation for B-003 (1 lot NIFTY = 65, costs.yaml rates as listed in RULES-VERIFICATION
R-41..R-43; spread modelled 0.5 %/side like Agent B, and a tighter 0.05-tick/side alternative). Theta from calendar BS
(the real-data check in otm_iv_decay.out.txt shows intraday decay ~0.9-1.9x calendar)."""
import math

LOT = 65


def N(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def bs(S, K, T, v, r=0.065):
    s = v * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * v * v) * T) / s
    return S * N(d1) - K * math.exp(-r * T) * N(d1 - s), N(d1)


def costs(p, spread_side):
    buy, sell = p, p
    exch = (buy + sell) * 0.0003553
    sebi = (buy + sell) * 10 / 1e7
    stt = sell * 0.0015
    stamp = buy * 0.00003
    brk = 40 / LOT
    gst = 0.18 * (exch + sebi + brk)
    return spread_side(buy) + spread_side(sell) + exch + sebi + stt + stamp + brk + gst


S, K, iv = 22500, 22450, 0.13
for dte in (1, 2, 4):
    for mins in (15, 60, 120):
        p, delta = bs(S, K, dte / 365, iv)
        theta = p - bs(S, K, dte / 365 - mins / (365 * 1440), iv)[0]
        for name, sp in (("0.5%/side", lambda x: max(0.005 * x, 0.05)), ("1 tick/side", lambda x: 0.05)):
            c = costs(p, sp)
            be = (c + theta) / delta
            print(f"dte {dte} hold {mins:3d}m premium {p:6.1f} delta {delta:.2f} theta {theta:5.2f} costs {c:5.2f} ({name:11s}) -> breakeven {be:5.1f} NIFTY pts")
