"""M-004 measurement: CPU cost of the work IdeasService.staged_pass does ON the event loop (no await between symbols once bars are cached):
simulate_staged() per symbol on a full 375-bar 1-minute day, x symbols per fast pass. argv[1] = extracted mia/ ; argv[2] = symbols (default 210).
Synthetic bars (flat, and a breakout path that creates watch/idea/activation). This machine is NOT the 5070 Ti: report as an order-of-magnitude per core."""
import sys, time
sys.path.insert(0, sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 210
from orchestrator.tests.test_staged_alerts import scenario, minute_bars, PREV, CONTRACTS, at
from orchestrator.ideas.staged import simulate_staged, staged_defaults
params = staged_defaults()
flat = minute_bars({"09:15": 95.0})                       # nothing happens (the common case for most symbols)
brk = minute_bars({"09:15": 99.0, "09:41": 100.6})        # breakout path
prem = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5})
def bench(label, bars, opt):
    t = time.perf_counter()
    for _ in range(N): simulate_staged("X", PREV, bars, CONTRACTS, opt, params)
    d = time.perf_counter() - t; print(f"{label}: {1000*d/N:.1f} ms per symbol -> {d:.2f} s for {N} symbols (one fast pass, event loop blocked in these slices)")
bench("flat day  ", flat, lambda c: [])
bench("breakout  ", brk, lambda c: prem if c.strike == 105 else [])
