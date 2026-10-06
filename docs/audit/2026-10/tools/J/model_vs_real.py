"""Agent J: MODELLED option premium (Black-Scholes, 20-session realised vol x 1.15, r 6.5 %, expiry 15:30 IST) vs REAL
Kite option 1-minute closes for the same contract and minute. Own BS implementation; production Cache used only as a
read-only file loader. Run as root with the deployed venv:
  MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data /opt/marketmind/mia/.venv/bin/python model_vs_real.py [max_contracts]
"""
import math, sys, random, statistics as st, collections
from datetime import datetime, time, timedelta, timezone
sys.path.insert(0, "/mnt/d/Projects/MarketMind/mia")
from replay_lab.backtest import load_config, data_root  # noqa: E402
from replay_lab.backtest.data import Cache, nse_symbol  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
N = lambda x: 0.5 * math.erfc(-x / math.sqrt(2))  # noqa: E731


def bs(S, K, T, v, r, cp):
    if T <= 0 or v <= 0:
        return max(0.0, (S - K) if cp == "CE" else (K - S))
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    return S * N(d1) - K * math.exp(-r * T) * N(d2) if cp == "CE" else K * math.exp(-r * T) * N(-d2) - S * N(-d1)


def iv(price, S, K, T, r, cp):
    lo, hi = 0.01, 3.0
    if price <= bs(S, K, T, lo, r, cp) or price >= bs(S, K, T, hi, r, cp):
        return None
    for _ in range(60):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if bs(S, K, T, m, r, cp) < price else (lo, m)
    return (lo + hi) / 2


def rv(daily, session, n=20, mult=1.15):
    closes = [b.close for b in daily if b.session < session][-(n + 1):]
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 10:
        return None
    m = sum(rets) / len(rets)
    return min(max(math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1) * 252) * mult, 0.10), 1.20)


config = load_config()
cache = Cache(data_root(config), config)
cat = cache.contracts()
limit = int(sys.argv[1]) if len(sys.argv) > 1 else 400
allc = [c for u, cs in cat.items() for c in cs]
random.Random(5).shuffle(allc)
ratio = collections.defaultdict(list); ivr = collections.defaultdict(list); err = collections.defaultdict(list)
used = 0
under_cache, daily_cache = {}, {}
for c in allc:
    if used >= limit:
        break
    opt = cache.option_minutes(c.tradingsymbol)
    if not opt:
        continue
    sym = nse_symbol(c.underlying, config)
    if sym not in under_cache:
        under_cache[sym] = {b.ts: b for b in cache.bars("minute", sym) if b.ts >= opt[0].ts - timedelta(days=1)}
        daily_cache[sym] = cache.daily(sym)
    um, daily = under_cache[sym], daily_cache[sym]
    if not um:
        continue
    used += 1
    expiry = datetime.combine(c.expiry, time(15, 30), IST)
    vols = {}
    for i, b in enumerate(opt):
        if i % 5 or b.ts not in um or b.close <= 0.5:      # every 5th minute, ignore sub-Rs 0.5 premia
            continue
        s = um[b.ts].close
        if b.session not in vols:
            vols[b.session] = rv(daily, b.session)
        v = vols[b.session]
        if v is None:
            continue
        T = (expiry - (b.ts + timedelta(minutes=1))).total_seconds() / (365 * 86400)
        if T <= 0:
            continue
        model = bs(s, c.strike, T, v, 0.065, c.option_type)
        mny = (s / c.strike - 1) * (1 if c.option_type == "CE" else -1) * 100    # + = ITM
        bucket = ("IDX" if c.underlying in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY") else "STK",
                  c.option_type, "ITM>2" if mny > 2 else "ATM+-2" if mny >= -2 else "OTM2-5" if mny >= -5 else "OTM>5",
                  "dte<=7" if (c.expiry - b.session).days <= 7 else "dte8-30" if (c.expiry - b.session).days <= 30 else "dte>30")
        ratio[bucket].append(model / b.close)
        err[bucket].append(abs(model - b.close) / b.close)
        x = iv(b.close, s, c.strike, T, 0.065, c.option_type)
        if x:
            ivr[bucket].append(v / x)
print(f"contracts used {used}; buckets {len(ratio)}")
print("bucket | n | median model/real | p10..p90 model/real | median |err| % | median (proxy IV / market IV)")
tot = []
for k in sorted(ratio):
    r = sorted(ratio[k]); tot += r
    q = lambda p: r[min(len(r) - 1, int(p * len(r)))]  # noqa: E731
    print(f"{'/'.join(k):28s} | {len(r):6d} | {st.median(r):.3f} | {q(0.1):.3f}..{q(0.9):.3f} | {100*st.median(err[k]):.1f} | "
          f"{st.median(ivr[k]) if ivr[k] else float('nan'):.3f}")
tot.sort()
print(f"ALL n={len(tot)} median model/real {st.median(tot):.3f} p10 {tot[int(0.1*len(tot))]:.3f} p90 {tot[int(0.9*len(tot))]:.3f}")
