"""Kite WebSocket subscription tiers (DF-4 / T-808, master prompt 4.3). Pure: no I/O, no clock.

The documented capacity (https://kite.trade/docs/connect/v3/websocket/, read 8 Oct 2026: 3 connections per API key,
3000 instruments per connection; re-read 22 Oct 2026) is shared by six tiers, highest priority first:

    D  active trade monitoring   manually confirmed open positions       full   never evicted by a lower tier
    C  options / futures         the Desk's contracts (pending, approaching, held ideas)   full
    P  fast-pass picks           contracts the ideas fast pass is about to read (T-2526)   full
    V  chart and page prices     a chart or page reading one instrument  full   evicted first (T-1314)
    B  candidate monitoring      the signal engine's underlying universe full   (fixed at start, never evicted)
    A  broad discovery           eligible underlyings beyond B           ltp    not configured yet

B is the engine's universe (subscribed at connect, full mode: the freshness checks need the exchange timestamp that
only full-mode packets carry). B is PINNED (T-1314): a read of a B token is answered from its ticks and never leased,
so it can never be evicted or unsubscribed. D, C, P and V are leased on the same connection inside
``min(ws.watch_max, capacity - |B|)``. When that room is full, a request evicts the lowest-tier lease (least recently
read first) only if its own tier is strictly higher; otherwise it is refused and counted. Nothing here claims
coverage a tier does not have: an unconfigured tier reports zero. The bar leases (``leases.max_contracts``) use the
same order inside their own cap (T-2526): D > C > P, a full cap evicts the lowest-tier, oldest bar lease.
"""
from __future__ import annotations

from typing import Mapping, Optional

ORDER = ("D", "C", "P", "V", "B", "A")           # highest priority first
RANK = {t: i for i, t in enumerate(ORDER)}       # lower = more important
MODE = {"D": "full", "C": "full", "P": "full", "V": "full", "B": "full", "A": "ltp"}
LABEL = {"D": "active trade monitoring", "C": "options and futures analysis", "P": "fast-pass picks",
         "V": "chart and page prices", "B": "candidate monitoring", "A": "broad market discovery"}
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
           evicted: Mapping[str, int], connections: int = 1) -> dict:
    """Per-tier coverage for health: what is subscribed, in which mode, and what was refused / evicted."""
    counts = {t: 0 for t in ORDER}
    for t, _ in leases.values():
        counts[t] += 1
    counts["B"] = universe
    out = {t: {"label": LABEL[t], "mode": MODE[t], "subscribed": counts[t], "refused": int(refused.get(t, 0)),
               "evicted": int(evicted.get(t, 0))} for t in ORDER}
    out["A"]["note"] = "not configured: no broad-discovery subscription (coverage is the B universe only)"
    used = universe + len(leases)
    return {"tiers": out, "capacity": capacity, "used": used, "free": max(0, capacity - used), "connections": connections,
            "source": "https://kite.trade/docs/connect/v3/websocket/ (3 connections x 3000 instruments, read 22 Oct 2026)"}
