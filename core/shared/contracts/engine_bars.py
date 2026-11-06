"""The collector's GET /bars/{token} body (T-1176 contract, ideas/bar_source.py module docstring) and the plain rules every
reader of those bars shares (T-3051: moved here from ideas.bar_source, because the server's chart reads them too and a
service may import only its own packages + shared).

No network, no Kite call, no service imports (shared.session only).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple, TypeVar

import shared.session

UTC = timezone.utc
ONE_MINUTE = timedelta(minutes=1)
ENGINE_MAX_LAG = timedelta(seconds=30)   # UNCALIBRATED: engine flush grace (2 s) plus loop jitter, with margin

Bar = TypeVar("Bar")


class MinuteRow(NamedTuple):
    """One closed 1-minute bar of a /bars body."""
    open_time: datetime   # UTC
    open: float
    high: float
    low: float
    close: float
    volume: int


def _ts(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None   # a naive stamp is ambiguous: not an answer


def parse_bars_body(payload) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
    """(closed 1m rows, covers_from, complete_through) from a /bars body; None when anything is malformed."""
    if not isinstance(payload, dict) or payload.get("tf") != "1m" or not isinstance(payload.get("bars"), list):
        return None
    through = _ts(payload.get("complete_through"))
    covers = _ts(payload.get("covers_from")) if payload.get("covers_from") is not None else None
    if through is None:
        return None
    out: list[MinuteRow] = []
    for row in payload["bars"]:
        if not isinstance(row, dict):
            return None
        opened = _ts(row.get("ts_open"))
        try:
            o, h, l, c, v = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), int(float(row["v"])))
        except (KeyError, TypeError, ValueError):
            return None
        if opened is None or not (l <= min(o, c) and h >= max(o, c)) or l <= 0 or v < 0:
            return None
        if opened + ONE_MINUTE > through:
            continue                                  # not final yet by the engine's own watermark
        out.append(MinuteRow(opened, o, h, l, c, v))
    return out, covers, through


def group_by_bucket(ordered: Iterable[Bar], open_of: Callable[[Bar], datetime],
                    bucket_of: Callable[[datetime], datetime]) -> list[tuple[datetime, list[Bar]]]:
    """Minutes (oldest first) -> [(bucket open, its minutes)]. Like Kite, a bucket is built from the minutes that traded
    (a minute without trades has no 1m bar). Each reader builds its own bar from a group and decides what a bucket that
    has not ended means for it."""
    out: list[tuple[datetime, list[Bar]]] = []
    for bar in ordered:
        bucket = bucket_of(open_of(bar))
        if not out or out[-1][0] != bucket:
            out.append((bucket, []))
        out[-1][1].append(bar)
    return out


def closed_days_end(day: date) -> datetime | None:
    """T-3024: the end (UTC) of the last bar of the session before ``day``: strictly inside that bar, so market-data can
    serve a read up to here from its day pieces, and today's empty pre-open stays out of the read (T-2189). None when the
    calendar cannot say (fail closed)."""
    previous_close = shared.session.quiet_since(datetime.combine(day, time.min, shared.session.IST))
    return None if previous_close is None else previous_close.astimezone(UTC) - timedelta(seconds=1)
