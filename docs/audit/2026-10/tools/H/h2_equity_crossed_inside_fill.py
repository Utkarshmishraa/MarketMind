"""Agent H: E2 equity ideas. find_trigger (equity.py:172-211) prices an entry at the trigger LEVEL whenever the 15m
bar opened inside and crossed it, and only applies the max_gap/EXTENDED check to the other branch. The live slow pass
only sees the bar after it closes (cache keeps closed bars), so the user is told 'entry = level' 15 minutes after the
cross, while the price may already be far beyond it. Deterministic, production functions only.
Run: python docs/audit/2026-10/tools/H/h2_equity_crossed_inside_fill.py
"""
import sys
from datetime import datetime, timedelta

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas.equity import DailyContext, EquitySetup, find_trigger, flash_levels  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

params = load_params()
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
ctx = DailyContext("ABC", D.date() - timedelta(days=1), 98, 100, 97, 99.5, 2e6, 99, 98, 96, 90, 62, 2.0, 0.5, 2.0,
                   1e6, 50.0, 100, 100, 100, 90, 90, 97, 100, 0.05, 300)
setup = EquitySetup("ABC", "BUY", "BREAKOUT", ctx.session, 100.0, 0.25, 70.0, ("test",), ctx)
bars = [Bar(D, 99.6, 99.9, 99.4, 99.8, 300000),
        Bar(D + timedelta(minutes=15), 99.9, 104.5, 99.8, 104.2, 900000)]   # opens below 100.1, closes +2.1 ATR beyond
res = find_trigger(setup, bars, params, 15)
print("max_gap_atr", params["equity"]["max_gap_atr"], "-> max distance", params["equity"]["max_gap_atr"] * ctx.atr)
print("trigger bar closes at", (bars[1].ts + timedelta(minutes=15)).strftime("%H:%M"), "close", bars[1].close)
print("find_trigger ->", None if res is None else res if isinstance(res, str) else
      {"entry": res.entry, "bar_close": res.bar.close, "gap_entry": res.gap_entry, "pace": res.volume_pace})
if not isinstance(res, str) and res is not None:
    target, stop = flash_levels("BUY", res.entry, ctx, params)
    print("flash target", target, "stop", stop, "| trigger-bar high", bars[1].high,
          "-> target already exceeded inside the trigger bar:" , bars[1].high >= target)
    print("distance of the alert's entry from the price when the alert can first be seen:",
          round(bars[1].close - res.entry, 2), "=", round((bars[1].close - res.entry) / ctx.atr, 2), "ATR",
          "(the non-crossed branch would have returned EXTENDED_SKIPPED beyond", params["equity"]["max_gap_atr"], "ATR)")
