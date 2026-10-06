"""Agent B REAL-DATA study: does a correct NIFTY move make the option trade profitable? (audit tool, read-only)

Data (read-only, inside WSL as root): replay_lab/data/backtest/options_minute/NIFTY26O06*.json (Kite historical
1-minute LTP bars, expiry 2026-10-06) and backtest/minute/NIFTY_50/2026.json.gz (index 1-minute bars).
No bid/ask exists in these files, so the spread is MODELLED from config/costs.yaml fallback (0.5 % of premium per
side, min 0.05) and statutory charges are computed with costs.yaml rates for ONE lot of 65.

Run: wsl -d Ubuntu-22.04 -u root -- python3 /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/B/real_chain_study.py
"""
from __future__ import annotations

import glob
import gzip
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

ROOT = "/opt/marketmind/mia/replay_lab/data/backtest"
IST = timezone(timedelta(hours=5, minutes=30))
EXPIRY = date(2026, 10, 6)
LOT = 65
R = 0.065
HOLIDAYS = {"2026-10-02"}  # Gandhi Jayanti (NSE holiday list 2026; also absent from the index bars, checked below)


def ncdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2.0))


def bs(S, K, T, v, call):
    if T <= 0 or v <= 0:
        return max(S - K, 0.0) if call else max(K - S, 0.0)
    sq = v * math.sqrt(T)
    d1 = (math.log(S / K) + (R + 0.5 * v * v) * T) / sq
    d2 = d1 - sq
    return S * ncdf(d1) - K * math.exp(-R * T) * ncdf(d2) if call else K * math.exp(-R * T) * ncdf(-d2) - S * ncdf(-d1)


def iv(price, S, K, T, call):
    lo, hi = 0.005, 3.0
    if not (bs(S, K, T, lo, call) < price < bs(S, K, T, hi, call)):
        return None
    for _ in range(70):
        mid = (lo + hi) / 2
        if bs(S, K, T, mid, call) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def costs_per_unit(buy, sell):
    slip = max(buy * 0.005, 0.05) + max(sell * 0.005, 0.05)
    exch = (buy + sell) * 0.0003553
    sebi = (buy + sell) * 10 / 1e7
    stt = sell * 0.0015
    stamp = buy * 0.00003
    brokerage = 40.0 / LOT
    gst = 0.18 * (exch + sebi + brokerage)
    return slip + exch + sebi + stt + stamp + brokerage + gst


def ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def trading_days_to_expiry(day: date) -> int:
    n, d = 0, day
    while d < EXPIRY:
        d += timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in HOLIDAYS:
            n += 1
    return n


