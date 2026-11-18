"""The Ideas page's plain words (split from ideas.desk_view, T-4133): the three urgency bands (act now, watch, info),
the plain-text cleaner every served line goes through (no ticket numbers, no file names, no UNDER_SCORE codes), and the
small price, time and number formatters of a row. Logic role: pure functions; no I/O, no clock."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from shared.session import IST
from shared.contracts.numeric import finite_number as _num


ACT, WATCH, INFO = "act", "watch", "info"
BANDS = (ACT, WATCH, INFO)
WHY_MAX = 140                          # one short line behind the ?
_TICKET = re.compile(r"\s*\(?\b[TR]-\d+\b\)?")
_CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_FILE = re.compile(r"\b[\w./-]+\.(?:py|js|jsx|ts|tsx|yaml|yml|json|md)\b")


def plain(text: Any, limit: int | None = None) -> str:
    """A served word or line in plain words: no ticket numbers, no file names, an UNDER_SCORE code as lower-case words;
    cut to ``limit`` characters at a word end."""
    if not isinstance(text, str):
        return ""
    out = _FILE.sub("", _TICKET.sub("", text))
    out = _CODE.sub(lambda m: m.group(0).replace("_", " ").lower(), out)
    out = re.sub(r"\s+", " ", out).strip(" ·:;,")
    if limit and len(out) > limit:
        out = out[:limit].rsplit(" ", 1)[0].rstrip(" ·:;,") + "…"
    return out


def _first(text: Any, parts: int = 1) -> str:
    """The first sentence (or the first ``parts`` pieces of a " · " list) of a server reason, as one short line."""
    if not isinstance(text, str):
        return ""
    pieces = [p for p in text.split(" · ") if p.strip()]
    line = " · ".join(pieces[:parts]) if len(pieces) > 1 else text.split(". ")[0]
    return plain(line, WHY_MAX)


def price(value: Any) -> str | None:
    v = _num(value)
    return f"{v:,.2f}" if v is not None and v > 0 else None


def _parse(value: Any) -> datetime | None:
    """An aware time of an ISO string (the build's as_of), else None."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else None


def _stamp(value: Any) -> str | None:
    """'8 Nov 15:30' (IST) of an ISO time, else None."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(IST)
    except (TypeError, ValueError):
        return None
    return f"{at.day} {at:%b %H:%M}"


def _numbers(*pairs) -> list[dict]:
    return [{"name": name, "value": value} for name, value in pairs if value not in (None, "")]
