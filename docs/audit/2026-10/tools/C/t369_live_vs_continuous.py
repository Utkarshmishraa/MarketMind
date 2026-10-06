"""T-369 proof: the Orchestrator's LIVE EMA200 (CandleManager.closed_history -> compute_snapshot) vs the continuous EMA200
(independent oracle, seeded once at bar 199 of the full NIFTY 5m history) on real cached Kite minute data. READ-ONLY.

Run (root, because the minute data is root-only), from PowerShell:
  wsl.exe -d Ubuntu-22.04 -u root -- bash -c "cd /mnt/d/Projects/MarketMind/mia && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. \
    /opt/marketmind/mia/.venv/bin/python /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/C/t369_live_vs_continuous.py"
"""
from __future__ import annotations

import json
import os
import sys
from datetime import timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oracle as O  # noqa: E402

from orchestrator.candles import Candle, CandleBuffer, CandleManager  # noqa: E402
from orchestrator.indicators import compute_snapshot  # noqa: E402

DATA = Path(os.environ.get("MIA_C_DATA", "/opt/marketmind/mia/replay_lab/data")) / "minute_history" / "minute" / "NIFTY_50.json"
d = json.loads(DATA.read_text())
rows1 = sorted(((O.parse_ts(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])) for r in d["candles"]), key=lambda r: r[0])
r5 = [r for r in O.aggregate(rows1, 5) if r[6] == 5]                      # complete 5m buckets only
c5 = [r[4] for r in r5]
cands = [Candle(r[0].astimezone(timezone.utc), (r[0] + timedelta(minutes=5)).astimezone(timezone.utc), r[1], r[2], r[3], r[4], int(r[5]), True, "5m") for r in r5]
cont = O.ema_sma_seed(c5, 200)                                            # continuous EMA200
print(f"5m bars={len(c5)} sessions={len({r[0].astimezone(O.IST).date() for r in r5})} CandleBuffer.MAX_SIZE={CandleBuffer.MAX_SIZE}")


def run(label, start_hold, first):
    """Feed the buffer like the live loop. start_hold = bars the process holds at its first refresh (cold start 14 days = 750)."""
    mgr, fed, errs, flips, n = CandleManager(), 0, [], 0, 0
    fed = first - start_hold
    mgr.update(cands[fed:first + 1], "5m")
    fed = first + 1
    for i in range(first, len(cands)):
        if i + 1 > fed:
            mgr.update(cands[fed:i + 1], "5m")
            fed = i + 1
        snap = compute_snapshot(mgr.closed_history("5m"), "NIFTY")
        e = snap.ema_200 - cont[i]
        errs.append(abs(e))
        n += 1
        flips += (c5[i] > snap.ema_200) != (c5[i] > cont[i])
    errs.sort()
    print(f"  {label}: n={n} |live - continuous| max={errs[-1]:.4f} p95={errs[int(.95 * n)]:.4f} mean={sum(errs) / n:.4f}; close>EMA200 flips={flips}")


FIRST = 1000   # skip the first 1000 bars so the continuous oracle itself is converged
run("long-running process (buffer holds 1000 bars at bar 1000, then grows to the cap)", start_hold=FIRST, first=FIRST)
run("cold start holding 750 bars (14 days of 5m) at bar 1000, then growing", start_hold=750, first=FIRST)
run("cold start holding 1500 bars (30 days) at bar 1600", start_hold=1500, first=1600)
# the OLD behaviour (300-bar window re-seeded every bar), for contrast
old = []
flips = 0
for i in range(FIRST, len(cands)):
    from orchestrator.indicators import ema
    v = ema(cands[max(0, i - 299):i + 1], 200)
    old.append(abs(v - cont[i]))
    flips += (c5[i] > v) != (c5[i] > cont[i])
old.sort()
print(f"  OLD 300-bar window: n={len(old)} max={old[-1]:.2f} p95={old[int(.95 * len(old))]:.2f} flips={flips}")