def main():
    spot = {}
    for path in ("/opt/marketmind/mia/replay_lab/data/minute_history/minute/NIFTY_50.json",
                 "/opt/marketmind/mia/replay_lab/data/history/NIFTY_50_minute.json"):
        try:
            raw = json.load(open(path))
        except OSError:
            continue
        rows = raw.get("candles") if isinstance(raw, dict) else raw
        for c in rows or []:
            if isinstance(c, list) and str(c[0]) >= "2026-09-10":
                spot.setdefault(ts(str(c[0]).replace(" ", "T")), c[4])
        print("index source", path, "rows in window so far", len(spot))
    sessions = sorted({t.date() for t in spot})
    print("index sessions in window:", [d.isoformat() for d in sessions])
    opts, seen = [], set()
    for f in sorted(glob.glob(f"{ROOT}/options_minute/NIFTY26O06*.json") + glob.glob("/opt/marketmind/mia/replay_lab/data/universe/options_minute/NIFTY26O06*.json")):
        d = json.load(open(f))
        if d["symbol"] in seen:
            continue
        seen.add(d["symbol"])
        bars = {ts(c[0]): (c[4], c[5]) for c in d["candles"]}
        opts.append((float(d.get("strike") or d["symbol"][10:-2]), d.get("option_type") or d["symbol"][-2:], bars))
    print("contracts:", len(opts), "strikes", sorted({o[0] for o in opts}))

    horizons = [15, 30, 60, 120]
    buckets = [(0, 10), (10, 25), (25, 50), (50, 100), (100, 1e9)]
    agg = defaultdict(lambda: [0, 0, 0])  # n, gross<=0, net<=0
    flat = defaultdict(list)               # (dte,H) -> (realised change %, BS calendar theta %, trading-time theta %)
    for strike, side, bars in opts:
        call = side == "CE"
        sign = 1 if call else -1
        for day in sessions:
            if day >= EXPIRY:
                continue
            dte = trading_days_to_expiry(day)
            start = datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=30)
            while start.time() <= datetime.strptime("14:30", "%H:%M").time():
                s0 = spot.get(start)
                o0 = bars.get(start)
                if s0 and o0 and o0[1] > 0 and o0[0] >= 5:
                    mny = (s0 - strike) * sign          # >0 = ITM by that many points
                    group = ("ITM0-100(system index)" if 0 <= mny < 100 else "OTM0-100" if -100 < mny < 0
                             else "ITM100-250" if 100 <= mny < 250 else None)
                    for H in horizons:
                        end = start + timedelta(minutes=H)
                        if end.time() > datetime.strptime("15:25", "%H:%M").time():
                            continue
                        s1, o1 = spot.get(end), bars.get(end)
                        if not (s1 and o1 and o1[1] > 0) or group is None:
                            continue
                        fav = (s1 - s0) * sign
                        gross = o1[0] - o0[0]
                        net = gross - costs_per_unit(o0[0], o1[0])
                        if fav > 0:
                            b = next(bk for bk in buckets if bk[0] < fav <= bk[1])
                            for key in ((group, H, b), (group, H, "all"), (group, f"dte{dte}", b)):
                                a = agg[key]
                                a[0] += 1
                                a[1] += gross <= 0
                                a[2] += net <= 0
                        if abs(s1 - s0) <= 3 and group == "ITM0-100(system index)":
                            T0 = (datetime.combine(EXPIRY, datetime.min.time(), IST).replace(hour=15, minute=30) - start).total_seconds() / (365 * 86400)
                            v = iv(o0[0], s0, strike, T0, call)
                            if v:
                                cal = bs(s0, strike, T0 - H / (365 * 1440), v, call) - bs(s0, strike, T0, v, call)
                                # trading-time: remaining variance spread over remaining trading minutes (375/session)
                                rem_min = dte * 375 + (datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30) - start).total_seconds() / 60 - 375 * 0
                                frac = H / rem_min if rem_min > H else 1
                                trd = bs(s0, strike, T0 * (1 - frac), v, call) - bs(s0, strike, T0, v, call)
                                flat[(dte, H)].append((100 * gross / o0[0], 100 * cal / o0[0], 100 * trd / o0[0]))
                start += timedelta(minutes=5)

    print("\n== Favourable underlying move, option LTP P&L (REAL premiums; spread MODELLED 0.5%/side + costs.yaml charges) ==")
    print("group | horizon | favourable move (pts) | n | gross<=0 | net<=0 (after spread+costs)")
    for key in sorted(agg, key=str):
        g, H, b = key
        n, g0, n0 = agg[key]
        if n >= 10:
            bl = b if b == "all" else f"{b[0]}-{'inf' if b[1] > 1e8 else int(b[1])}"
            print(f"{g:24s} | {H!s:6s} | {bl:8s} | {n:5d} | {100 * g0 / n:5.1f}% | {100 * n0 / n:5.1f}%")

    print("\n== Flat spot (|dS|<=3 pts) premium change vs BS theta, ITM0-100 group ==")
    print("dte(trading) | H min | n | realised mean % | BS calendar-time theta % | BS trading-time theta %")
    for key in sorted(flat):
        xs = flat[key]
        if len(xs) >= 5:
            m = lambda i: sum(x[i] for x in xs) / len(xs)
            print(f"{key[0]:3d} | {key[1]:4d} | {len(xs):4d} | {m(0):7.2f} | {m(1):7.2f} | {m(2):7.2f}")


if __name__ == "__main__":
    main()
