"""T-1769 (review MM-03): an MCP SSE call has ONE end-to-end deadline. Root cause: httpx's read timeout is per chunk,
so a stream that only sends heartbeats never timed out, and the ThreadPoolExecutor `with` block waited for that
coroutine on exit - the caller (candle / holdings sync) blocked forever after its own 35 s timeout. Fake transport only;
fabricated credentials, no network."""
from __future__ import annotations

import asyncio
import threading
import time

import httpx

from src.services import mcp_sse_client

KITE = "https://mcp.kite.trade/sse"


async def _heartbeats():
    while True:   # a server that is alive but never answers: comments only, never an event
        yield b": ping\n\n"
        await asyncio.sleep(0.02)


def test_a_heartbeat_only_stream_returns_none_within_the_deadline(monkeypatch):
    monkeypatch.setattr(mcp_sse_client, "_SSE_TIMEOUT", 0.5)
    monkeypatch.setattr(mcp_sse_client, "_TRANSPORT", httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=_heartbeats())))
    result: dict = {}

    def call():
        started = time.monotonic()
        result["value"] = mcp_sse_client.call_tool(KITE, "get_holdings", {})
        result["seconds"] = time.monotonic() - started

    caller = threading.Thread(target=call, daemon=True)
    caller.start()
    caller.join(timeout=5)   # the old code never returned (the test fails here instead of hanging)
    assert not caller.is_alive(), "call_tool blocked past its deadline"
    assert result["value"] is None
    assert result["seconds"] < 0.5 + 2
