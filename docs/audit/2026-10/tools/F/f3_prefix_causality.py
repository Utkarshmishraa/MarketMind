"""Agent F: prefix-causality (future-read) test of the staged engine and the 5m intraday option signal.

Property tested: for every event E emitted at time t by a run over the FULL session, a run over only the bars that were
CLOSED at t (underlying and option, i.e. ts + 1 min <= t) must emit the same event (type, time, price). If a full-session run
emits something a prefix run cannot reproduce, the engine read a bar with timestamp > t (look-ahead).
The reverse check (prefix run emits an entry stage the full run does not) detects decisions on forming bars (F-002).

Synthetic data only (seeded random walks with injected breakouts); production params from config/ideas.yaml.
"""
import math
import random
import sys
from collections import Counter
from datetime import date, datetime, timedelta

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas.equity import DailyContext  # noqa: E402
from orchestrator.ideas.options import Contract, bs_price, find_intraday_signal  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402
from orchestrator.ideas.staged import simulate_staged  # noqa: E402

PARAMS = load_params()
STAGED = dict(PARAMS["staged"])
DAY = date(2026, 9, 30)
OPEN = datetime(2026, 9, 30, 9, 15, tzinfo=IST)


def session(seed):
    rnd = random.Random(seed)
    px, out = 1000.0, []
    drift_at = rnd.randint(20, 200)
    sign = rnd.choice([1, -1])
    for i in range(360):
        mu = sign * 0.0006 if drift_at <= i < drift_at + 60 else 0.0
        r = rnd.gauss(mu, 0.0012)
        o = px
        c = px * math.exp(r)
        h = max(o, c) * (1 + abs(rnd.gauss(0, 0.0005)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, 0.0005)))
        v = rnd.randint(500, 2000) * (4 if drift_at <= i < drift_at + 10 else 1)
        out.append(Bar(OPEN + timedelta(minutes=i), o, h, l, c, v))
        px = c
    return out


def contracts():
    out = []
    for k in range(-10, 11):
        strike = 1000 + 10 * k
        for side in ("CE", "PE"):
            out.append(Contract(f"X{strike}{side}", 10_000 + k * 2 + (side == "PE"), "X", date(2026, 10, 27),
                                float(strike), side, 100))
    return out


def option_series(under, c):
    yrs = lambda t: (datetime(2026, 10, 27, 15, 30, tzinfo=IST) - t).total_seconds() / (365 * 86400)  # noqa: E731
    p = lambda s, t: bs_price(s, c.strike, yrs(t), 0.25, 0.065, c.option_type)  # noqa: E731
    out = []
    for b in under:
        t = b.ts + timedelta(minutes=1)
        hi, lo = (p(b.high, t), p(b.low, t)) if c.option_type == "CE" else (p(b.low, t), p(b.high, t))
        out.append(Bar(b.ts, p(b.open, t), hi, lo, p(b.close, t), b.volume))
    return out


def prev_ctx(under):
    first = under[0].open
    return DailyContext("X", DAY - timedelta(days=1), first, first * 1.004, first * 0.996, first, 1e6, first, first,
                        first, first, 50.0, first * 0.012, 0.0, 1.0, 600_000.0, 100.0, first, first, first, first,
                        first, first, first, 0.0, 300)


def events(ideas):
    return {(e.type, e.at, e.price) for i in ideas for e in i.events}


ENTRY_STAGES = {"WATCHLIST", "IDEA", "ACTIVATED", "APPROACHING"}
stats = Counter()
problems = []
for seed in range(int(sys.argv[1]) if len(sys.argv) > 1 else 40):
    under = session(seed)
    cs = contracts()
    opts = {c.instrument_token: option_series(under, c) for c in cs}
    prev = prev_ctx(under)
    full = simulate_staged("X", prev, under, cs, lambda c: opts[c.instrument_token], STAGED)
    fev = events(full)
    stats["full_events"] += len(fev)
    for typ, at, price in sorted(fev, key=lambda e: e[1]):
        if typ not in ENTRY_STAGES:
            continue
        cut = lambda bars: [b for b in bars if b.ts + timedelta(minutes=1) <= at]  # noqa: E731
        pre = simulate_staged("X", prev, cut(under), cs, lambda c: cut(opts[c.instrument_token]), STAGED, now=at)
        stats["checked"] += 1
        if (typ, at, price) not in events(pre):
            problems.append(("FUTURE_READ?", seed, typ, at.strftime("%H:%M"), price))
    # reverse check: walk the session minute by minute as the live pass would (closed bars only, now = minute)
    seen = set()
    for m in range(1, 361, 1):
        now = OPEN + timedelta(minutes=m)
        cut = lambda bars: [b for b in bars if b.ts + timedelta(minutes=1) <= now]  # noqa: E731
        pre = simulate_staged("X", prev, cut(under), cs, lambda c: cut(opts[c.instrument_token]), STAGED, now=now)
        for e in events(pre):
            if e[0] in ENTRY_STAGES and e not in seen:
                seen.add(e)
                if e[1] > now:
                    stats["live_event_stamped_in_future"] += 1
                if e not in fev:
                    stats["live_entry_event_not_in_replay"] += 1
                    if len(problems) < 40:
                        problems.append(("LIVE_ONLY", seed, e[0], e[1].strftime("%H:%M"), e[2], "pass clock",
                                         now.strftime("%H:%M")))
    # 5m intraday option signal: prefix causality
    five = {}
    for b in under:
        five.setdefault(b.ts.replace(minute=b.ts.minute // 5 * 5), []).append(b)
    b5 = [Bar(k, g[0].open, max(x.high for x in g), min(x.low for x in g), g[-1].close, sum(x.volume for x in g))
          for k, g in sorted(five.items())]
    sig = find_intraday_signal(prev, b5, PARAMS)
    if sig is not None:
        stats["intraday_signals"] += 1
        t = sig.bar.ts + timedelta(minutes=5)
        sig2 = find_intraday_signal(prev, [b for b in b5 if b.ts + timedelta(minutes=5) <= t], PARAMS)
        if sig2 is None or sig2.bar.ts != sig.bar.ts or sig2.spot != sig.spot:
            problems.append(("INTRADAY_FUTURE_READ", seed, sig.bar.ts))

print(dict(stats))
print("problems:", len(problems))
for p in problems[:40]:
    print(" ", p)
