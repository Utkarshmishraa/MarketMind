"""The one structured log helper of signal_engine (structure A5, 29 Oct 2026; was seven copies of ``_emit``).

A record carries ``log_event`` / ``log_fields``; market_observability's handlers (CentralHandler, JsonLineHandler) turn
it into the Operations event and the journald line. Each module keeps its own logger, so the logger name on every
event is unchanged: ``_emit = emitter(log)``."""
from __future__ import annotations

import logging
from typing import Callable


def emitter(logger: logging.Logger) -> Callable[..., None]:
    """The INFO event function of ``logger``: ``emit(event, **fields)``."""
    def emit(event: str, **fields) -> None:
        logger.info(event, extra={"log_event": event, "log_fields": fields})
    return emit
