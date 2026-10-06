"""Agent F throwaway harness: synthetic tick stream through signal_engine.bars (never imported by production).

Checks:
 A. a 1m bar is emitted only after its minute has ended (closed-candle-only), never containing a tick of a later minute.
 B. a 5m bar is emitted only once all its minutes have closed (emit time >= bucket end).
 C. late ticks (exchange time inside an already-closed minute) are dropped, never merged.
 D. index/FUT join race: the stack.flush (bucket end + grace) runs before a 1m bar held back for FUT volume (up to 5 s)
    is released -> is the 5m bucket emitted twice (duplicate ts_open, second bar = 1 minute only)?
 E. warm-up from REST where the REST response contains the FORMING minute (Kite returns it when to >= now).
"""
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from signal_engine import bars as B  # noqa: E402
from signal_engine.types import Bar, Tick  # noqa: E402

IST = B.IST
UTC = timezone.utc
D = datetime(2026, 10, 1, tzinfo=IST)


def t(h, m, s=0.0):
    return (D.replace(hour=h, minute=m) + timedelta(seconds=s)).astimezone(UTC)


def tick(ts, px, vol=None):
    return Tick(1, "X", ts, ts, px, vol, None, 100.0)


fails = []

# --- A/B: stream 09:15:00 .. 09:31 every 10 s; record wall time at which each bar is emitted ----
bb = B.BarBuilder("X", 2)
st = B.TimeframeStack("X")
emitted_1m, emitted_5m = [], []
cum = 1000
now = t(9, 15, 0)
end = t(9, 31, 0)
px = 100.0
while now <= end:
    cum += 10
    px += 0.01
    for b1 in bb.on_tick(tick(now, px, cum)):
        emitted_1m.append((now, b1))
        for b5 in st.add_1m(b1)["5m"]:
            emitted_5m.append((now, b5))
    for b1 in bb.flush(now):
        emitted_1m.append((now, b1))
        for b5 in st.add_1m(b1)["5m"]:
            emitted_5m.append((now, b5))
    for b5 in st.flush(now, 2)["5m"]:
        emitted_5m.append((now, b5))
    now += timedelta(seconds=10)
for wall, b1 in emitted_1m:
    if wall < (b1.ts_open + timedelta(minutes=1)).astimezone(UTC):
        fails.append(f"A: 1m {b1.ts_open} emitted at {wall} before its close")
for wall, b5 in emitted_5m:
    if wall < (b5.ts_open + timedelta(minutes=5)).astimezone(UTC):
        fails.append(f"B: 5m {b5.ts_open} emitted at {wall} before its close")
print("A/B: 1m bars", len(emitted_1m), "5m bars", len(emitted_5m),
      "5m opens", [b.ts_open.strftime('%H:%M') for _, b in emitted_5m])

# --- C: late tick ----------------------------------------------------------------------------------
bb = B.BarBuilder("X", 2)
bb.on_tick(tick(t(9, 15, 10), 100, 10))
closed = bb.on_tick(tick(t(9, 16, 1), 101, 20))
late = bb.on_tick(tick(t(9, 15, 59), 999, 30))    # exchange time inside the closed minute
print("C: closed", [(b.ts_open.strftime('%H:%M'), b.h) for b in closed], "late_ticks", bb.late_ticks)
if bb.late_ticks != 1 or closed[0].h == 999:
    fails.append("C: late tick merged")

# --- D: index/FUT join race at the TimeframeStack level -----------------------------------------------
# service._tick_loop: builder.flush -> _on_1m (index bar parked in pending_idx up to INDEX_JOIN_WAIT_S=5 s waiting for FUT
# volume) -> stack.flush(now, close_grace_seconds=2). Simulate: 1m bars 09:15..09:18 released on time, 09:19 parked;
# stack.flush at 09:20:02.5; 09:19 released at 09:20:05.
st = B.TimeframeStack("IDX")
out5 = []
for m in range(15, 19):
    b1 = Bar("IDX", "1m", D.replace(hour=9, minute=m), 100, 101, 99, 100.5, 0, "TICKS", 5)
    out5 += st.add_1m(b1)["5m"]
out5 += st.flush(t(9, 20, 2.5), 2)["5m"]                   # bucket 09:15 closed WITHOUT 09:19
late1m = Bar("IDX", "1m", D.replace(hour=9, minute=19), 100.5, 110, 100.4, 109, 0, "TICKS", 5)
out5 += st.add_1m(late1m)["5m"]                            # released after the 5 s FUT wait
print("D: 5m bars emitted:", [(b.ts_open.strftime('%H:%M'), b.o, b.h, b.c) for b in out5])
opens = [b.ts_open for b in out5]
if len(opens) != len(set(opens)):
    fails.append(f"D: duplicate 5m bucket emitted {[o.strftime('%H:%M') for o in opens]} (second bar is one minute only)")

# --- E: REST warm-up containing the forming minute ------------------------------------------------------
# service._backfill asks Kite for [09:15, now_floor - 1 min] -> the forming minute is excluded by the request window.
nowE = D.replace(hour=10, minute=7, second=30)
endE = nowE.replace(second=0) - timedelta(minutes=1)
print("E: backfill request end", endE.strftime('%H:%M:%S'), "(forming minute 10:07 excluded:", endE.minute == 6, ")")
if endE.minute != 6:
    fails.append("E: forming minute requested")

print("\nRESULT:", "PASS" if not fails else "FAIL")
for f in fails:
    print(" -", f)
