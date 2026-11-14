"""T-3502 / T-3542: the one way to keep going after a display-only or measurement-only failure without hiding it.

A bare ``except Exception: pass`` around a card fact or a gauge left the screen or the pass line short with no trace
(14 Nov 2026: the pass line lost its heap gauge to an ImportError that only a test's KeyError showed). The caller keeps
its fallback, and ``log_suppressed`` writes one WARNING record with an event name, the error type and the traceback
through the shared logging handlers (shared.observability: journald / docker logs and the Operations index). It
returns the error type name, so the caller puts that marker where the reader sees it (a card's ``facts_error``, the
pass line's heap block)."""
from __future__ import annotations

import logging

_log = logging.getLogger("shared.observability.suppressed")


def log_suppressed(event: str, exc: BaseException, **fields) -> str:
    """Log ``exc`` as the suppressed failure ``event`` (one WARNING with its traceback); returns its type name."""
    name = type(exc).__name__
    _log.warning("%s error=%s", event, name, exc_info=(type(exc), exc, exc.__traceback__),
                 extra={"log_event": event, "log_fields": {"error_type": name, **fields}})
    return name
