"""The underlying's recorded day bars and its average day range (owner 15 Nov 2026: the "Chance to recover by expiry"
card). INFORMATION ONLY: nothing here approves, sizes or orders.

``LastCloses`` (owner 16 Nov 2026) is the underlying's last close off-market, from the same recorded bars.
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
from shared.contracts.kite_names import index_root
from shared.session import IST


NOT_LOADED = "NOT_LOADED"   # market-data's answer state: no instrument list stored yet (T-3792)
NOT_LOADED_REASON = ("market-data has not loaded its instrument list yet (after a restart, until its first list read); "
                     "asked again at the next read")


def recorded_read(client: httpx.Client, root: str, start: str, end: str) -> dict | None:
    """market-data's recorded answer of ``root`` in [start, end] IST ("YYYY-MM-DD HH:MM:SS"): {"bars": {interval:
    [[time, o, h, l, c, v], ...]}, "state"}; None when the read fails."""
    try:
        got = client.get(market_data_client.recorded_url(), params={"symbol": root, "from": start, "to": end})
        body = got.json() if got.status_code == 200 else None
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return body if isinstance(body, dict) and isinstance(body.get("bars"), dict) else None


def recorded_bars(client: httpx.Client, root: str, start: str, end: str) -> dict | None:
    """market-data's recorded bars ({interval: [[time, o, h, l, c, v], ...]}) of ``root`` in [start, end] IST
    ("YYYY-MM-DD HH:MM:SS"); None when the read fails."""
    body = recorded_read(client, root, start, end)
    return None if body is None else body["bars"]


def recorded_day_rows(client: httpx.Client, root: str, today: date, calendar_days: int) -> list | None:
    """market-data's recorded day candles ([time, o, h, l, c, v]) of ``root`` for the ``calendar_days`` before
    ``today``; None when the read fails or holds none."""
    start = (today - timedelta(days=calendar_days)).strftime("%Y-%m-%d 00:00:00")
    end = today.strftime("%Y-%m-%d 00:00:00")
    return (recorded_bars(client, root, start, end) or {}).get("day") or None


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
        start = (today - timedelta(days=int(conf["range_calendar_days"]))).strftime("%Y-%m-%d 00:00:00")
        with httpx.Client(transport=self.transport, timeout=httpx.Timeout(5.0, connect=1.0)) as client:
            body = recorded_read(client, root, start, today.strftime("%Y-%m-%d 00:00:00"))
        if body is None:
            return {"points": None, "sessions": 0, "reason": "market-data's recorded day bars could not be read",
                    "basis": None}
        if body.get("state") == NOT_LOADED:   # T-3792: not an answer of the day: never kept, asked again next read
            return {"points": None, "sessions": 0, "reason": NOT_LOADED_REASON, "basis": None}
        answer = average_day_range(body["bars"].get("day") or [], today, int(conf["range_sessions"]))
        with self._lock:
            self._kept = {k: v for k, v in self._kept.items() if k[1] == today}
            self._kept[(root, today)] = answer
        return answer


LOOKBACK_DAYS = 10   # calendar days searched back for the last completed session (long holiday runs included)


def close_segment(root: str) -> str:
    """The session segment whose official close prices ``root``: INDEX for an index, CM_CAS for a stock (the F&O
    stocks are in the closing auction session)."""
    return "INDEX" if index_root(root) else "CM_CAS"


def close_at(day: date, segment: str, schedule) -> datetime | None:
    """When ``day``'s official close of ``segment`` is known (shared.session), None when the calendar has none."""
    return schedule.at(day, schedule.official_close_known_at(day, segment) or schedule.close_time(day, segment))


def last_session(now: datetime, schedule, segment: str = "CM_CAS") -> tuple[date | None, str | None]:
    """The newest session whose official close is known at ``now`` (shared.session: its trading days and the
    segment's close), or (None, reason). A day the calendar cannot state fails closed: no close is named past it."""
    today = now.astimezone(IST).date()
    for back in range(LOOKBACK_DAYS + 1):
        day = today - timedelta(days=back)
        state = schedule.is_trading_day(day)
        if state is None:
            return None, f"the session calendar cannot state {day.isoformat()}"
        if not state:
            continue
        close = close_at(day, segment, schedule)
        if close is None:
            return None, f"the session calendar has no close time for {day.isoformat()}"
        if now >= close:
            return day, None
    return None, f"no session closed in the last {LOOKBACK_DAYS} days"


