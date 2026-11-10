"""Owner 10 Nov 2026 (Slow pages: Market data Instruments 724 ms against the 500 ms budget). Root cause: the instrument
dump is held in memory once a session day (kite.instruments), but every GET /api/market/instruments/{exchange} walked
its ~90,000 rows through FastAPI's jsonable_encoder and encoded them again on the event loop. The encoded body is now
kept per exchange and built again only when the held list itself changes (a new day's list, a retry's answer): the
list object kite.instruments returns is the version. Encoded off the event loop. Same body as before."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Callable


def _plain(value: Any):
    """What jsonable_encoder made of a non-JSON value in these rows: an ISO date or time, else its text."""
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


def encode(body: dict) -> bytes:
    return json.dumps(body, separators=(",", ":"), default=_plain).encode()


class KeptEncoding:
    """One encoded body per key, rebuilt only when the source object for that key is another one."""

    def __init__(self, encoder: Callable[[dict], bytes] = encode) -> None:
        self.encoder = encoder
        self.kept: dict[str, tuple[Any, bytes]] = {}
        self.encodes = 0

    async def body(self, key: str, source: Any, wrap: Callable[[Any], dict]) -> bytes:
        hit = self.kept.get(key)
        if hit is not None and hit[0] is source:
            return hit[1]
        raw = await asyncio.to_thread(self.encoder, wrap(source))
        self.encodes += 1
        self.kept[key] = (source, raw)
        return raw
