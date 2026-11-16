"""Compatibility event APIs routed to the shared central telemetry transport."""

from __future__ import annotations

import logging
import sys
from typing import Any


class ServerLoggerAdapter(logging.LoggerAdapter):
    """
    Logger adapter that automatically adds structured event metadata.
    """

    def process(self, msg, kwargs):
        """16 Nov 2026 (live: broker 0 rows in the central log store in an hour, 27 lines in docker logs): the stock
        LoggerAdapter.process (Python < 3.13) REPLACES a call's ``extra`` with the adapter's own, so every
        ``event()`` lost its log_event / log_fields and reached shared.observability's CentralHandler as a plain INFO
        line, which stays out of the store by design. The call's extra is merged over the adapter's instead."""
        kwargs["extra"] = {**(self.extra or {}), **(kwargs.get("extra") or {})}
        return msg, kwargs

    def event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "log_event": event,
            "log_component": component or fields.pop(
                "component",
                None,
            ),
            "log_fields": fields,
        }

        self.info(
            event,
            extra=extra,
        )

    def exception_event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "log_event": event,
            "log_component": component or fields.pop(
                "component",
                None,
            ),
            "log_fields": fields,
        }

        self.exception(
            event,
            extra=extra,
        )


from pathlib import Path

# The standalone server keeps its entry point while using the shared transport package.
_workspace = Path(__file__).resolve().parents[3]
if str(_workspace) not in sys.path:
    sys.path.insert(0, str(_workspace))
from shared.observability.client import configure, RequestTelemetry, sanitize


def get_logger(name, *, component=None):
    return ServerLoggerAdapter(logging.getLogger(name), {"component": component})


def configure_logging():
    return configure("SERVER")


def install_request_logging(app):
    app.add_middleware(RequestTelemetry, client=configure_logging())


