"""T-3023: the read of one session's account rows from the trades service (GET /api/trades/personal/day-archive,
trades.day_archive), for the nightly Kite archive and the raw capture retention. trades owns the tracker store; a
reader outside it asks this API, never the database file. Pure (no HTTP client here): the caller sends the GET
(backtest.tools.kite_archive.tracker_day).

Fail closed: no URL, an HTTP error, or an answer not of the expected shape (the asked day, every dataset a list of
row objects or null) is TrackerDayUnavailable with its reason, never an empty day."""
from __future__ import annotations

import os
from typing import Any

URL_ENV = "TRADE_TRACKER_URL"
DEFAULT_URL = "http://127.0.0.1:8002"
PATH = "/api/trades/personal/day-archive"
ARCHIVE_DATASETS = ("account_positions", "account_position_advice", "account_orders", "account_order_events",
                    "account_position_events")   # what the nightly Kite archive copies
HELD = "positions_held"   # position_key + payload of every position open that day (the raw capture retention)
DATASETS = (*ARCHIVE_DATASETS, HELD)


class TrackerDayUnavailable(Exception):
    """The session's account rows could not be read from trades (reason in the message)."""


def base_url() -> str:
    return os.getenv(URL_ENV, DEFAULT_URL).strip().rstrip("/")


def check(body: Any, day: str) -> dict[str, list[dict] | None]:
    """The answer's datasets after the shape check; raises TrackerDayUnavailable otherwise."""
    if not isinstance(body, dict) or body.get("day") != day or not isinstance(body.get("datasets"), dict):
        raise TrackerDayUnavailable("unexpected trades answer")
    datasets = body["datasets"]
    out: dict[str, list[dict] | None] = {}
    for name in DATASETS:
        rows = datasets.get(name, "absent")
        if rows is not None and not (isinstance(rows, list) and all(isinstance(r, dict) for r in rows)):
            raise TrackerDayUnavailable(f"unexpected trades answer for {name}")
        out[name] = rows
    return out


def day_url() -> str:
    """The day-archive read's URL (``TRADE_TRACKER_URL``, else :8002); raises TrackerDayUnavailable when it is not an
    http(s) URL. The caller sends GET with ``params={"day": day}`` and passes the JSON body to check()."""
    url = base_url()
    if not url.startswith(("http://", "https://")):
        raise TrackerDayUnavailable("trades URL not configured")
    return f"{url}{PATH}"
