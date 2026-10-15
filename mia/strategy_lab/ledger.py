"""Signal research ledger (master prompt 8.5): every research decision, CANDIDATE or REJECTED, with its strategy
version, features, levels, product views and data quality. One row per (strategy, symbol, direction, session, bar):
re-evaluating the same closed bar never duplicates it. An alert is not a trade: outcomes are attached later."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict
from typing import Callable

from strategy_lab.strategies import Decision

_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_ledger (
    decision_id TEXT PRIMARY KEY, session TEXT NOT NULL, at TEXT NOT NULL, strategy_id TEXT NOT NULL,
    version TEXT NOT NULL, stage TEXT NOT NULL, spec_fingerprint TEXT NOT NULL, symbol TEXT NOT NULL,
    direction TEXT NOT NULL, status TEXT NOT NULL, trigger REAL, invalidation REAL, targets_json TEXT,
    reasons_json TEXT, features_json TEXT, products_json TEXT, data_quality_json TEXT, delivery TEXT
);
CREATE INDEX IF NOT EXISTS research_ledger_session ON research_ledger (session, strategy_id);
"""


def decision_id(d: Decision) -> str:
    key = f"{d.strategy_id}|{d.version}|{d.symbol}|{d.direction}|{d.at.isoformat()}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


class ResearchLedger:
    def __init__(self, connect: Callable[[], sqlite3.Connection]):
        self._conn, self._lock = connect(), threading.Lock()     # one WAL connection (connect_db), serialised
        with self._lock:
            self._conn.executescript(_SCHEMA)

    def record(self, d: Decision, fingerprint: str, products: dict, delivery: str | None = None) -> bool:
        """True when the row is new (a repeated closed bar is ignored)."""
        row = (decision_id(d), d.at.date().isoformat(), d.at.isoformat(), d.strategy_id, d.version, d.stage,
               fingerprint, d.symbol, d.direction, d.status, d.trigger, d.invalidation, json.dumps(list(d.targets)),
               json.dumps(list(d.reasons)), json.dumps(d.features, default=str), json.dumps(products),
               json.dumps(d.data_quality), delivery)
        with self._lock:
            cur = self._conn.execute("INSERT OR IGNORE INTO research_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
            return cur.rowcount == 1

    def first_today(self, strategy_id: str, symbol: str, direction: str, session: str) -> bool:
        """No CANDIDATE yet today for this strategy, symbol and direction (one candidate per day each)."""
        with self._lock:
            hit = self._conn.execute("SELECT 1 FROM research_ledger WHERE strategy_id=? AND symbol=? AND direction=? AND "
                               "session=? AND status='CANDIDATE' LIMIT 1",
                               (strategy_id, symbol, direction, session)).fetchone()
        return hit is None

    def rows(self, session: str, limit: int = 500) -> list[dict]:
        with self._lock:
            got = self._conn.execute("SELECT * FROM research_ledger WHERE session=? ORDER BY at DESC LIMIT ?",
                               (session, limit)).fetchall()
        out = []
        for r in got:
            item = dict(r)
            for k in ("targets_json", "reasons_json", "features_json", "products_json", "data_quality_json"):
                item[k[:-5]] = json.loads(item.pop(k) or "null")
            out.append(item)
        return out


def as_dict(d: Decision) -> dict:
    out = asdict(d)
    out["at"] = d.at.isoformat()
    return out
