"""The collector's own /health answer, read once over HTTP (bounded). One reader for every caller in the ideas service:
the System page's data collection view (ideas.data_collection) and the alert producer's check while the host watchdog is
silent (ideas.alerts.watchdog_silent, T-3891). It reads no clock and loads nothing else of the service, so an alert
module may use it. Read-only: nothing here starts, stops or restarts anything."""
from __future__ import annotations

import os


def read(timeout_s: float) -> tuple[dict | None, str | None]:
    """(the collector's /health body, None), or (None, why) when it does not answer in ``timeout_s``."""
    import httpx
    from ideas.loopback_url import require_loopback
    base = require_loopback(os.environ.get("SIGNAL_ENGINE_URL"), "http://127.0.0.1:8005", "SIGNAL_ENGINE_URL")
    try:
        response = httpx.get(f"{base}/health", timeout=timeout_s)
        if response.status_code != 503:   # T-2067: 503 = capture down in session, its body still holds the counts
            response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return None, type(exc).__name__
    return (body, None) if isinstance(body, dict) else (None, "unexpected reply")
