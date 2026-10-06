"""W6 oracle (T-376): independent FIFO and weighted-average-cost P&L on partial fills, compared with the COMMITTED
fills_basis.build_legs (read-only import from a `git archive HEAD` copy passed as argv[1]). Synthetic fills only.

Reference: for a contract that ends FLAT the total realised P&L is method-independent (sum of sell value - sum of buy
value). FIFO vs average cost only changes how realised/unrealised is split while a remainder is open; Zerodha's Kite
positions screen uses the average of the day's buys/sells (Kite Connect positions docs: buy_price/sell_price/
average_price), Console tradewise P&L uses FIFO (support.zerodha.com: "How is P&L calculated on Console" — UNVERIFIED
text, page not opened in this pass).
Usage: python fifo_oracle.py <path-to-HEAD-copy>/mia
"""
import random
import sys
from collections import deque
from datetime import datetime, timedelta, timezone

sys.path.insert(0, sys.argv[1])
from trade_tracker import fills_basis as fb  # noqa: E402

T0 = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)


def mk(seq):
    return [{"trade_id": f"{i:08d}", "symbol": "SYN26OCT100CE", "exchange": "NFO", "product": "MIS", "side": s,
             "quantity": q, "price": p, "at": (T0 + timedelta(seconds=10 * i)).isoformat()}
            for i, (s, q, p) in enumerate(seq)]


def fifo(seq):
    """signed-position FIFO across flips: returns realised, open qty (signed), open lots."""
    lots, realised = deque(), 0.0
    for s, q, p in seq:
        sq = q if s == "BUY" else -q
        while sq and lots and (lots[0][0] > 0) != (sq > 0):
            m = min(abs(sq), abs(lots[0][0]))
            sign = 1 if lots[0][0] > 0 else -1
            realised += sign * (p - lots[0][1]) * m
            lots[0][0] -= sign * m
            sq += sign * m
            if not lots[0][0]:
                lots.popleft()
        if sq:
            lots.append([sq, p])
    return round(realised, 2), sum(l[0] for l in lots), list(lots)


def avg_cost(seq):
    pos, avg, realised = 0, 0.0, 0.0
    for s, q, p in seq:
        sq = q if s == "BUY" else -q
        if pos == 0 or (pos > 0) == (sq > 0):
            avg = (avg * abs(pos) + p * abs(sq)) / (abs(pos) + abs(sq))
            pos += sq
            continue
        m = min(abs(sq), abs(pos))
        realised += (1 if pos > 0 else -1) * (p - avg) * m
        pos += (1 if sq > 0 else -1) * m
        rest = abs(sq) - m
        if rest:
            pos, avg = (rest if sq > 0 else -rest), p
        elif pos == 0:
            avg = 0.0
    return round(realised, 2), pos, avg


def prod(seq):
    legs = fb.build_legs(mk(seq))
    out = [l for ls in legs.values() for l in ls]
    return round(sum(l["realised"] for l in out), 2), out


print("1) Worked partial-fill case: BUY 130@100, BUY 65@90, SELL 65@110, LTP 105")
seq = [("BUY", 130, 100.0), ("BUY", 65, 90.0), ("SELL", 65, 110.0)]
f, a, (pr, legs) = fifo(seq), avg_cost(seq), prod(seq)
leg = legs[-1]
print("  FIFO realised", f[0], "open", f[1], "| AVG realised", a[0], "avg", round(a[2], 4),
      "| production realised", pr, "open_avg", leg["open_avg"], "unrealised@105", fb.unrealised(leg, 105.0))
print("  FIFO unrealised@105", round(sum(q * (105 - p) for q, p in f[2]), 2),
      "| AVG unrealised@105", round(a[1] * (105 - a[2]), 2), "-> totals equal:",
      round(f[0] + sum(q * (105 - p) for q, p in f[2]), 2), round(a[0] + a[1] * (105 - a[2]), 2))

print("2) Randomised: 5000 sequences incl. flips; production vs independent FIFO; flat => method-independent")
random.seed(376)
bad_fifo = bad_flat = flats = 0
for _ in range(5000):
    seq = [(random.choice(["BUY", "SELL"]), random.choice([65, 130, 195]), round(random.uniform(5, 200) / 0.05) * 0.05)
           for _ in range(random.randint(1, 8))]
    f, a = fifo(seq), avg_cost(seq)
    pr, legs = prod(seq)
    if abs(pr - f[0]) > 0.011:
        bad_fifo += 1
    if f[1] == 0:
        flats += 1
        cash = round(sum((p * q if s == "SELL" else -p * q) for s, q, p in seq), 2)
        if abs(pr - cash) > 0.011 or abs(a[0] - cash) > 0.011:
            bad_flat += 1
print(f"  production != oracle FIFO: {bad_fifo}/5000 ; flat sequences {flats}, flat realised != cash balance: {bad_flat}")

print("3) Duplicate fill (same trade_id delivered twice) -> build_legs has no dedupe")
seq = [("BUY", 65, 100.0), ("SELL", 65, 120.0)]
fills = mk(seq)
legs = fb.build_legs(fills + [dict(fills[1])])
print("  legs:", [(l["status"], l["side"], l["opened_qty"], l["realised"]) for ls in legs.values() for l in ls])

print("4) Carry price derivation (Kite net average blends carry + today's opening fills)")
day = [{"side": "BUY", "quantity": 65, "price": 120.0}]
print("  carry 65 @100, add 65 @120, Kite net avg 110 ->", fb.carry_price(65, 110.0, day))
print("  flat contract, carry 65 BUY, sold 65 @130 today, Kite realised (whole contract) 1950 ->",
      fb.carry_price(65, None, [{"side": "SELL", "quantity": 65, "price": 130.0}], 1950.0))
print("  same but Kite realised measured vs previous close 115 (M2M convention, 975) ->",
      fb.carry_price(65, None, [{"side": "SELL", "quantity": 65, "price": 130.0}], 975.0))
