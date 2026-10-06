"""X-deriv REAL-DATA oracle 2: flat-forward premium change of OTM NIFTY weekly options across intraday, weeknight and
non-trading (weekend/holiday) intervals, versus calendar-time and trading-time Black-76 predictions at constant IV.

Forward F from put-call parity (median over strikes of K + C - P) at the same minute, so no index spot is used.
Only OTM legs (PE with K < F, CE with K > F) and bars with volume > 0 at the sampled minute (+-2 min search).
Flat-forward realised change = B76(F0, K, T1, IV1) / P0 - 1 where IV1 is inverted at the later time: this removes the
forward move (first and second order) and keeps decay + IV change, which is what a buyer with flat spot experiences.
Calendar prediction = B76(F0, K, T1_cal, IV0) / P0 - 1 (what Agent B's weekend_decay.py computes).
Trading-time prediction: IV0 re-expressed in trading minutes (FO session 385 min, weekends/holidays zero variance).
Run (root pattern): python3 /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/X-deriv/otm_iv_decay.py
"""
import glob, json, math, statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

ROOT = "/opt/marketmind/mia/replay_lab/data/backtest/options_minute"
HOL = {date(2026, 9, 14), date(2026, 10, 2)}
EXP = {"O06": date(2026, 10, 6), "O13": date(2026, 10, 13)}
SESSION_MIN = 385
YEAR_MIN = 365 * 1440
TRD_YEAR_MIN = 250 * SESSION_MIN


def N(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def b76(F, K, T, v, call):
    if T <= 0 or v <= 0:
        return max(F - K, 0) if call else max(K - F, 0)
    s = v * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * s * s) / s
    d2 = d1 - s
    return F * N(d1) - K * N(d2) if call else K * N(-d2) - F * N(-d1)


def iv(p, F, K, T, call):
    lo, hi = 0.01, 3.0
    if not (b76(F, K, T, lo, call) < p < b76(F, K, T, hi, call)):
        return None
    for _ in range(80):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if b76(F, K, T, m, call) < p else (lo, m)
    return (lo + hi) / 2


def load():
    data = defaultdict(dict)
    for f in glob.glob(f"{ROOT}/NIFTY26O06*.json") + glob.glob(f"{ROOT}/NIFTY26O13*.json"):
        d = json.load(open(f))
        s = d["symbol"]
        for c in d["candles"]:
            data[(s[7:10], float(s[10:-2]), s[-2:])][c[0][:16]] = (float(c[4]), c[5])
    return data


def at(series, day, hhmm, need_vol):
    t0 = datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())
    for k in (0, -1, 1, -2, 2):
        m = (t0 + timedelta(minutes=k)).strftime("%Y-%m-%dT%H:%M")
        x = series.get(m)
        if x and (x[1] > 0 or not need_vol):
            return x[0]
    return None


def tmin_cal(day, hhmm, xd):
    return (datetime.combine(xd, datetime.strptime("15:40", "%H:%M").time())
            - datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())).total_seconds() / 60


def tmin_trd(day, hhmm, xd):
    h, m = map(int, hhmm.split(":"))
    left = 15 * 60 + 40 - (h * 60 + m)
    d = day + timedelta(days=1)
    while d <= xd:
        if d.weekday() < 5 and d not in HOL:
            left += SESSION_MIN
        d += timedelta(days=1)
    return left


def fwd(data, exp, day, hhmm):
    pr = []
    for (e, K, s), ser in data.items():
        if e == exp and s == "CE":
            c, p = at(ser, day, hhmm, False), at(data.get((e, K, "PE"), {}), day, hhmm, False)
            if c and p:
                pr.append(K + c - p)
    return statistics.median(pr) if len(pr) >= 3 else None


def main():
    data = load()
    sessions = sorted({date.fromisoformat(m[:10]) for v in data.values() for m in v})
    O, C = "09:30", "15:10"
    intervals = []
    for i, d in enumerate(sessions):
        intervals.append(("INTRADAY", d, O, d, C))
        if i + 1 < len(sessions):
            nd = sessions[i + 1]
            gap = (nd - d).days
            intervals.append(("WEEKNIGHT" if gap == 1 else "NONTRADING", d, C, nd, O))
    out = defaultdict(list)
    print("kind | exp | leg | from -> to | P0 | flat-fwd real % | cal-BS % | trd-BS % | IV0 -> IV1 | trd days left")
    for kind, d0, h0, d1, h1 in intervals:
        for exp, xd in EXP.items():
            if d1 >= xd:
                continue
            F0, F1 = fwd(data, exp, d0, h0), fwd(data, exp, d1, h1)
            if not (F0 and F1):
                continue
            for (e, K, side), ser in data.items():
                if e != exp:
                    continue
                call = side == "CE"
                if (call and K <= F0) or (not call and K >= F0):
                    continue  # OTM legs only
                p0, p1 = at(ser, d0, h0, True), at(ser, d1, h1, True)
                if not (p0 and p1) or p0 < 3:
                    continue
                c0, c1 = tmin_cal(d0, h0, xd) / YEAR_MIN, tmin_cal(d1, h1, xd) / YEAR_MIN
                v0, v1 = iv(p0, F0, K, c0, call), iv(p1, F1, K, c1, call)
                if not (v0 and v1):
                    continue
                real = b76(F0, K, c1, v1, call) / p0 - 1
                cal = b76(F0, K, c1, v0, call) / p0 - 1
                t0, t1 = tmin_trd(d0, h0, xd), tmin_trd(d1, h1, xd)
                vtr = v0 * math.sqrt(c0 / (t0 / TRD_YEAR_MIN))  # same total variance, trading clock
                trd = b76(F0, K, t1 / TRD_YEAR_MIN, vtr, call) / p0 - 1
                dte = round(t1 / SESSION_MIN, 1)
                out[(kind, exp)].append((real, cal, trd))
                out[(kind, "dte<=3" if dte <= 3 else "dte>3")].append((real, cal, trd))
                print(f"{kind:10s} | {exp} | {int(K)}{side} | {d0}T{h0} -> {d1}T{h1} | {p0:7.2f} | {100*real:6.1f} | {100*cal:6.1f} | {100*trd:6.1f} | {100*v0:5.1f} -> {100*v1:5.1f} | {dte}")
    print("\nSummary: mean (median) flat-forward premium change, %")
    for k in sorted(out):
        xs = out[k]
        f = lambda i: f"{100*statistics.mean(x[i] for x in xs):6.1f} ({100*statistics.median(x[i] for x in xs):6.1f})"
        print(f"{k[0]:10s} {k[1]:6s} n={len(xs):3d} | real {f(0)} | cal-BS {f(1)} | trd-BS {f(2)} | real/cal {statistics.mean(x[0] for x in xs)/statistics.mean(x[1] for x in xs):5.2f} | real/trd {statistics.mean(x[0] for x in xs)/statistics.mean(x[2] for x in xs):5.2f}")


if __name__ == "__main__":
    main()
