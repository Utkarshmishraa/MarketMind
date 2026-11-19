"""T-3758 (roadmap Phase 1, design V-04 of the product-vision review): your own watch list kept on the server.

The Charts manual watch lived only in one browser (localStorage), so MarketMind could not scan, rank or report your own
names and a name added on the phone never showed on the PC. The list is now a small owner store in the Tracker's SQLite
(table ``user_watch``): symbol, kind, exchange, label, note, source, added_at. Charts reads it from here; the first load of
the browser imports the old browser list once (``imported`` says it has) and deletes the old key.

EVIDENCE ONLY: a watched name is never an idea, an alert, a trade or an order; nothing here places, modifies or cancels an
order and nothing reads this list to decide, gate, rank or size anything (a later feed row may read it as a labelled
"your name" tier). Every write goes through the Tracker's service-token guard (api.install_service_token_guard).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

MAX_WATCHED = 60                        # technical: one person's list, not a database (the browser kept 12)
EXCHANGES = ("NSE", "BSE", "NFO", "BFO")
SYMBOL = re.compile(r"^[A-Z0-9&.-]{1,30}$")
SOURCES = ("MANUAL", "BROWSER_IMPORT")
LABEL = "Your watch list: names you chose, kept on the server. Evidence only, never an idea, an alert or an order."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_watch (
    kind TEXT NOT NULL,
    exchange TEXT NOT NULL DEFAULT '',
    symbol TEXT NOT NULL,
    label TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (kind, exchange, symbol)
);
CREATE TABLE IF NOT EXISTS user_watch_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def watch_key(item: dict) -> str:
    """The one key of a watched name (the same spelling as the browser's manualWatchKey): kind:exchange:symbol."""
    return f"{item['kind']}:{item.get('exchange') or ''}:{item['symbol']}"


def clean(raw: Any) -> dict | None:
    """One watched name as stored, or None when it is not a name (an unknown kind, a symbol with a space)."""
    if not isinstance(raw, dict) or raw.get("kind") not in ("index", "stock"):
        return None
    symbol = str(raw.get("symbol") or "").strip().upper()
    if not SYMBOL.match(symbol):
        return None
    exchange = str(raw.get("exchange") or "").strip().upper()
    exchange = exchange if exchange in EXCHANGES and raw["kind"] == "stock" else ""
    return {"kind": raw["kind"], "exchange": exchange, "symbol": symbol,
            "label": (str(raw.get("label") or symbol).strip()[:80] or symbol), "note": str(raw.get("note") or "").strip()[:200]}


class WatchIn(BaseModel):
    """POST body: one name (``item``) or several (``items``, the browser's one-time import). ``source`` BROWSER_IMPORT marks
    the import done, even when the browser list was empty."""
    model_config = ConfigDict(extra="forbid")
    item: dict | None = None
    items: list[dict] | None = Field(default=None, max_length=200)
    source: Literal["MANUAL", "BROWSER_IMPORT"] = "MANUAL"


class WatchStore:
    """The list in the Tracker's SQLite through ``TradeRepository.connect()`` (WAL + busy_timeout)."""

    def __init__(self, repo) -> None:
        self.repo = repo

    def _ensure(self, conn) -> None:
        conn.executescript(_SCHEMA)

    def listing(self) -> dict:
        """The list. A read never writes (every Tracker GET leaves the database unchanged, test_t977): before the first write
        there is no table yet and the list is empty."""
        with self.repo.connect() as conn:
            made = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('user_watch', 'user_watch_meta')").fetchone()[0]
            rows = [dict(r) for r in conn.execute("SELECT * FROM user_watch ORDER BY added_at DESC, symbol")] if made == 2 else []
            done = conn.execute("SELECT value FROM user_watch_meta WHERE key='browser_import'").fetchone() if made == 2 else None
        items = [{**r, "key": watch_key(r)} for r in rows]
        return {"items": items, "count": len(items), "max": MAX_WATCHED, "imported": bool(done), "source": "TRACKER_STORE",
                "evidence_only": True, "label": LABEL}

    def add(self, raws: list[dict], source: str, now: datetime | None = None) -> dict:
        """Add names (newest first by ``added_at``); a name already on the list keeps its time and takes a new note or label.
        -> {added, kept, refused (not a name), full (over MAX_WATCHED)}."""
        at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
        added = kept = refused = full = 0
        with self.repo.connect() as conn:
            self._ensure(conn)
            total = conn.execute("SELECT COUNT(*) FROM user_watch").fetchone()[0]
            for raw in raws:
                item = clean(raw)
                if item is None:
                    refused += 1
                    continue
                had = conn.execute("SELECT 1 FROM user_watch WHERE kind=? AND exchange=? AND symbol=?",
                                   (item["kind"], item["exchange"], item["symbol"])).fetchone()
                if had:
                    conn.execute("UPDATE user_watch SET label=?, note=CASE WHEN ?<>'' THEN ? ELSE note END "
                                 "WHERE kind=? AND exchange=? AND symbol=?",
                                 (item["label"], item["note"], item["note"], item["kind"], item["exchange"], item["symbol"]))
                    kept += 1
                elif total >= MAX_WATCHED:
                    full += 1
                else:
                    conn.execute("INSERT INTO user_watch(kind, exchange, symbol, label, note, source, added_at) VALUES (?,?,?,?,?,?,?)",
                                 (item["kind"], item["exchange"], item["symbol"], item["label"], item["note"], source, at))
                    added += 1
                    total += 1
            if source == "BROWSER_IMPORT":
                conn.execute("INSERT OR REPLACE INTO user_watch_meta(key, value) VALUES ('browser_import', ?)", (at,))
        return {"added": added, "kept": kept, "refused": refused, "full": full}

    def remove(self, key: str) -> bool:
        parts = str(key).split(":", 2)
        if len(parts) != 3:
            return False
        with self.repo.connect() as conn:
            self._ensure(conn)
            return conn.execute("DELETE FROM user_watch WHERE kind=? AND exchange=? AND symbol=?", tuple(parts)).rowcount > 0


def personal_watch_router(repo) -> APIRouter:
    store = WatchStore(repo)
    router = APIRouter()

    @router.get("/api/trades/personal/watch")
    async def watch_list() -> dict[str, Any]:
        return store.listing()

    @router.post("/api/trades/personal/watch", status_code=201)
    async def watch_add(body: WatchIn) -> dict[str, Any]:
        raws = [*(body.items or []), *([body.item] if body.item else [])]
        if not raws and body.source != "BROWSER_IMPORT":
            raise HTTPException(422, "send one name (item) or several (items)")
        return {"status": "recorded", **store.add(raws, body.source), **store.listing()}

    @router.delete("/api/trades/personal/watch/{key}")
    async def watch_remove(key: str) -> dict[str, Any]:
        return {"status": "removed" if store.remove(key) else "not on the list", **store.listing()}

    return router
