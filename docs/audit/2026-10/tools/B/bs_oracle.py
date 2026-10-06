"""Agent B independent Black-Scholes oracle (audit tool; never imported by production).

Independent of production: normal CDF via math.erfc AND a power-series form (cross-checked), closed-form Greeks,
finite-difference Greeks, put-call parity. Compares the four production BS implementations at c2a4309
(working tree identical for these files) on a grid incl. edge cases.

Run (Windows): python docs/audit/2026-10/tools/B/bs_oracle.py
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

MIA = Path(__file__).resolve().parents[5] / "mia"


# ---------- independent normal functions ----------
def ncdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def ncdf_series(x: float) -> float:
    """Taylor series of Phi around 0 (accurate for |x| < 6); independent cross-check of ncdf."""
    if x > 8:
        return 1.0
    if x < -8:
        return 0.0
    term, total, n = x, x, 0
    while abs(term) > 1e-17 * max(1.0, abs(total)) and n < 400:
        n += 1
        term *= -x * x / 2.0 / n
        total += term / (2 * n + 1)
    return 0.5 + total / math.sqrt(2 * math.pi)


def npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


# ---------- oracle (Black-Scholes, continuous dividend yield q) ----------
def oracle(S, K, T, vol, r, side, q=0.0):
    """Returns dict(price, delta, gamma, vega_pt, theta_cal_day). T in years; T<=0 -> intrinsic, delta step."""
    call = side == "CE"
    if T <= 0 or vol <= 0:
        intr = max(S - K, 0.0) if call else max(K - S, 0.0)
        d = (1.0 if S > K else 0.0) if call else (-1.0 if S < K else 0.0)
        return {"price": intr, "delta": d, "gamma": 0.0, "vega_pt": 0.0, "theta_cal_day": 0.0}
    sq = vol * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * vol * vol) * T) / sq
    d2 = d1 - sq
    dq, dr = math.exp(-q * T), math.exp(-r * T)
    if call:
        price = S * dq * ncdf(d1) - K * dr * ncdf(d2)
        delta = dq * ncdf(d1)
        theta = -S * dq * npdf(d1) * vol / (2 * math.sqrt(T)) - r * K * dr * ncdf(d2) + q * S * dq * ncdf(d1)
    else:
        price = K * dr * ncdf(-d2) - S * dq * ncdf(-d1)
        delta = -dq * ncdf(-d1)
        theta = -S * dq * npdf(d1) * vol / (2 * math.sqrt(T)) + r * K * dr * ncdf(-d2) - q * S * dq * ncdf(-d1)
    gamma = dq * npdf(d1) / (S * sq)
    vega = S * dq * npdf(d1) * math.sqrt(T) / 100.0
    return {"price": price, "delta": delta, "gamma": gamma, "vega_pt": vega, "theta_cal_day": theta / 365.0}


def fd_check(S, K, T, vol, r, side):
    h = S * 1e-4
    p = lambda s, t=T: oracle(s, K, t, vol, r, side)["price"]
    delta = (p(S + h) - p(S - h)) / (2 * h)
    gamma = (p(S + h) - 2 * p(S) + p(S - h)) / (h * h)
    dt = min(1e-5, T / 4)
    theta = (p(S, T - dt) - p(S, T)) / dt / 365.0
    return delta, gamma, theta


def main() -> int:
    sys.path.insert(0, str(MIA))
    import orchestrator.ideas.options as ideas_opt
    import orchestrator.option_guide as guide
    import signal_engine.validation as val
    import insight_data.options as ins

    # 1. normal CDF cross-check
    worst = max(abs(ncdf(x / 10) - ncdf_series(x / 10)) for x in range(-60, 61))
    print(f"[ncdf] erfc form vs series form, |x|<=6: max abs diff {worst:.2e}")

    S, r = 22500.0, 0.065
    strikes = [20500, 21500, 22000, 22400, 22500, 22600, 23000, 23500, 24500]
    Ts = {"1min": 1 / (365 * 1440), "30min(expiry day 15:00)": 30 / (365 * 1440), "1h": 1 / (365 * 24),
          "1d": 1 / 365, "2d": 2 / 365, "7d": 7 / 365, "30d": 30 / 365}
    vols = [0.05, 0.12, 0.2, 0.5]
    maxdiff = {"ideas.price": 0, "guide.price": 0, "valid.price": 0, "insight.price": 0,
               "ideas.delta": 0, "guide.delta": 0, "guide.theta": 0, "parity": 0, "fd.delta": 0, "fd.gamma_rel": 0,
               "fd.theta": 0}
    for K in strikes:
        for tl, T in Ts.items():
            for v in vols:
                for side in ("CE", "PE"):
                    o = oracle(S, K, T, v, r, side)
                    maxdiff["ideas.price"] = max(maxdiff["ideas.price"], abs(ideas_opt.bs_price(S, K, T, v, r, side) - o["price"]))
                    maxdiff["guide.price"] = max(maxdiff["guide.price"], abs(guide.bs_price(S, K, T, v, r, side) - o["price"]))
                    maxdiff["valid.price"] = max(maxdiff["valid.price"], abs(val.bs_price(S, K, T, v, r, side) - o["price"]))
                    maxdiff["insight.price"] = max(maxdiff["insight.price"], abs(ins.bs_price(S, K, T, v, side == "CE", r) - o["price"]))
                    maxdiff["ideas.delta"] = max(maxdiff["ideas.delta"], abs(ideas_opt.bs_delta(S, K, T, v, r, side) - o["delta"]))
                    maxdiff["guide.delta"] = max(maxdiff["guide.delta"], abs(guide.bs_delta(S, K, T, v, r, side) - o["delta"]))
                    maxdiff["guide.theta"] = max(maxdiff["guide.theta"], abs(guide.bs_theta_per_day(S, K, T, v, r, side) - o["theta_cal_day"]))
                    if T >= 1 / 365:
                        fd_d, fd_g, fd_t = fd_check(S, K, T, v, r, side)
                        maxdiff["fd.delta"] = max(maxdiff["fd.delta"], abs(fd_d - o["delta"]))
                        if o["gamma"] > 1e-7:
                            maxdiff["fd.gamma_rel"] = max(maxdiff["fd.gamma_rel"], abs(fd_g - o["gamma"]) / o["gamma"])
                        maxdiff["fd.theta"] = max(maxdiff["fd.theta"], abs(fd_t - o["theta_cal_day"]))
                c, p = oracle(S, K, T, 0.2, r, "CE")["price"], oracle(S, K, T, 0.2, r, "PE")["price"]
                maxdiff["parity"] = max(maxdiff["parity"], abs(c - p - (S - K * math.exp(-r * T))))
    print("[grid] S=22500, 9 strikes x 7 tenors (1 min .. 30 d) x 4 vols x CE/PE; max abs differences vs oracle:")
    for k, d in maxdiff.items():
        print(f"   {k:14s} {d:.3e}")

    # 2. edge cases
    print("[edge] years=0 / vol=0 / missing IV:")
    for name, fn in (("ideas.bs_price", lambda: ideas_opt.bs_price(S, 22400, 0, 0.12, r, "CE")),
                     ("guide.bs_price", lambda: guide.bs_price(S, 22400, 0, 0.12, r, "CE")),
                     ("valid.bs_price", lambda: val.bs_price(S, 22400, 0, 0.12, r, "CE")),
                     ("insight.bs_price T=0", lambda: ins.bs_price(S, 22400, 0, 0.12, True)),
                     ("ideas.bs_delta T=0", lambda: ideas_opt.bs_delta(S, 22400, 0, 0.12, r, "CE")),
                     ("guide.bs_delta T=0", lambda: guide.bs_delta(S, 22400, 0, 0.12, r, "CE")),
                     ("guide.bs_theta T=0", lambda: guide.bs_theta_per_day(S, 22400, 0, 0.12, r, "CE")),
                     ("ideas.bs_delta vol=0", lambda: ideas_opt.bs_delta(S, 22400, 0.01, 0.0, r, "CE")),
                     ("insight.IV(None)", lambda: ins.implied_volatility(None, S, 22400, 0.01, True)),
                     ("ideas.implied_vol T=0", lambda: ideas_opt.implied_vol(150, S, 22400, 0, r, "CE")),
                     ("guide.years_between after close", lambda: guide.years_between(
                         __import__("datetime").datetime(2026, 10, 6, 15, 45, tzinfo=guide.IST), __import__("datetime").date(2026, 10, 6)))):
        try:
            print(f"   {name:34s} -> {fn()!r}")
        except Exception as exc:  # noqa: BLE001
            print(f"   {name:34s} -> RAISES {type(exc).__name__}: {exc}")

    # 3. IV round trip, incl. deep ITM / OTM and expiry day
    print("[iv] round trip true vol 0.13 (ideas.implied_vol / insight.implied_volatility):")
    for K in (21000, 22000, 22400, 22500, 22600, 23000, 24000):
        for tl in ("30min(expiry day 15:00)", "1d", "7d"):
            T = Ts[tl]
            for side in ("CE", "PE"):
                px = oracle(S, K, T, 0.13, r, side)["price"]
                a = ideas_opt.implied_vol(px, S, K, T, r, side)
                b = ins.implied_volatility(px, S, K, T, side == "CE")
                if px < 0.05 or a is None or b is None or abs(a - 0.13) > 1e-3 or abs(b / 100 - 0.13) > 1e-3:
                    print(f"   K={K} {side} {tl:24s} premium={px:9.3f} ideas={a} insight={b}")
    print("   (rows printed only where premium < 1 tick or inversion fails / differs > 0.1 vol pt)")

    # 4. dividend / forward mis-specification for NIFTY (q ~ 1.3 %): delta and price impact
    print("[forward] q=0 vs q=0.013 (NIFTY dividend yield, approximate) ATM 22500 CE, vol 0.13:")
    for tl in ("1d", "7d", "30d"):
        a, b = oracle(S, 22500, Ts[tl], 0.13, r, "CE"), oracle(S, 22500, Ts[tl], 0.13, r, "CE", q=0.013)
        print(f"   {tl:4s} price {a['price']:.2f} vs {b['price']:.2f}  delta {a['delta']:.4f} vs {b['delta']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
