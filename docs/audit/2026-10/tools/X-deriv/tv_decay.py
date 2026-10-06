"""X-deriv (final cross-exam) REAL-DATA oracle: model-free ATM time-value decay of NIFTY weeklies, intraday vs overnight vs weekend.

Independent of Agent B's method: no index spot, no IV inversion. Forward F at each minute = median over strikes of K + C - P
(put-call parity, discount ignored: < 0.1 pt for <= 8 days). Time value at strike K = C + P - |F - K| (straddle minus intrinsic
of the forward). ATM TV(t) = linear interpolation of TV(K) at K = F. Measures decay without any pricing model; spot moves enter
only at second order (gamma) through interpolation.
Data (read-only): replay_lab/data/backtest/options_minute/NIFTY26O06*, NIFTY26O13* (Kite 1-minute LTP closes).
Run (root pattern): python3 /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/X-deriv/tv_decay.py
"""
import glob, json, math, statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

ROOT = "/opt/marketmind/mia/replay_lab/data/backtest/options_minute"
HOL = {date(2026, 9, 14), date(2026, 10, 2)}  # 14 Sep: no bars in data (checked below); 2 Oct NSE holiday
EXP = {"O06": date(2026, 10, 6), "O13": date(2026, 10, 13)}
SESSION_MIN = 385  # FO 09:15-15:40 after 3 Aug 2026


def load():
    data = defaultdict(dict)  # (exp, strike, side) -> {minute_str: close}
    for f in glob.glob(f"{ROOT}/NIFTY26O06*.json") + glob.glob(f"{ROOT}/NIFTY26O13*.json"):
        d = json.load(open(f))
        sym = d["symbol"]
        key = (sym[7:10],float(sym[10:-2]), sym[-2:])
        for c in d["candles"]:
            data[key][c[0][:16]] = float(c[4])
    return data


def atm_tv(data, exp, minute):
    strikes = sorted({k[1] for k in data if k[0] == exp})
    pairs = []
    for K in strikes:
        c, p = data.get((exp, K, "CE"), {}).get(minute), data.get((exp, K, "PE"), {}).get(minute)
        if c and p:
            pairs.append((K, c, p))
    if len(pairs) < 3:
        return None
    F = statistics.median(K + c - p for K, c, p in pairs)
    tv = [(K, c + p - abs(F - K)) for K, c, p in pairs]
    for (k0, v0), (k1, v1) in zip(tv, tv[1:]):
        if k0 <= F <= k1:
            return F, v0 + (v1 - v0) * (F - k0) / (k1 - k0)
    return None  # forward outside the strike band


def trading_minutes_left(day, hhmm, expiry, sessions):
    h, m = map(int, hhmm.split(":"))
    left = (15 * 60 + 40) - (h * 60 + m)
    d = day + timedelta(days=1)
    while d <= expiry:
        if d.weekday() < 5 and d not in HOL:
            left += SESSION_MIN
        d += timedelta(days=1)
    return left


def cal_minutes_left(day, hhmm, expiry):
    t = datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())
    return (datetime.combine(expiry, datetime.strptime("15:40", "%H:%M").time()) - t).total_seconds() / 60


def main():
    data = load()
    sessions = sorted({date.fromisoformat(m[:10]) for v in data.values() for m in v})
    print("sessions with option bars:", [d.isoformat() for d in sessions])
    for exp in EXP:
        fs = []
        for d in sessions:
            m = f"{d.isoformat()}T15:10"
            pr = [K + data[(exp, K, 'CE')][m] - data[(exp, K, 'PE')][m] for (e, K, s) in data
                  if e == exp and s == 'CE' and m in data[(e, K, 'CE')] and m in data.get((e, K, 'PE'), {})]
            if pr:
                fs.append(f"{d.strftime('%m-%d')}:{statistics.median(pr):.0f}")
        print(f"forward at 15:10, {exp} (strike band 22450-22700):", " ".join(fs))
    T_OPEN, T_CLOSE = "09:30", "15:10"  # 15:10: before the 15:15 CAS freeze of spot (irrelevant here, kept for comparability)
    rows = []
    for exp, xd in EXP.items():
        prev = None
        for d in sessions:
            if d >= xd:
                break
            o = atm_tv(data, exp, f"{d.isoformat()}T{T_OPEN}")
            c = atm_tv(data, exp, f"{d.isoformat()}T{T_CLOSE}")
            if o and c:
                tr_o, tr_c = trading_minutes_left(d, T_OPEN, xd, sessions), trading_minutes_left(d, T_CLOSE, xd, sessions)
                ca_o, ca_c = cal_minutes_left(d, T_OPEN, xd), cal_minutes_left(d, T_CLOSE, xd)
                rows.append(("INTRADAY", exp, d, d, o[1], c[1], abs(c[0] - o[0]),
                             math.sqrt(tr_c / tr_o) - 1, math.sqrt(ca_c / ca_o) - 1))
            if prev and o:
                pd, pc = prev
                gap = (d - pd).days
                kind = "WEEKNIGHT" if gap == 1 else f"NONTRADING_{gap}d"
                tr0, tr1 = trading_minutes_left(pd, T_CLOSE, xd, sessions), trading_minutes_left(d, T_OPEN, xd, sessions)
                ca0, ca1 = cal_minutes_left(pd, T_CLOSE, xd), cal_minutes_left(d, T_OPEN, xd)
                rows.append((kind, exp, pd, d, pc[1], o[1], abs(o[0] - pc[0]),
                             math.sqrt(tr1 / tr0) - 1, math.sqrt(ca1 / ca0) - 1))
            prev = (d, c) if c else None
    print("\nATM time value (model-free, Rs) change; predicted change for ATM TV ~ sqrt(T): trading-time vs calendar-time")
    print("kind | exp | from -> to | TV0 -> TV1 | real % | pred trading % | pred calendar % | |dF| pts | dte_to(trading days)")
    agg = defaultdict(list)
    for kind, exp, a, b, tv0, tv1, dF, ptr, pca in rows:
        dte = sum(1 for k in range(1, (EXP[exp] - b).days + 1)
                  if (b + timedelta(days=k)).weekday() < 5 and (b + timedelta(days=k)) not in HOL)
        real = tv1 / tv0 - 1
        print(f"{kind:14s} | {exp} | {a} -> {b} | {tv0:7.2f} -> {tv1:7.2f} | {100*real:6.1f} | {100*ptr:6.1f} | {100*pca:6.1f} | {dF:5.0f} | {dte}")
        agg[kind.split('_')[0]].append((real, ptr, pca, dF))
    print("\nSummary (mean real vs predictions; rows with |dF| <= 60 pts only, to limit gamma/IV-skew contamination)")
    for k, xs in agg.items():
        ys = [x for x in xs if x[3] <= 60]
        if ys:
            m = lambda i: 100 * statistics.mean(y[i] for y in ys)
            print(f"{k:11s} n={len(ys):2d} real {m(0):6.1f} %  trading-time {m(1):6.1f} %  calendar {m(2):6.1f} %")


if __name__ == "__main__":
    main()
