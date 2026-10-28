"""Owner 26 Oct 2026 (in session): every OPTION idea family is paper only while option ideas are rebuilt.

Option ideas (every family: STAGED_BREAKOUT / STAGED_BREAKDOWN, INTRADAY_BREAKOUT / INTRADAY_BREAKDOWN, BREAKOUT,
PULLBACK, ...) are still generated, stored and tracked as paper outcomes, but they raise no alert (no sound, no banner),
are never in Ready to take / Take with care and cannot be approved. Stock ideas and the user's own position alerts
(stop / target / trail / exit of a taken trade) are unchanged.

The switch is ``OPTION_PAPER_ONLY`` (environment of the decisions service), OFF unless set to a true word (owner 27 Oct). It lives in
code, not shared config, so it can change in a one-service hotfix. docs/OPERATIONS.md says how to turn it off.
"""
from __future__ import annotations

import os

ENV = "OPTION_PAPER_ONLY"
LABEL = "PAPER ONLY"
REASON = "Paper only: option ideas are being rebuilt; no option idea can be approved until a family proves itself"
_OFF = {"0", "false", "no", "off"}


def enabled() -> bool:
    """The switch, read on every call (OFF by default since 27 Oct; a non-false word turns it on)."""
    # owner 27 Oct 09:35 IST: option alerts back on (OFF by default) although R-111/R-112/R-113/T-2038 found no edge
    return str(os.environ.get(ENV, "false")).strip().lower() not in _OFF


def is_option_idea(item: dict) -> bool:
    """An option IDEA row (category OPTION_IDEA, or an idea payload of kind OPTION); never a taken trade's row."""
    if not isinstance(item, dict) or item.get("category") in ("TRADE", "PERSONAL_TRADE"):
        return False
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if item.get("category") == "OPTION_IDEA":
        return True
    # an inbox row carries the idea in its payload; an idea row (GET /api/orchestrator/ideas) is the idea itself
    return any(str(row.get("kind") or "").upper() == "OPTION" and bool(row.get("idea_id")) for row in (pay, item))


def applies(item: dict) -> bool:
    """True when this row is held to paper only now."""
    return enabled() and is_option_idea(item)


def stamp(item: dict) -> dict:
    """Label a paper-only row in place (every list and detail read carries it); a no-op for other rows."""
    if applies(item):
        item["paper_only"] = {"label": LABEL, "reason": REASON}
    return item


def stamp_all(items: list) -> list:
    """Label every paper-only row of a list read (the Desk's ideas, inbox and history reads), so no option idea shows
    in Ready to take / Take with care on any read; returns ``items``."""
    for item in items:
        stamp(item)
    return items
