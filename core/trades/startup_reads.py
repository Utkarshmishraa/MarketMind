"""T-3020: the trades service's start-up warm reads (the runner is shared/startup_warm.py, the same one ideas and broker
use).

Live 5 Nov 2026 (14 trades restarts): reads in the 5 minutes after a restart p95 283 ms against 79 ms the rest of the
day, the first read after a restart 193 ms; the slow list's start windows had /api/trades/personal/positions at p95
323 ms (budget 300 ms). The first reads after a start paid the personal-evidence imports, the costs config, the
trade-advice hydration and the closed-legs answer, all on a browser's request path.

The reads are exactly what the Trades / Chart / Portfolio pages ask first, all answered from the trades database (no
Kite call). Owner 8 Nov 2026: Trades asks one prepared view (trades_view.py); its first build here also builds the
closed legs of its 30 days, so the page's first read is served from memory."""
from __future__ import annotations


def trades_reads() -> tuple[tuple[str, str], ...]:
    return (
        ("positions", "/api/trades/personal/positions?status=all"),
        ("view", "/api/trades/personal/view"),   # owner 8 Nov 2026: the Trades page's one prepared read
        ("day", "/api/trades/personal/day"),
        ("risk_day", "/api/trades/risk-day"),
    )
