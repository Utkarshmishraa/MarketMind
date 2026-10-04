"""Compatibility event APIs routed to the shared central telemetry transport."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator


class AthenaLoggerAdapter(logging.LoggerAdapter):
    """
    Logger adapter that automatically adds structured event metadata.
    """

    def event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "athena_event": event,
            "athena_component": component or fields.pop(
                "component",
                None,
            ),
            "athena_fields": fields,
        }

        self.info(
            event,
            extra=extra,
        )

    def debug_event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "athena_event": event,
            "athena_component": component or fields.pop(
                "component",
                None,
            ),
            "athena_fields": fields,
        }

        self.debug(
            event,
            extra=extra,
        )

    def warning_event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "athena_event": event,
            "athena_component": component or fields.pop(
                "component",
                None,
            ),
            "athena_fields": fields,
        }

        self.warning(
            event,
            extra=extra,
        )

    def error_event(
        self,
        event: str,
        *,
        component: str | None = None,
        **fields: Any,
    ) -> None:
        extra = {
            "athena_event": event,
            "athena_component": component or fields.pop(
                "component",
                None,
            ),
            "athena_fields": fields,
        }

        self.error(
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
            "athena_event": event,
            "athena_component": component or fields.pop(
                "component",
                None,
            ),
            "athena_fields": fields,
        }

        self.exception(
            event,
            extra=extra,
        )


from pathlib import Path

# Standalone Athena keeps its entry point while using the shared transport package.
_workspace = Path(__file__).resolve().parents[5]
if str(_workspace) not in sys.path:
    sys.path.insert(0, str(_workspace))
from market_observability.client import configure, RequestTelemetry, sanitize


class AthenaFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(sanitize({"level": record.levelname, "event": str(record.msg)}))


AthenaJsonFormatter = AthenaFormatter


def get_logger(name, *, component=None):
    return AthenaLoggerAdapter(logging.getLogger(name), {"component": component})


def configure_logging():
    return configure("ATHENA")


def install_request_logging(app):
    app.add_middleware(RequestTelemetry, client=configure_logging())


@contextmanager
def timed_operation(
    logger: AthenaLoggerAdapter,
    operation_name: str,
    *,
    component: str,
    level: int = logging.INFO,
    **start_fields: Any,
) -> Iterator[str]:
    """
    Log a complete operation lifecycle.

    Produces:

        operation_started
        operation_completed

    or:

        operation_failed
    """

    operation_id = f"op_{uuid.uuid4().hex[:12]}"
    started = time.perf_counter()

    from src.core.request_context import operation

    with operation(
        operation_name,
        component=component,
        operation_id=operation_id,
    ):
        logger.log(
            level,
            operation_name,
            extra={
                "athena_event": "operation_started",
                "athena_component": component,
                "athena_fields": {
                    "operation": operation_name,
                    **start_fields,
                },
            },
        )

        try:
            yield operation_id

        except Exception as exc:
            elapsed_ms = (
                time.perf_counter() - started
            ) * 1000

            logger.exception(
                operation_name,
                extra={
                    "athena_event": "operation_failed",
                    "athena_component": component,
                    "athena_fields": {
                        "operation": operation_name,
                        "duration_ms": round(
                            elapsed_ms,
                            2,
                        ),
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    },
                },
            )

            raise

        else:
            elapsed_ms = (
                time.perf_counter() - started
            ) * 1000

            logger.log(
                level,
                operation_name,
                extra={
                    "athena_event": "operation_completed",
                    "athena_component": component,
                    "athena_fields": {
                        "operation": operation_name,
                        "duration_ms": round(
                            elapsed_ms,
                            2,
                        ),
                    },
                },
            )


def log_progress(
    logger: AthenaLoggerAdapter,
    *,
    component: str,
    event: str,
    processed: int,
    total: int | None = None,
    succeeded: int | None = None,
    failed: int | None = None,
    signals: int | None = None,
    elapsed_ms: float | None = None,
    **fields: Any,
) -> None:
    """
    Standardized progress logging.

    Intended to be called periodically, not once per item.
    """

    payload: dict[str, Any] = {
        "processed": processed,
        **fields,
    }

    if total is not None:
        payload["total"] = total

    if succeeded is not None:
        payload["succeeded"] = succeeded

    if failed is not None:
        payload["failed"] = failed

    if signals is not None:
        payload["signals"] = signals

    if elapsed_ms is not None:
        payload["elapsed_ms"] = round(
            elapsed_ms,
            2,
        )

    logger.event(
        event,
        component=component,
        **payload,
    )