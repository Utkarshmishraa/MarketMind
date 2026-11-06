"""Kite WebSocket subscription tiers (DF-4 / T-808, master prompt 4.3). Pure: no I/O, no clock.

The documented capacity (https://kite.trade/docs/connect/v3/websocket/, read 8 Oct 2026: 3 connections per API key,
3000 instruments per connection; re-read 22 Oct 2026) is shared by six tiers, highest priority first:

    D  active trade monitoring   manually confirmed open positions       full   never evicted by a lower tier
    C  options / futures         the Desk's contracts (pending, approaching, held ideas)   full
    P  fast-pass picks           contracts the ideas fast pass is about to read (T-2526)   full
    V  chart and page prices     a chart or page reading one instrument  full   evicted first (T-1314)
    B  candidate monitoring      the signal engine's underlying universe full   (fixed at start, never evicted)
    A  stream-only stocks        liquid stocks beyond B (T-3050)         full   (fixed at start, first to be trimmed)

B is the engine's universe (subscribed at connect, full mode: the freshness checks need the exchange timestamp that
only full-mode packets carry). B is PINNED (T-1314): a read of a B token is answered from its ticks and never leased,
so it can never be evicted or unsubscribed. A is pinned too, inside what ``ws.instrument_ceiling`` leaves after B and the
whole lease room, so it never takes room from a held contract or an index (``full`` because only full packets carry the
exchange time the 1m bars and tick tape use). D, C, P and V are leased on the same connection inside
``min(ws.watch_max, capacity - |B|)``. When that room is full, a request evicts the lowest-tier lease (least recently
read first) only if its own tier is strictly higher; otherwise it is refused and counted. Nothing here claims
coverage a tier does not have: an unconfigured tier reports zero. The bar leases (``leases.max_contracts``) use the
same order inside their own cap (T-2526): D > C > P, a full cap evicts the lowest-tier, oldest bar lease.
"""
from __future__ import annotations

from typing import Mapping, Optional

ORDER = ("D", "C", "P", "V", "B", "A")           # highest priority first
RANK = {t: i for i, t in enumerate(ORDER)}       # lower = more important
MODE = {t: "full" for t in ORDER}
LABEL = {"D": "active trade monitoring", "C": "options and futures analysis", "P": "fast-pass picks",
         "V": "chart and page prices", "B": "candidate monitoring", "A": "stream-only stocks"}
LEASABLE = ("D", "C", "P", "V")


def normalise(tier: Optional[str], default: str = "D") -> str:
    """A requested lease tier; unknown or non-leasable values fall back to ``default`` (positions, the only caller)."""
    t = str(tier or default).strip().upper()
    return t if t in LEASABLE else default


def eviction_victim(leases: Mapping[int, tuple[str, float]], tier: str) -> Optional[int]:
    """The lease to drop so a ``tier`` request fits, or None (refuse). ``leases``: token -> (tier, stamp), the stamp
    being the last read (watch leases) or the start (bar leases). Only a strictly lower tier is evicted, and among
    those the lowest tier, then the smallest stamp (least recently read / oldest)."""
    want = RANK[tier]
    lower = [(RANK[t], start, tok) for tok, (t, start) in leases.items() if RANK[t] > want]
    if not lower:
        return None
    worst = max(r for r, _, _ in lower)
    return min((start, tok) for r, start, tok in lower if r == worst)[1]


def report(universe: int, leases: Mapping[int, tuple[str, float]], capacity: int, refused: Mapping[str, int],
           evicted: Mapping[str, int], connections: int = 1, stream_stocks: int = 0) -> dict:
    """Per-tier coverage for health: what is subscribed, in which mode, and what was refused / evicted."""
    counts = {t: 0 for t in ORDER}
    for t, _ in leases.values():
        counts[t] += 1
    counts["B"], counts["A"] = universe, stream_stocks
    out = {t: {"label": LABEL[t], "mode": MODE[t], "subscribed": counts[t], "refused": int(refused.get(t, 0)),
               "evicted": int(evicted.get(t, 0))} for t in ORDER}
    used = universe + stream_stocks + len(leases)
    return {"tiers": out, "capacity": capacity, "used": used, "free": max(0, capacity - used), "connections": connections,
            "source": "https://kite.trade/docs/connect/v3/websocket/ (3 connections x 3000 instruments, read 22 Oct 2026)"}


def instrument_capacity(*, core: int, stream_stocks: int, stream_wanted: int, watching: int, limit: int, ceiling: int,
                        warn_pct: float) -> dict:
    """T-3050, the one health number: instruments on the socket against Kite's limit. ``core``: everything pinned but the
    stream-only stocks (indices, their futures, F&O stocks); ``watching``: leased contracts on the socket now. ``warn``
    when the socket is at ``warn_pct`` of the limit or a wanted stream-only stock did not fit."""
    used = core + stream_stocks + watching
    trimmed = max(0, stream_wanted - stream_stocks)
    near = used >= limit * warn_pct / 100.0
    return {"used": used, "limit": limit, "free": max(0, limit - used), "used_pct": round(100.0 * used / limit, 1),
            "ceiling": ceiling, "warn_pct": warn_pct, "core": core, "stream_stocks": stream_stocks,
            "stream_stocks_wanted": stream_wanted, "stream_stocks_trimmed": trimmed, "leased_now": watching,
            "level": "warn" if near or trimmed else "ok"}
