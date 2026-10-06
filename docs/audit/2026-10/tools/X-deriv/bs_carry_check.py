"""X-deriv: independent BS re-derivation of B-001 (weekend) and a weeknight comparison; also the empirical scaling.
Own implementation (no import from Agent B). Spot model (q=0, r=6.5%) exactly as B-001, then expiry 15:40 (post-CAS)."""
import math


def N(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def bs(S, K, T, v, r=0.065, call=True):
    s = v * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * v * v) * T) / s
    d2 = d1 - s
    return S * N(d1) - K * math.exp(-r * T) * N(d2) if call else K * math.exp(-r * T) * N(-d2) - S * N(-d1)


S, K = 22500, 22400
for close in (15.5, 15 + 40 / 60):
    print(f"expiry instant {close:.2f} h")
    for iv in (0.11, 0.13, 0.16):
        # Fri 14:00 -> Mon 09:15, Tuesday expiry
        t0 = 4 + (close - 14) / 24
        t1 = 1 + (close - 9.25) / 24
        a, b = bs(S, K, t0 / 365, iv), bs(S, K, t1 / 365, iv)
        tv_a, tv_b = a - (S - K * math.exp(-0.065 * t0 / 365)), b - (S - K * math.exp(-0.065 * t1 / 365))
        # weeknight with same Tuesday expiry: Mon 14:00 -> Tue 09:15 is expiry day; use next-week contract analogue:
        # Wed 14:00 -> Thu 09:15 with expiry the following Tuesday (dte 6 calendar from Wed)
        w0 = 6 + (close - 14) / 24
        w1 = 5 + (close - 9.25) / 24
        c, d = bs(S, K, w0 / 365, iv), bs(S, K, w1 / 365, iv)
        print(f"  IV {iv:.2f}: weekend Fri14:00->Mon09:15 {a:7.2f} -> {b:7.2f} = {100*(b/a-1):6.1f} % (time value {tv_a:6.1f} -> {tv_b:6.1f}, {100*(tv_b/tv_a-1):6.1f} %)"
              f" | weeknight Wed->Thu, Tue expiry {c:7.2f} -> {d:7.2f} = {100*(d/c-1):6.1f} %")
print("Empirical scaling from otm_iv_decay.out.txt: real weekend flat-forward decay = 0.24-0.58 x calendar-BS;"
      " weeknight = 1.1-1.4 x calendar-BS. Applied to B-001's -27..-32 %: about -7 % to -19 % for the weekend.")
