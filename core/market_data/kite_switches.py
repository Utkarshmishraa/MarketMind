"""T-3418 (owner 12 Nov 2026): the owner's on / off switches of the read-only Kite readers, as market-data obeys them.

The switches live in the ideas service (ideas.runtime_switches, ``kite.<id>``, one per row of
core/config/kite_api_catalogue.yaml marked ``switch: true``; written only by the owner from System > Kite and accounts).
market-data reads them with GET {ORCHESTRATOR_API_BASE_URL}/api/ideas/ui-prefs/switches, at most once per
REFRESH_SECONDS. ``off(id)`` True = the owner switched that reader off: the reader is not called and its route answers
503 ``KITE_READ_SWITCHED_OFF`` (``switched_off_answer``), which every screen says as "switched off".

Unreadable switches (ideas restarting) keep the last values read; never read = every reader on (the catalogue's
default, the readers are in use). A switch only ever stops a read: nothing here calls Kite."""
from __future__ import annotations

import asyncio
import logging
import os
import time

import httpx
from fastapi.responses import JSONResponse

from shared.contracts.kite_api_catalogue import SWITCH_PREFIX, SWITCHED_OFF

log = logging.getLogger(__name__)

BASE_URL_ENV = "ORCHESTRATOR_API_BASE_URL"
DEFAULT_URL = "http://127.0.0.1:8001"
PATH = "/api/ideas/ui-prefs/switches"
REFRESH_SECONDS = 15.0    # technical bound: a flip applies within this many seconds (no trading value)
MESSAGE = "Switched off by the owner (System > Kite and accounts > Kite API list)"
_state: dict = {"at": None, "off": frozenset()}
_lock = asyncio.Lock()


def reset() -> None:
    """Tests: forget the values read."""
    _state.update(at=None, off=frozenset())


def off_ids(body) -> frozenset[str]:
    """The Kite reader ids the owner switched off, from the ideas switches answer."""
    switches = body.get("switches") if isinstance(body, dict) else None
    if not isinstance(switches, dict):
        raise ValueError("not the switches answer")
    return frozenset(name[len(SWITCH_PREFIX):] for name, sw in switches.items()
                     if name.startswith(SWITCH_PREFIX) and isinstance(sw, dict) and sw.get("value") is False)


async def _read(transport=None) -> frozenset[str]:
    base = os.getenv(BASE_URL_ENV, DEFAULT_URL).strip().rstrip("/") or DEFAULT_URL
    async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(3.0, connect=1.0)) as client:
        response = await client.get(base + PATH)
        response.raise_for_status()
        return off_ids(response.json())


async def off(row_id: str, *, now=time.monotonic, transport=None) -> bool:
    """True when the owner switched the Kite reader ``row_id`` off (re-read at most once per REFRESH_SECONDS)."""
    async with _lock:
        if _state["at"] is None or now() - _state["at"] >= REFRESH_SECONDS:
            try:
                _state["off"] = await _read(transport)
            except (httpx.HTTPError, ValueError) as exc:   # the last values read stay in force
                log.warning("kite_switches_unreadable error=%s kept_off=%s", type(exc).__name__, sorted(_state["off"]))
            _state["at"] = now()
    return row_id in _state["off"]


def switched_off_answer() -> JSONResponse:
    """The route's answer for a switched-off reader: 503 with the fixed code and the plain line."""
    return JSONResponse({"detail": SWITCHED_OFF, "switched_off": True, "message": MESSAGE}, status_code=503,
                        headers={"Cache-Control": "no-store"})
