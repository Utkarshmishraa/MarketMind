"""T-3502: a card part that failed to build is logged and marked on the card, never swallowed.

Display-only parts of a card (its card facts, its reward:risk figures) used to fail inside ``except Exception: pass``:
the card then lacked them with no trace. ``mark_display_error`` logs one event (shared.observability.log_suppressed)
and puts ``facts_error: {<part>: <error type>}`` on the card, so a reader (the Desk, a live check) can tell "failed"
from "not applicable". Never changes a gate verdict or approval."""
from __future__ import annotations

from shared.observability.suppressed import log_suppressed

FACTS_ERROR = "facts_error"


def mark_display_error(item: dict, part: str, exc: BaseException, event: str) -> None:
    """Log ``exc`` as ``event`` and mark ``part`` failed on ``item`` (``item["facts_error"][part]`` = error type)."""
    name = log_suppressed(event, exc, part=part, event_id=item.get("event_id"))
    item.setdefault(FACTS_ERROR, {})[part] = name
