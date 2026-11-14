"""The current request's ids (T-3502): set by RequestTelemetry for each request a service answers, read by every log line
and forwarded on the service-to-service calls made while answering it, so web -> ideas -> market-data rows share one
correlation id. No imports from the rest of the package (client.py and service_token.py both read it)."""
from __future__ import annotations

import contextvars

CORRELATION_HEADER = "x-correlation-id"

request_id = contextvars.ContextVar("telemetry_request_id", default=None)
correlation_id = contextvars.ContextVar("telemetry_correlation_id", default=None)


def forwarded_headers() -> dict[str, str]:
    """The id an outgoing service call carries: the correlation id of the request being answered (the caller's own one
    when it sent one, else this request's id); {} outside a request. Each hop keeps its own request id (its http_request
    row), and the correlation id joins the hops."""
    cid = correlation_id.get() or request_id.get()
    return {CORRELATION_HEADER: cid} if cid else {}
