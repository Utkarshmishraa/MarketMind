"""
Request and operation correlation context.

The same correlation identifiers are propagated through synchronous and
asyncio-based work so a single request can be followed across services.
"""

from __future__ import annotations

import contextvars
import uuid
from contextlib import contextmanager
from typing import Iterator


request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_request_id",
    default="-",
)

correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_correlation_id",
    default="-",
)

operation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_operation_id",
    default="-",
)

component_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_component",
    default="-",
)

client_page_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_client_page",
    default="-",
)

client_action_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "athena_client_action",
    default="-",
)


def new_id(prefix: str) -> str:
    """Generate a short human-readable correlation identifier."""

    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def get_request_id() -> str:
    return request_id_var.get()


def get_correlation_id() -> str:
    return correlation_id_var.get()


def get_operation_id() -> str:
    return operation_id_var.get()


def get_component() -> str:
    return component_var.get()


def set_request_context(
    *,
    request_id: str | None = None,
    correlation_id: str | None = None,
    client_page: str | None = None,
    client_action: str | None = None,
) -> tuple:
    """
    Install request-level context.

    Returns tokens that must be passed to reset_request_context().
    """

    request_id_value = request_id or new_id("req")
    correlation_id_value = correlation_id or request_id_value

    return (
        request_id_var.set(request_id_value),
        correlation_id_var.set(correlation_id_value),
        client_page_var.set(client_page or "-"),
        client_action_var.set(client_action or "-"),
    )


def reset_request_context(tokens: tuple) -> None:
    """Restore the previous request context."""

    if len(tokens) != 4:
        return

    request_token, correlation_token, page_token, action_token = tokens

    request_id_var.reset(request_token)
    correlation_id_var.reset(correlation_token)
    client_page_var.reset(page_token)
    client_action_var.reset(action_token)


@contextmanager
def operation(
    name: str,
    *,
    component: str = "-",
    operation_id: str | None = None,
) -> Iterator[str]:
    """
    Establish an operation context.

    Example:

        with operation("news_ingestion", component="news") as op_id:
            ...

    Nested operations receive their own operation ID while preserving the
    request and correlation IDs.
    """

    op_id = operation_id or new_id("op")

    operation_token = operation_id_var.set(op_id)
    component_token = component_var.set(component)

    try:
        yield op_id
    finally:
        operation_id_var.reset(operation_token)
        component_var.reset(component_token)


def context_values() -> dict[str, str]:
    """Return the current correlation context as a plain dictionary."""

    return {
        "request_id": get_request_id(),
        "correlation_id": get_correlation_id(),
        "operation_id": get_operation_id(),
        "component": get_component(),
        "client_page": client_page_var.get(),
        "client_action": client_action_var.get(),
    }