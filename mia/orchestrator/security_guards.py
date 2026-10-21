"""T-290 / T-289: response hardening headers and a system-clock sanity check. Read-only; no trading behaviour.

* Framing (FT-36): every response carries `Content-Security-Policy: frame-ancestors` (self plus the allowed
  origins, so the server page can still embed the dashboard) and `X-Frame-Options: SAMEORIGIN`. A response that
  already sets either keeps its own value.
* Host guard (F-5): enforced by `market_observability.web_guard` when MIA_HOST_GUARD=on. DECISION: it stays OFF by
  default because the phone gateway, WSL address and the Next rewrites must be checked live first; the switch is
  documented in docs/OPERATIONS.md and the settings registry (safety.host_guard).
* Clock (P1-8): `clock_status()` compares the system clock with chrony or timedatectl when present, or with a
  server `Date` header the caller already fetched; WARN above MIA_CLOCK_WARN_SECONDS (default 2).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from market_observability.web_guard import allowed_origins

DEFAULT_CLOCK_WARN_SECONDS = 2.0


def frame_ancestors_value(extra=()) -> str:
    return "frame-ancestors 'self' " + " ".join(sorted(allowed_origins(extra)))


def install_security_headers(app) -> None:
    value = frame_ancestors_value()

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", value)
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response


def clock_warn_seconds(env=None) -> float:
    raw = (env if env is not None else os.environ).get("MIA_CLOCK_WARN_SECONDS", "")
    try:
        value = float(raw)
        return value if value > 0 else DEFAULT_CLOCK_WARN_SECONDS
    except ValueError:
        return DEFAULT_CLOCK_WARN_SECONDS


def offset_from_date_header(date_header: str, received_at: datetime | None = None) -> float | None:
    """Seconds the local clock is AHEAD of the server (positive) or behind (negative); None if unparseable."""
    try:
        server = parsedate_to_datetime(date_header)
    except (TypeError, ValueError):
        return None
    if server.tzinfo is None:
        server = server.replace(tzinfo=timezone.utc)
    return ((received_at or datetime.now(timezone.utc)) - server).total_seconds()


def parse_chrony_tracking(text: str) -> float | None:
    """`System time : 0.000123 seconds fast of NTP time` -> +0.000123 (local ahead); slow -> negative."""
    match = re.search(r"System time\s*:\s*([0-9.]+) seconds (fast|slow)", text or "")
    if not match:
        return None
    return float(match.group(1)) * (1 if match.group(2) == "fast" else -1)


def _run(args: list[str]) -> str | None:
    if not shutil.which(args[0]):
        return None
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def clock_status(date_header: str | None = None, *, runner=_run, env=None) -> dict:
    """OK / WARN / UNKNOWN with the offset and its source. Never raises, never changes the clock."""
    threshold = clock_warn_seconds(env)
    offset, source = None, None
    if date_header:
        offset, source = offset_from_date_header(date_header), "server Date header"
    if offset is None:
        offset = parse_chrony_tracking(runner(["chronyc", "tracking"]) or "")
        source = "chronyc" if offset is not None else None
    if offset is None:
        synced = (runner(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]) or "").strip().lower()
        if synced in {"yes", "no"}:
            return {"status": "OK" if synced == "yes" else "WARN", "offset_seconds": None, "source": "timedatectl",
                    "ntp_synchronized": synced == "yes", "threshold_seconds": threshold}
        return {"status": "UNKNOWN", "offset_seconds": None, "source": None, "threshold_seconds": threshold}
    return {"status": "WARN" if abs(offset) > threshold else "OK", "offset_seconds": round(offset, 3),
            "source": source, "threshold_seconds": threshold}
