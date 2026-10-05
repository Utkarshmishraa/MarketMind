"""T-282 (FT-13): market-data labels derived from the exchange calendar and the clock, never hardcoded.

``LIVE`` is only claimed while the exchange is trading AND the stored snapshot was captured in today's (IST) session.
After the close, on a holiday/weekend or when the calendar is unverified the label is ``CLOSED`` / ``STALE`` and the
snapshot's own capture time is returned as ``as_of`` (no ``now()`` stamping of old data).
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from orchestrator.session import IST, MarketSession, MarketSessionEngine

_TABLES = {"regime": "regime_snapshots", "breadth": "breadth_snapshots"}


@lru_cache(maxsize=1)
def _engine() -> MarketSessionEngine:
    return MarketSessionEngine()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def data_status(captured_at: str | None, now: datetime | None = None, engine: MarketSessionEngine | None = None) -> dict[str, Any]:
    """status LIVE | CLOSED | STALE | UNAVAILABLE plus the session name and the snapshot's own ``as_of``."""
    now = now or datetime.now(timezone.utc)
    engine = engine or _engine()
    session = engine.current_session(now)
    captured = _parse(captured_at)
    out: dict[str, Any] = {"session": session.value, "as_of": captured.isoformat() if captured else None}
    if captured is None:
        return {**out, "status": "UNAVAILABLE", "status_reason": "snapshot has no capture time"}
    if session is MarketSession.UNKNOWN:
        return {**out, "status": "STALE", "status_reason": "exchange calendar not verified for today"}
    if not engine.is_trading_active(now):
        return {**out, "status": "CLOSED",
                "status_reason": f"market {session.value}: values are the last captured, not live"}
    if captured.astimezone(IST).date() != now.astimezone(IST).date():
        return {**out, "status": "STALE", "status_reason": "snapshot is from an earlier session"}
    return {**out, "status": "LIVE", "status_reason": None}


def captured_at(repo: Any, kind: str, instrument: str | None = None) -> str | None:
    """Capture time of the newest stored snapshot of ``kind`` (regime | breadth); None when none/unreadable."""
    table = _TABLES[kind]
    try:
        with repo.connect() as connection:
            if instrument and kind == "regime":
                row = connection.execute(f"SELECT captured_at FROM {table} WHERE instrument = ? "
                                         "ORDER BY captured_at DESC LIMIT 1", (instrument,)).fetchone()
            else:
                row = connection.execute(f"SELECT captured_at FROM {table} ORDER BY captured_at DESC LIMIT 1").fetchone()
    except Exception:
        return None
    return row["captured_at"] if row else None


def rank_contributors(contributors: list[dict] | None, limit: int = 5) -> dict[str, Any]:
    """Contributors ranked by |net_change|, largest first. When nothing carries a real move (all missing/zero, as
    after the close) the list is empty and ``contributors_status`` says UNAVAILABLE (T-282: not alphabetical)."""
    real = [c for c in (contributors or []) if isinstance(c.get("net_change"), (int, float)) and c["net_change"] != 0]
    if not real:
        return {"top_contributors": [], "contributors_status": "UNAVAILABLE"}
    real.sort(key=lambda c: abs(c["net_change"]), reverse=True)
    return {"top_contributors": real[:limit], "contributors_status": "RANKED"}
