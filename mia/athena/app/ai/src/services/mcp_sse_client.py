"""
Minimal async MCP-over-SSE client.

Implements just enough of the MCP transport specification (2024-11-05) to
connect to a remote SSE-based MCP server (e.g. https://mcp.kite.trade/sse),
initialize a session, call a single tool, and return the result.

MCP SSE message flow:
  1.  GET  <server_url>          → opens persistent SSE stream
  2.  SSE  event:endpoint        → server sends the POST message endpoint URL
  3.  POST <msg_url>  initialize request  (id=1)
  4.  SSE  event:message         → initialize response  (id=1)
  5.  POST <msg_url>  notifications/initialized  (no id — notification)
  6.  POST <msg_url>  tools/call request  (id=2)
  7.  SSE  event:message         → tools/call response  (id=2)

Reference: https://spec.modelcontextprotocol.io/specification/2024-11-05/transport/
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)

_SSE_TIMEOUT = 30        # seconds to wait for the full tool-call round-trip
_POST_TIMEOUT = 15       # seconds for each individual POST
_INIT_REQ_ID = 1
_TOOL_REQ_ID = 2
_TRANSPORT: httpx.AsyncBaseTransport | None = None  # test seam only; None = real network


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def is_sse_url(server: str) -> bool:
    """Return True when *server* is an HTTP/HTTPS URL (i.e. remote SSE server)."""
    return server.startswith("http://") or server.startswith("https://")


def call_tool(
    server_url: str,
    tool_name: str,
    arguments: dict[str, Any],
) -> list | dict | None:
    """
    Synchronous entry point — connects to an MCP SSE server, calls *tool_name*
    with *arguments*, and returns the parsed result.

    Returns None on any failure (connection refused, auth error, timeout, etc.).

    Auth: reads ZERODHA_API_KEY + ZERODHA_ACCESS_TOKEN from the environment.
    If both are present, they are sent as a Kite-style Authorization header.
    """
    from src.services import broker_config_service

    problem = broker_config_service.mcp_url_problem(server_url)
    if problem:
        # R-004: never attach credentials to a destination off the allowlist (URL deliberately not logged).
        log.warning("Refusing MCP call: %s. Account marked config_invalid.", problem)
        broker_config_service.mark_config_invalid(server_url)
        return None
    auth_headers = _build_auth_headers()
    coro = _call_tool_async(server_url, tool_name, arguments, auth_headers)

    # Run in a dedicated thread so we never conflict with an existing event loop
    # (FastAPI runs sync handlers in a threadpool that may share the main loop).
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as exe:
        future = exe.submit(asyncio.run, coro)
        try:
            return future.result(timeout=_SSE_TIMEOUT + 5)
        except concurrent.futures.TimeoutError:
            log.warning("MCP SSE call timed out: %s / %s", server_url, tool_name)
            return None
        except Exception as exc:
            log.warning("MCP SSE call failed: %s", exc)
            return None


# ---------------------------------------------------------------------------
# Internal async implementation
# ---------------------------------------------------------------------------

def _build_auth_headers() -> dict[str, str]:
    api_key = os.environ.get("ZERODHA_API_KEY", "").strip()
    access_token = os.environ.get("ZERODHA_ACCESS_TOKEN", "").strip()
    if api_key and access_token:
        return {
            "Authorization": f"token {api_key}:{access_token}",
            "X-Kite-Version": "3",
        }
    return {}


async def _call_tool_async(
    server_url: str,
    tool_name: str,
    arguments: dict[str, Any],
    auth_headers: dict[str, str],
) -> list | dict | None:
    """Open SSE connection, complete MCP handshake, execute one tool call."""

    connect_headers = {
        "Accept": "text/event-stream",
        "Cache-Control": "no-cache",
        **auth_headers,
    }

    # Mutable state shared between SSE reader and background POST tasks
    msg_url: list[str] = []          # filled on first endpoint event
    init_done = [False]
    tool_sent = [False]

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10, read=_SSE_TIMEOUT, write=_POST_TIMEOUT, pool=5),
            follow_redirects=False,  # R-004: a redirect must never carry the Authorization header elsewhere
            transport=_TRANSPORT,
        ) as client:

            async def _post(payload: dict[str, Any]) -> None:
                """Fire-and-forget POST to the MCP message endpoint."""
                if not msg_url:
                    return
                try:
                    await client.post(
                        msg_url[0],
                        json=payload,
                        headers={"Content-Type": "application/json"},
                        timeout=_POST_TIMEOUT,
                    )
                except Exception as exc:
                    log.debug("MCP POST error: %s", exc)

            async with client.stream("GET", server_url, headers=connect_headers) as sse_resp:
                if sse_resp.status_code == 401:
                    log.warning(
                        "MCP server %s requires authentication. "
                        "Connect via Settings → Zerodha API Connection first.",
                        server_url,
                    )
                    return None
                if sse_resp.status_code != 200:
                    log.warning(
                        "MCP SSE connection returned HTTP %d for %s",
                        sse_resp.status_code,
                        server_url,
                    )
                    return None

                ev_type = ""
                data_lines: list[str] = []

                async for raw_line in sse_resp.aiter_lines():
                    line = raw_line.rstrip()

                    if not line:
                        # --- End of SSE event block; process it ---
                        data = "\n".join(data_lines).strip()
                        data_lines = []

                        if ev_type == "endpoint" and not msg_url and data:
                            # Build the absolute message URL
                            base = server_url.rsplit("/sse", 1)[0]
                            ep = data if data.startswith("http") else base + data
                            from src.services import broker_config_service as _bcs
                            if _bcs.mcp_url_problem(ep):
                                log.warning("MCP server sent an off-allowlist message endpoint; ignoring")
                                return None
                            msg_url.append(ep)
                            log.debug("MCP message endpoint: %s", ep)

                            # Step 3: send initialize request
                            asyncio.create_task(_post({
                                "jsonrpc": "2.0",
                                "id": _INIT_REQ_ID,
                                "method": "initialize",
                                "params": {
                                    "protocolVersion": "2024-11-05",
                                    "capabilities": {},
                                    "clientInfo": {"name": "athena", "version": "1.0"},
                                },
                            }))

                        elif ev_type == "message" and data:
                            try:
                                msg: dict = json.loads(data)
                            except json.JSONDecodeError:
                                ev_type = ""
                                continue

                            if "error" in msg:
                                log.warning("MCP error response: %s", msg["error"])
                                return None

                            msg_id = msg.get("id")

                            # Step 4 → 5 → 6: initialize response received
                            if msg_id == _INIT_REQ_ID and not init_done[0]:
                                init_done[0] = True
                                # Step 5: send initialized notification (no id)
                                asyncio.create_task(_post({
                                    "jsonrpc": "2.0",
                                    "method": "notifications/initialized",
                                }))
                                # Step 6: send tool call
                                if not tool_sent[0]:
                                    tool_sent[0] = True
                                    asyncio.create_task(_post({
                                        "jsonrpc": "2.0",
                                        "id": _TOOL_REQ_ID,
                                        "method": "tools/call",
                                        "params": {
                                            "name": tool_name,
                                            "arguments": arguments,
                                        },
                                    }))

                            # Step 7: tool call response
                            elif msg_id == _TOOL_REQ_ID:
                                return _extract_content(msg)

                        ev_type = ""
                        continue

                    if line.startswith("event:"):
                        ev_type = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].strip())

    except httpx.ConnectError as exc:
        log.warning("Cannot reach MCP server %s: %s", server_url, exc)
    except httpx.TimeoutException:
        log.warning("MCP SSE timed out: %s / %s", server_url, tool_name)
    except Exception as exc:
        log.warning("Unexpected error in MCP SSE client: %s", exc)

    return None


def _extract_content(msg: dict) -> list | dict | None:
    """Parse the tool result from an MCP tools/call response."""
    result = msg.get("result", {})
    content_list: list[dict] = result.get("content", [])
    for item in content_list:
        if item.get("type") == "text":
            text = item.get("text", "")
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    # Fallback: return the raw result dict
    return result or None
