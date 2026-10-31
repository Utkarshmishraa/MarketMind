"""The server's one Server-Sent-Events response (T-1651 follow-up).

Browsers reach the server only through the web app's `/mia-backend/server` rewrite (T-1209: no Next handler re-streams it).
Next's response compression gzips a proxied text/event-stream and holds every message until the stream ends unless
the response says `Cache-Control: no-transform` (measured 24 Oct on a `next start` build: five messages sent 0.7 s
apart all arrived at 3.55 s; with no-transform each arrived as sent).
"""
from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


def sse_response(events: AsyncIterator[str], status_code: int = 200) -> StreamingResponse:
    return StreamingResponse(events, media_type="text/event-stream", status_code=status_code, headers=SSE_HEADERS)
