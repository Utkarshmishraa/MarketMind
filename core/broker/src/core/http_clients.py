"""The server's shared HTTP clients (T-2996, 6 Nov 2026).

``dashboard_market._fetch`` and ``live_prices_service._orchestrator_quote`` built a new httpx client for every read
(``httpx.Client(...)`` / ``httpx.get``): a CA-bundle load (~35 ms of CPU holding the GIL, T-2391) and a new connection
each time, and connection-pool garbage per call. Each internal upstream now has ONE long-lived client per process,
made on first use (recreated if closed) and closed at shutdown by the app lifespan (``close_all``). httpx.Client is
thread safe, so the route worker threads share it; keep-alive connections are reused.

Broker's Kite REST client predates this module and stays in ``broker_positions.kite_client`` (T-2391).
"""
from __future__ import annotations

import threading

import httpx

_CLIENTS: dict[str, httpx.Client] = {}
_LOCK = threading.Lock()


def shared(name: str, timeout: float) -> httpx.Client:
    """The process's one client for upstream ``name`` (first caller's timeout; per-request timeouts still apply)."""
    with _LOCK:
        client = _CLIENTS.get(name)
        if client is None or client.is_closed:
            client = _CLIENTS[name] = httpx.Client(timeout=timeout)
        return client


def close_all() -> int:
    """Close and forget every shared client (app shutdown, and between tests); returns how many were open."""
    with _LOCK:
        clients = list(_CLIENTS.values())
        _CLIENTS.clear()
    for client in clients:
        client.close()
    return len(clients)
