"""Input and output safety checks for host-supplied market context and model answers.

These are code controls, not prompt instructions: a host cannot send credentials through, and a
model cannot return order instructions or price predictions, whatever it was told.
"""
from __future__ import annotations

import json
import re
from typing import Any

from aiad.security.redact import redact

MAX_CONTEXT_CHARS = 100_000
MAX_DEPTH = 8
MAX_LIST = 300

_SECRET_KEY = re.compile(
    r"token|secret|passw|api[_-]?key|authorization|cookie|credential|private[_-]?key|session|bearer",
    re.IGNORECASE,
)
# Known non-secret keys that the broad rule above would match: MIA's session dates and Kite's public instrument
# ids. Matching them dropped every live MIA idea (`opened_session`) before it reached AIAD (T-178).
_NOT_SECRET = frozenset({"opened_session", "session", "session_date", "market_session", "trade_session",
                         "sessions_held", "warmup_sessions", "sessions", "instrument_token", "exchange_token"})
# ...but only with values that look like what they are (a date/time/id or a plain state word). An opaque string
# under one of these keys is still treated as a credential (review 5 Oct: {"session": "<raw token>"}).
_HARMLESS_VALUE = re.compile(r"^(?:[0-9][0-9:\-T+. ]{0,39}|[A-Za-z][A-Za-z_ ]{0,31})$")


class ContextRejected(ValueError):
    """The context must not be processed; the message is safe to show to the host."""


def _walk(value: Any, path: str, depth: int, found: list[str]) -> None:
    if depth > MAX_DEPTH:
        raise ContextRejected(f"context nesting is deeper than {MAX_DEPTH} levels")
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            # Credentials are strings: a secret-looking key holding a number (max_tokens, session counts) or a
            # container is not one by itself; containers are still walked and every string value is scanned.
            if (_SECRET_KEY.search(str(key)) and isinstance(item, str) and item.strip()
                    and not (str(key).lower() in _NOT_SECRET and _HARMLESS_VALUE.match(item.strip()))):
                found.append(here)
            _walk(item, here, depth + 1, found)
    elif isinstance(value, list):
        if len(value) > MAX_LIST:
            raise ContextRejected(f"a list at {path or 'the top level'} has more than {MAX_LIST} items")
        for i, item in enumerate(value):
            _walk(item, f"{path}[{i}]", depth + 1, found)
    elif isinstance(value, str) and redact(value) != value:
        found.append(path or "(root)")


def check_context(context: dict[str, Any]) -> None:
    """Reject oversized, too-deep or credential-bearing contexts. Never echoes the secret itself."""
    if len(json.dumps(context, default=str)) > MAX_CONTEXT_CHARS:
        raise ContextRejected(f"context is larger than {MAX_CONTEXT_CHARS} characters")
    found: list[str] = []
    _walk(context, "", 0, found)
    if found:
        raise ContextRejected(
            "context appears to contain credentials or secrets at: " + ", ".join(sorted(set(found))[:5])
            + ". Send normalized market evidence only; credentials never leave the host."
        )


# --- output side ---------------------------------------------------------------------------

_DISCLAIMER = re.compile(r"\bnot (an? )?(investment|financial|trading) advice\b", re.IGNORECASE)

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("trade_instruction", re.compile(
        r"\b(buy|sell|short|go long|go short|place (an? )?order|enter (long|short|now|at)|"
        r"exit (now|at)|book (the )?profit|square off|add to (the )?position)\b", re.IGNORECASE)),
    ("advice", re.compile(
        r"\b(you should|you must|i recommend|we recommend|recommended (to|action)|consider "
        r"(buying|selling|entering|exiting)|my advice|it is advisable)\b", re.IGNORECASE)),
    ("prediction", re.compile(
        r"\b(will (reach|hit|touch|rise|fall|drop|go (up|down)|move|break|rally|crash)|is going to|"
        r"guaranteed|certain(ly)? to|sure to|expected to (reach|hit)|price target|target price|"
        r"likely to (reach|hit))\b", re.IGNORECASE)),
]


def forbidden_content(text: str) -> list[str]:
    """Return rule names with the offending phrase, e.g. 'trade_instruction: place an order'."""
    cleaned = _DISCLAIMER.sub(" ", text)
    hits: list[str] = []
    for name, pattern in _RULES:
        for m in pattern.finditer(cleaned):
            hits.append(f"{name}: {m.group(0).lower()}")
    return hits
