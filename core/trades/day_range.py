"""The underlying's recorded day bars and its average day range (owner 15 Nov 2026: the "Chance to recover by expiry"
card). INFORMATION ONLY: nothing here approves, sizes or orders.

``recorded_day_rows`` is the one read of market-data's recorded day candles of one stock or index (no Kite call;
trades.portfolio_risk reads its daily closes through it too). ``average_day_range`` is the mean high - low of the last
completed sessions; ``DayRanges`` keeps one answer per underlying per IST day (a failed read is retried on the next
read, never kept). An unknown range is None with its reason, never 0.
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Callable

import httpx

from shared.contracts import market_data_client
from shared.contracts import strategy_math as sm
from shared.session import IST


def recorded_day_rows(client: httpx.Client, root: str, today: date, calendar_days: int) -> list | None:
    """market-data's recorded day candles ([time, o, h, l, c, v]) of ``root`` for the ``calendar_days`` before
    ``today``; None when the read fails or holds none."""
    start = (today - timedelta(days=calendar_days)).strftime("%Y-%m-%d 00:00:00")
    end = today.strftime("%Y-%m-%d 00:00:00")
    try:
        got = client.get(market_data_client.recorded_url(), params={"symbol": root, "from": start, "to": end})
        rows = (got.json().get("bars") or {}).get("day") if got.status_code == 200 else None
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return rows or None


def _session_of(value) -> date | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when.astimezone(IST).date() if when.tzinfo else when.date()


def average_day_range(rows, today: date, sessions: int) -> dict:
    """{points, sessions, reason, basis}: the mean (high - low) of the last ``sessions`` completed sessions before
    ``today`` (fewer when fewer are recorded, said so); points None with the reason when none is."""
    days = {}
    for row in rows or []:
        try:
            day, high, low = _session_of(row[0]), float(row[2]), float(row[3])
        except (TypeError, ValueError, IndexError):
            continue
        if day is not None and day < today and high >= low:
            days[day] = high - low
    picked = [days[d] for d in sorted(days)[-sessions:]] if sessions > 0 else []
    if not picked:
        return {"points": None, "sessions": 0, "reason": "no recorded day bars of the underlying", "basis": None}
    few = f" (only {len(picked)} recorded)" if len(picked) < sessions else ""
    return {"points": round(sum(picked) / len(picked), 2), "sessions": len(picked), "reason": None,
            "basis": f"average high - low of the last {len(picked)} completed sessions{few}, market-data's recorded "
                     "day bars"}


class DayRanges:
    """One average day range per underlying per IST day (strategy_math.yaml recovery: the window)."""

    def __init__(self, transport: httpx.BaseTransport | None = None, cfg_loader: Callable[[], dict] = sm.load_config):
        self.transport, self.cfg_loader = transport, cfg_loader
        self._kept: dict[tuple[str, date], dict] = {}
        self._lock = threading.Lock()

    def __call__(self, root: str | None, today: date) -> dict:
        root = str(root or "").upper()
        if not root:
            return {"points": None, "sessions": 0, "reason": "the underlying is not known", "basis": None}
        with self._lock:
            kept = self._kept.get((root, today))
        if kept is not None:
            return kept
        conf = self.cfg_loader()["recovery"]
        with httpx.Client(transport=self.transport, timeout=httpx.Timeout(5.0, connect=1.0)) as client:
            rows = recorded_day_rows(client, root, today, int(conf["range_calendar_days"]))
        if rows is None:
            return {"points": None, "sessions": 0, "reason": "market-data's recorded day bars could not be read",
                    "basis": None}
        answer = average_day_range(rows, today, int(conf["range_sessions"]))
        with self._lock:
            self._kept = {k: v for k, v in self._kept.items() if k[1] == today}
            self._kept[(root, today)] = answer
        return answer
