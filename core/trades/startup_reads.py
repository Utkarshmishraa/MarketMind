"""T-3020: the trades service's start-up warm reads (the runner is shared/startup_warm.py, the same one ideas and broker
use).

Live 5 Nov 2026 (14 trades restarts): reads in the 5 minutes after a restart p95 283 ms against 79 ms the rest of the
day, the first read after a restart 193 ms; the slow list's start windows had /api/trades/personal/positions at p95
323 ms (budget 300 ms). The first reads after a start paid the personal-evidence imports, the costs config, the
trade-advice hydration and the closed-legs answer (``closed_trades_wire`` keeps it per range while the store is
unchanged), all on a browser's request path.

The reads are exactly what the Trades / Chart / Portfolio pages ask first (Trades: its one view, trades_view.py) (core/web/lib/personal-trades.js), all
answered from the trades database (no Kite call). The closed-legs range is the Trades page's default on a session day,
the last 30 IST calendar days (personal-trades.js defaultRange; on a weekend or holiday the page asks this week, so the
warm then builds the code path, not that page's kept answer)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def trades_reads(now: datetime | None = None, closed_days: int = 30) -> tuple[tuple[str, str], ...]:
    """``closed_days``: personal-trades.js defaultRange, istDate(now, 30) .. istDate(now, 0) (no trading value)."""
    from shared.session import IST
    today = (now or datetime.now(timezone.utc)).astimezone(IST).date()
    start = today - timedelta(days=closed_days)
    return (
        ("positions", "/api/trades/personal/positions?status=all"),
        ("view", "/api/trades/personal/view"),   # owner 8 Nov 2026: the Trades page's one prepared read
        ("closed", f"/api/trades/personal/closed?from={start.isoformat()}&to={today.isoformat()}&view=list"),
        ("day", "/api/trades/personal/day"),
        ("risk_day", "/api/trades/risk-day"),
    )
