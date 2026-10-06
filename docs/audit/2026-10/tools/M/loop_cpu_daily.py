"""M-004 measurement 2: slow_pass() calls daily_contexts(symbol, daily)[-1] for every F&O symbol (service.py ~ line 520) inside a loop with no
await, on the event loop, every slow pass (5 min). Cost per call on 450 synthetic daily bars (the daily history length refresh_daily stores)."""
import sys, time, math, random
sys.path.insert(0, sys.argv[1])
from datetime import date, datetime, timedelta
from orchestrator.ideas.equity import daily_contexts
from orchestrator.ideas.series import Bar, IST
random.seed(1); bars=[]; px=1000.0; d=date(2025,1,1)
while len(bars) < 450:
    d += timedelta(days=1)
    if d.weekday() >= 5: continue
    o=px; px*=1+random.gauss(0,0.01); h=max(o,px)*1.004; l=min(o,px)*0.996
    bars.append(Bar(datetime.combine(d, datetime.min.time().replace(hour=9, minute=15), IST), o, h, l, px, 1e6))
try: sess = [b.session for b in bars]
except Exception as e: print('Bar has no .session?', e)
t=time.perf_counter(); n=60
for _ in range(n): daily_contexts("X", bars)
d=(time.perf_counter()-t)/n
print(f"daily_contexts on 450 bars: {1000*d:.1f} ms per call -> {d*200:.1f} s contiguous event-loop time for ~200 F&O symbols per slow pass")
