"""T-1651 follow-up: every server event stream says no-transform, so the web app's Next proxy streams it.

Measured 24 Oct on a `next start` build through the /api/broker rewrite: without no-transform Next gzips the
stream and five messages sent 0.7 s apart all arrived at 3.55 s; with it each arrived as sent.
"""
from __future__ import annotations

import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.controllers.sse import sse_response  # noqa: E402


async def _events():
    yield "data: {}\n\n"


def test_the_one_event_stream_response_says_no_transform():
    """T-3610: the ticker alert stream is deleted; the prices stream is the server's stream (prices_controller), built by
    this one response."""
    response = sse_response(_events())
    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert response.headers["x-accel-buffering"] == "no"
