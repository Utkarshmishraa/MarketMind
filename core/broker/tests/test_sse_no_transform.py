"""T-1651 follow-up: every server event stream says no-transform, so the web app's Next proxy streams it.

Measured 24 Oct on a `next start` build through the /mia-backend/server rewrite: without no-transform Next gzips the
stream and five messages sent 0.7 s apart all arrived at 3.55 s; with it each arrived as sent.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.controllers import ticker_controller  # noqa: E402


def test_ticker_alerts_stream_says_no_transform():
    response = asyncio.run(ticker_controller.tickers_alerts_stream(since_id=0))  # infinite stream: read headers only
    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache, no-transform"
    assert response.headers["x-accel-buffering"] == "no"
