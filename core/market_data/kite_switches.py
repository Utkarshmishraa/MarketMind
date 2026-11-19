"""T-3418 (owner 12 Nov 2026): the owner's on / off switches of the read-only Kite readers, as market-data obeys them.

The switches live in the ideas service (ideas.runtime_switches, ``kite.<id>``, one per row of
core/config/kite_api_catalogue.yaml marked ``switch: true``; written only by the owner from System > Kite and accounts).
market-data reads them with GET {ORCHESTRATOR_API_BASE_URL}/api/ideas/ui-prefs/switches, at most once per
REFRESH_SECONDS. ``off(id)`` True = the owner switched that reader off: the reader is not called and its route answers
503 ``KITE_READ_SWITCHED_OFF`` (``switched_off_answer``), which every screen says as "switched off".

Unreadable switches (ideas restarting) keep the last values read; never read = every reader on (the catalogue's
default, the readers are in use). A switch only ever stops a read: nothing here calls Kite.

T-4199 (live 19 Nov 22:14-22:32, every ideas restart: ``kite_switches_unreadable`` at 22:32:46.6 and the basket-margin
read that began a second earlier answered in 1,074 ms, the 1 s connect timeout): the refresh used to run INSIDE the
request that found the values older than REFRESH_SECONDS, so every Kite reader waited for ideas' answer, or for its
timeout while ideas was restarting or busy (the switches read took 1,285 ms in the 22:39 perf probe). Now a read that
finds kept values younger than STALE_AFTER_SECONDS is answered with them at once and ONE refresh runs behind it; only
a read with nothing that young (the first one, or after a long pause) waits for the refresh, as before."""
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
STALE_AFTER_SECONDS = 45.0   # technical bound: kept values older than this are never served; a read waits for a fresh one
MESSAGE = "Switched off by the owner (System > Kite and accounts > Kite API list)"
_state: dict = {"at": None, "off": frozenset(), "task": None}


def reset() -> None:
    """Tests: forget the values read."""
    _state.update(at=None, off=frozenset(), task=None)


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


async def _refresh(now, transport) -> None:
    try:
        _state["off"] = await _read(transport)
    except (httpx.HTTPError, ValueError) as exc:   # the last values read stay in force
        log.warning("kite_switches_unreadable error=%s kept_off=%s", type(exc).__name__, sorted(_state["off"]))
    _state["at"] = now()


def _refreshing(now, transport) -> asyncio.Future:
    """The one refresh in flight (started when none runs on this loop)."""
    task = _state["task"]
    if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
        task = _state["task"] = asyncio.ensure_future(_refresh(now, transport))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # a refresh nobody awaits never warns
    return task


async def off(row_id: str, *, now=time.monotonic, transport=None) -> bool:
    """True when the owner switched the Kite reader ``row_id`` off. Values younger than REFRESH_SECONDS answer as they
    are; younger than STALE_AFTER_SECONDS they answer at once while one refresh runs behind them; older (or never
    read) the call waits for the refresh."""
    at = _state["at"]
    age = None if at is None else now() - at
    if age is None or age >= STALE_AFTER_SECONDS:
        await asyncio.shield(_refreshing(now, transport))
    elif age >= REFRESH_SECONDS:
        _refreshing(now, transport)
    return row_id in _state["off"]


def switched_off_answer() -> JSONResponse:
    """The route's answer for a switched-off reader: 503 with the fixed code and the plain line."""
    return JSONResponse({"detail": SWITCHED_OFF, "switched_off": True, "message": MESSAGE}, status_code=503,
                        headers={"Cache-Control": "no-store"})