def close_of(bars: dict, day: date) -> float | None:
    """The close of ``day``: its recorded day bar, else its last recorded minute (or 5-minute) bar."""
    for interval in ("day", "minute", "5minute"):
        rows = [row for row in bars.get(interval) or [] if row and _session_of(row[0]) == day]
        for row in reversed(rows):
            try:
                price = float(row[4])
            except (TypeError, ValueError, IndexError):
                continue
            if price > 0:
                return price
    return None


class LastCloses:
    """Owner 16 Nov 2026: off-market the strategy workbench values its legs at the underlying's last close, read from
    market-data's recorded bars (the one market-data owner; no Kite call). {price, at, session, label} or
    {price: None, reason}; one answer per underlying per closed session, a failed read is retried, never kept."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.transport = transport
        self._kept: dict[tuple[str, date], dict] = {}
        self._lock = threading.Lock()

    def __call__(self, root: str | None, now: datetime, schedule) -> dict:
        root = str(root or "").upper()
        if not root:
            return {"price": None, "reason": "the underlying is not known"}
        segment = close_segment(root)
        day, why = last_session(now, schedule, segment)
        if day is None:
            return {"price": None, "reason": why}
        with self._lock:
            kept = self._kept.get((root, day))
        if kept is not None:
            return kept
        with httpx.Client(transport=self.transport, timeout=httpx.Timeout(5.0, connect=1.0)) as client:
            body = recorded_read(client, root, f"{day:%Y-%m-%d} 00:00:00", f"{day:%Y-%m-%d} 23:59:59")
        if body is None:
            return {"price": None, "reason": "market-data's recorded bars could not be read"}
        if body.get("state") == NOT_LOADED:
            return {"price": None, "reason": NOT_LOADED_REASON}
        bars = body["bars"]
        price = close_of(bars, day)
        if price is None:
            return {"price": None, "reason": f"market-data holds no recorded close of {root} for {day:%a %d %b}"}
        at = close_at(day, segment, schedule)
        answer = {"price": price, "at": at, "session": day.isoformat(),
                  "label": f"as of close {day:%a} {day.day} {day:%b} {at:%H:%M}"}
        with self._lock:
            self._kept = {k: v for k, v in self._kept.items() if k[1] == day}
            self._kept[(root, day)] = answer
        return answer


OFFICIAL_CLOSE_SOURCE = "MARKET_DATA_RECORDED_DAY_BAR"


def official_close(client: httpx.Client, root: str | None, day: date, now: datetime, schedule) -> dict:
    """T-4015: the OFFICIAL close of index (or stock) ``root`` on ``day``: its recorded DAY bar in market-data (no Kite
    call), read only once shared.session says that day's close is known (``close_at``: official_close_known_at, else
    the segment's close). The last minute bar is never taken for it (an index's close is not its last traded value,
    and a settlement is money). {price, at, session, source} or {price: None, reason}."""
    root = str(root or "").upper()
    if not root:
        return {"price": None, "reason": "the underlying is not known"}
    if schedule is None:
        return {"price": None, "reason": "no trading calendar to say when the close is known"}
    try:
        at = close_at(day, close_segment(root), schedule)
    except Exception:  # noqa: BLE001 - no era covers the day: the close time is unknown (fails closed)
        at = None
    if at is None:
        return {"price": None, "reason": f"the session calendar has no close time for {day.isoformat()}"}
    if now < at:
        return {"price": None, "reason": f"the close of {day:%a} {day.day} {day:%b} is not known before {at:%H:%M}"}
    body = recorded_read(client, root, f"{day:%Y-%m-%d} 00:00:00", f"{day:%Y-%m-%d} 23:59:59")
    if body is None:
        return {"price": None, "reason": "market-data's recorded bars could not be read"}
    if body.get("state") == NOT_LOADED:
        return {"price": None, "reason": NOT_LOADED_REASON}
    price = close_of({"day": body["bars"].get("day") or []}, day)
    if price is None:
        return {"price": None,
                "reason": f"market-data holds no recorded day bar of {root} for {day:%a} {day.day} {day:%b}"}
    return {"price": price, "at": at.isoformat(), "session": day.isoformat(), "source": OFFICIAL_CLOSE_SOURCE}
