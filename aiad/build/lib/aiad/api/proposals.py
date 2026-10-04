"""Server-side store for validated proposals awaiting an explicit Apply.

The browser only ever sees an opaque id. The content to write, the target project and the source
hashes live here, so a client cannot choose what gets written. Entries expire, are capped, and are
single-use: applying (or discarding) removes them, which also prevents replay.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class StoredProposal:
    project_id: str
    new_sources: dict[str, str]
    source_hashes: dict[str, str]
    created: float


class ProposalStore:
    def __init__(self, ttl_seconds: float = 1800.0, max_items: int = 20) -> None:
        self._ttl = ttl_seconds
        self._max = max_items
        self._items: dict[str, StoredProposal] = {}
        self._lock = threading.Lock()

    def _expire(self, now: float) -> None:
        for key in [k for k, v in self._items.items() if now - v.created > self._ttl]:
            del self._items[key]

    def put(self, project_id: str, new_sources: dict[str, str], source_hashes: dict[str, str]) -> str:
        now = time.monotonic()
        with self._lock:
            self._expire(now)
            while len(self._items) >= self._max:  # drop the oldest
                del self._items[min(self._items, key=lambda k: self._items[k].created)]
            key = secrets.token_urlsafe(24)
            self._items[key] = StoredProposal(project_id, dict(new_sources), dict(source_hashes), now)
            return key

    def take(self, key: str) -> StoredProposal | None:
        """Remove and return a proposal (single use), or None if unknown or expired."""
        now = time.monotonic()
        with self._lock:
            self._expire(now)
            return self._items.pop(key, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
