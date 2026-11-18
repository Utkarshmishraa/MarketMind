"""Drishti row cleaning and the date rule (T-4117), measured on the 19 Nov 2026 discovery run (v2
docs/providers/drishti/data-contracts.md):

- Drishti writes "N/A" or "None" where a value is unknown; `known` reads those as no value.
- A news `symbol` can name several companies joined by ':' (181 of 375 rows, e.g. `HDFCBANK:ICICIBANK:KOTAKBANK`);
  `symbols` splits it into the real symbols.
- Times are ISO UTC ("All API timestamps are UTC", D7); naive text is read as UTC.
- The `to` date: Drishti reads a bare date as 00:00 IST of that day although its docs say "inclusive" (measured
  19 Nov 2026: the newest item of every product stopped before midnight IST on the `to` date), so to include the whole
  last wanted day the day AFTER it is sent (`to_param`).
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

NOT_A_VALUE = {"N/A", "NONE", "NULL", "-"}


def known(value: object) -> str | None:
    """A trimmed text, or None when it is empty or one of Drishti's "unknown" texts."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text and text.upper() not in NOT_A_VALUE else None


def symbols(value: object) -> list[str]:
    """Every real symbol of a symbol field, upper case, in order, without repeats ("N/A" parts dropped)."""
    if not isinstance(value, str):
        return []
    parts = [p.strip().upper() for p in value.split(":")]
    return list(dict.fromkeys(p for p in parts if p and p not in NOT_A_VALUE))


def parse_time(text: object) -> datetime | None:
    """A provider time as an aware UTC datetime; None for a missing or unreadable value."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def to_param(last_day: date) -> str:
    """The `to` parameter that includes the whole of `last_day`: the day after it (see the module text)."""
    return (last_day + timedelta(days=1)).isoformat()
