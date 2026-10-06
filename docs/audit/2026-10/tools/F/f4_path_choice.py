"""Agent F: show why f3 found LIVE_ONLY entries: full-day find_watch suppresses an earlier immediate breakout (F-013)."""
import sys
sys.path.insert(0, r"D:\Projects\MarketMind\docs\audit\2026-10\tools\F")
src = open(r"D:\Projects\MarketMind\docs\audit\2026-10\tools\F\f3_prefix_causality.py", encoding="utf-8").read()
exec(src.split("ENTRY_STAGES =")[0])
from orchestrator.ideas.staged import find_breakout_at, find_watch  # noqa: E402

for seed in (2, 5):
    u = session(seed)
    prev = prev_ctx(u)
    for side in ("CE", "PE"):
        w = find_watch("X", prev, u, side, STAGED)
        a = find_breakout_at(prev, u, side, STAGED)
        print(seed, side, "full-day watch_at", w.watch_at.strftime("%H:%M") if w else None,
              "immediate breakout", (a[0].strftime("%H:%M"), round(a[1], 2)) if a else None)
