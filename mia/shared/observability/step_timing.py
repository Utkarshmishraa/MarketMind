"""T-1928: per-step timing of one request, the one writer and reader of the standard ``Server-Timing`` header.

A handler marks its steps (``steps = StepTimer(); ...; steps.lap("rows")``) and sets
``response.headers[SERVER_TIMING] = steps.header()``; RequestTelemetry (client.py) records the parsed steps as
``steps_ms`` on that request's ``http_request`` event (slow requests are never sampled away), so a slow read in the
operations log names the step that took the time. Names are code identifiers, values milliseconds; nothing else.
Spec: https://www.w3.org/TR/server-timing/ (retrieved 25 Oct 2026)."""
from __future__ import annotations

import re
import time

SERVER_TIMING = "Server-Timing"
_ENTRY = re.compile(r"^\s*([A-Za-z0-9_-]{1,32})\s*;\s*dur=([0-9]+(?:\.[0-9]+)?)\s*$")


class StepTimer:
    """Wall time per named step (perf_counter): ``lap(name)`` closes the step that began at the previous lap (or at
    creation); a repeated name adds up. Steps keep the order first seen."""

    def __init__(self) -> None:
        self.steps: dict[str, float] = {}
        self._mark = time.perf_counter()

    def lap(self, name: str) -> None:
        now = time.perf_counter()
        self.steps[name] = self.steps.get(name, 0.0) + (now - self._mark) * 1000
        self._mark = now

    def header(self) -> str:
        return ", ".join(f"{name};dur={ms:.1f}" for name, ms in self.steps.items())


def parse_server_timing(value: bytes | str | None, limit: int = 12) -> dict[str, float]:
    """``Server-Timing`` -> {name: ms}; entries that are not ``name;dur=ms`` are skipped, at most ``limit``."""
    if not value:
        return {}
    text = value.decode("latin-1") if isinstance(value, bytes) else str(value)
    out: dict[str, float] = {}
    for part in text.split(",")[:limit]:
        match = _ENTRY.match(part)
        if match:
            out[match.group(1)] = float(match.group(2))
    return out
