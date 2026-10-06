"""Agent H: E4 staged 'above' path. After a WATCHLIST forms (break of PDH held 15 min), plan_idea (staged.py:198-227)
looks ONLY at the option premium: a >= 6% pullback from the running premium high, then entry = last completed 5m premium
high + tick. Nothing re-checks the underlying afterwards: once posted, the IDEA stays PENDING (approvable, activatable
on any premium print >= entry) until staged.idea_expiry even while the underlying sits below PDH and below the idea's
own underlying_invalidation level. Production simulate_staged on a synthetic session; premium = Black-Scholes of the
synthetic spot (IV 30%).
Run: python docs/audit/2026-10/tools/H/h4_staged_idea_after_failed_break.py
"""
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas import staged  # noqa: E402
from orchestrator.ideas.equity import DailyContext  # noqa: E402
from orchestrator.ideas.options import Contract, bs_price  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

p = load_params()["staged"]
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
PDH, ATR = 101.0, 2.0
prev = DailyContext("XYZ", D.date() - timedelta(days=1), 99, PDH, 97, 100, 1e6, 100, 100, 100, 100, 50, ATR, 0, 1.0,
                    1e6, 100.0, PDH, PDH, PDH, 97, 97, 97, PDH, 0.0, 300)
EXP = date(2026, 10, 27)
contracts = [Contract(f"XYZ{k}CE", 9000 + k, "XYZ", EXP, float(k), "CE", 500) for k in (100, 102, 104)]


def spot(m: int) -> float:
    if m < 30:
        return 100.5                       # 09:15-09:44 below PDH
    if m < 60:
        return 101.6                       # 09:45-10:14 above PDH and VWAP: WATCHLIST after 15 min hold
    if m < 75:
        return 101.6 - 0.12 * (m - 59)     # 10:15-10:29 the break fails: down to ~99.8 (below PDH)
    if m < 90:
        return 99.8                        # 10:30-10:44 below PDH
    return 99.8                            # 10:45+ stays below PDH and below the idea's underlying invalidation


def prem(c: Contract, s: float, ts: datetime) -> float:
    yrs = (datetime.combine(c.expiry, datetime.min.time(), IST).replace(hour=15, minute=30) - ts).total_seconds() / 31536000
    return round(bs_price(s, c.strike, yrs, 0.30, 0.065, "CE"), 2)


N = 150
under = []
for m in range(N):
    s0, s1 = spot(m - 1) if m else spot(0), spot(m)
    vol = 5000 if 30 <= m < 35 else 1000
    under.append(Bar(D + timedelta(minutes=m), s0, max(s0, s1) + 0.02, min(s0, s1) - 0.02, s1, vol))


def option_bars(c: Contract):
    out = []
    for m in range(N):
        ts = D + timedelta(minutes=m)
        o, cl = prem(c, under[m].open, ts), prem(c, under[m].close, ts)
        out.append(Bar(ts, o, max(o, cl) + 0.01, min(o, cl) - 0.01, cl, 100))
    return out


ideas = staged.simulate_staged("XYZ", prev, under, contracts, option_bars, p, now=D + timedelta(minutes=N))
by_min = {b.ts + timedelta(minutes=1): b.close for b in under}
for idea in ideas:
    print(idea.family, idea.status, "underlying_invalidation", idea.underlying_invalidation)
    for e in idea.events:
        u = by_min.get(e.at)
        print(f"  {e.type:10s} {e.at:%H:%M} premium {e.price:6.2f} | underlying close {u} | PDH {PDH} |"
              f" below PDH: {u is not None and u < PDH} | below invalidation: "
              f"{u is not None and idea.underlying_invalidation is not None and u < idea.underlying_invalidation}")

for idea in ideas:
    posted = next((e.at for e in idea.events if e.type == "IDEA"), None)
    if posted and idea.underlying_invalidation:
        bad = [t for t, c in sorted(by_min.items()) if t >= posted and c < idea.underlying_invalidation]
        print(f"pass clock {D + timedelta(minutes=N):%H:%M}: idea status {idea.status}; minutes after the IDEA with the underlying"
              f" below its own invalidation {idea.underlying_invalidation}: {len(bad)} (first {bad[0]:%H:%M})" if bad else "none")
        print("no event cancels it before staged.idea_expiry", p["idea_expiry"], "; exits.underlying_invalidation.enabled =",
              load_params()["exits"]["underlying_invalidation"]["enabled"], "(and it applies only to ACTIVE ideas)")
