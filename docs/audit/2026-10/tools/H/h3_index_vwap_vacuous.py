"""Agent H: A-001/C-002 propagation into E4 (staged NIFTY). With the index token's zero volume, find_watch's VWAP
filter (staged.py:162-177, require_vwap_side: true) compares the close with itself, so it always passes and the
WATCHLIST reason prints the close as "session VWAP". find_approaching / find_breakout_at need volume and can never fire
for the index. Production functions, synthetic bars with volume 0 (as in 0 of 25,125 real NIFTY bars, C-002).
Run: python docs/audit/2026-10/tools/H/h3_index_vwap_vacuous.py
"""
import sys
from datetime import datetime, timedelta

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas import staged  # noqa: E402
from orchestrator.ideas.equity import DailyContext  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

p = load_params()["staged"]
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
PDH = 25000.0
prev = DailyContext("NIFTY 50", D.date() - timedelta(days=1), 24900, PDH, 24800, 24950, 0, 1, 1, 1, 1, 50, 120.0, 0, None,
                    None, None, PDH, PDH, PDH, 24800, 24800, 24800, PDH, 0.0, 300)
# Open above PDH and FALL steadily while staying above it: a VWAP with any roughly uniform volume would sit above the
# later closes, so 'close >= VWAP' would be False; with zero volume the code uses the close itself and passes.
bars = [Bar(D + timedelta(minutes=i), 25400 - 7 * i, 25405 - 7 * i, 25390 - 7 * i, 25400 - 7 * i, 0) for i in range(50)]
w = staged.find_watch("NIFTY 50", prev, bars, "CE", p)
print("require_vwap_side:", p["require_vwap_side"])
print("WATCHLIST:", None if w is None else (w.watch_at.strftime("%H:%M"), w.spot_at_watch, w.reasons))
print("printed VWAP == spot at watch:", w is not None and f"{w.spot_at_watch:,.2f}" in w.reasons[1])
typical = [(b.high + b.low + b.close) / 3 for b in bars if w is None or b.ts < w.watch_at]
print("equal-weight typical-price mean of the session (what a VWAP with uniform volume would be):",
      round(sum(typical) / len(typical), 2))
print("find_breakout_at (index excluded upstream anyway):", staged.find_breakout_at(prev, bars, "CE", p))
print("find_approaching with zero volume:",
      staged.find_approaching(prev, bars[:30], "CE", {"within_atr": 5, "volume_window_minutes": 5, "volume_ratio": 1.5}, p))
