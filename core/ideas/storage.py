from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared.observability.sqlite_pool import pooled_connection
from ideas.side_stores import decode_evidence, evidence_store
from ideas.sqlite_rows import rows_at_once
from ideas import clock as clk


def utc_iso(value: datetime | None = None) -> str:
    current = value or clk.now()
    return current.astimezone(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


READ_BUSY_MS = 500   # T-374: short busy_timeout for read paths (the 30 s default stays for writers)


# T-2438: tables of the NIFTY decision engine retired in T-2144, dropped at schema setup (owner 30 Oct)
RETIRED_ENGINE_TABLES = ("provider_health", "observations", "technical_snapshots", "breadth_snapshots", "forecasts")

class Repository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        # T-567: append-only decision evidence (~80 MB/day) is kept out of the trading database's write lock.
        self.evidence = evidence_store(database_path)

    @contextmanager
    def connect(self, busy_ms: int = 30000) -> Iterator[sqlite3.Connection]:
        # T-374 (M-003): read paths on a request/loop thread pass a short busy_ms (BUSY = retry on the next tick).
        # T-565: one long-lived connection per database per thread (WAL kept alive, synchronous=NORMAL); commit on
        # success, rollback on error, exactly as before. See shared/observability/sqlite_pool.py.
        with pooled_connection(self.database_path, busy_ms=busy_ms, foreign_keys=True) as connection:
            yield connection

    def initialize(self) -> None:
        self.evidence.initialize()
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    conflict INTEGER NOT NULL,
                    data_confidence TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_decisions_created
                    ON decisions(created_at DESC);
                -- T-567: decision_evidence lives in <stem>-evidence.sqlite3 (ideas/side_stores.py).
                CREATE TABLE IF NOT EXISTS paper_trades (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS regime_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    trend_score INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_regime_snapshots_time
                    ON regime_snapshots(instrument, captured_at DESC);
                -- T-2144: the NIFTY market context, one row per refresh (ideas/nifty_context_source.py)
                CREATE TABLE IF NOT EXISTS nifty_contexts (
                    as_of TEXT PRIMARY KEY,
                    session TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_nifty_contexts_session
                    ON nifty_contexts(session, as_of);
                """
            )
            self._adopt_recorded_contexts(connection)
            # T-2438 (owner 30 Oct: "drop them"): the retired NIFTY engine's own tables (T-2144) are no longer written
            # or read; dropped once (their indexes go with them). The decisions table stays: recorded history.
            for table in RETIRED_ENGINE_TABLES:
                connection.execute(f"DROP TABLE IF EXISTS {table}")

    def decision_evidence(self, decision_id: str) -> dict[str, Any] | None:
        with self.evidence.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM decision_evidence WHERE decision_id = ?", (decision_id,)
            ).fetchone()
        if row is None:
            # T-567: until the one-time migration has moved it, older evidence may still be in the trading database.
            with self.connect() as connection:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_evidence'").fetchone():
                    row = connection.execute(
                        "SELECT payload_json FROM decision_evidence WHERE decision_id = ?", (decision_id,)
                    ).fetchone()
        return json.loads(decode_evidence(row["payload_json"])) if row else None

    def decision(self, decision_id: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM decisions WHERE id = ?",
                (decision_id,),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def decision_history(self, limit: int, offset: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT payload_json FROM decisions
                ORDER BY created_at DESC LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def decisions_after(self, after_id: str | None, limit: int) -> tuple[str | None, list[dict[str, Any]]]:
        """T-250 V1: (latest decision id, decisions strictly newer than `after_id`, newest first). Only entry-alert
        decisions are decoded (the alarm ignores NO_TRADE rows). Unknown `after_id` behaves like None (last `limit`)."""
        with self.connect() as connection:
            latest = connection.execute("SELECT id FROM decisions ORDER BY created_at DESC LIMIT 1").fetchone()
            since = None
            if after_id:
                row = connection.execute("SELECT created_at FROM decisions WHERE id = ?", (after_id,)).fetchone()
                since = row["created_at"] if row else None
            query = "SELECT payload_json FROM decisions WHERE decision IN ('ALERT_CE','ALERT_PE')"
            args: list[Any] = []
            if since:
                query += " AND created_at > ?"
                args.append(since)
            rows = connection.execute(query + " ORDER BY created_at DESC LIMIT ?", (*args, limit)).fetchall()
        return (latest["id"] if latest else None), [json.loads(row["payload_json"]) for row in rows]

    def readable(self, timeout: float = 0.5) -> tuple[bool, str | None]:
        """T-374 (M-008): the liveness probe reads one row; it never takes the write lock, so a long writer cannot make
        the service look dead (and the watchdog never contends with the writers)."""
        try:
            connection = sqlite3.connect(self.database_path, timeout=timeout)
            try:
                connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
                connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            finally:
                connection.close()
            return True, None
        except (sqlite3.Error, OSError) as exc:
            return False, f"{type(exc).__name__}: {exc}"[:200]

    def writable(self, timeout: float = 1.0) -> tuple[bool, str | None]:
        """Cheap write-lock probe for /health: BEGIN IMMEDIATE then ROLLBACK, short timeout, no data written."""
        try:
            connection = sqlite3.connect(self.database_path, timeout=timeout)
            try:
                connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("ROLLBACK")
            finally:
                connection.close()
            return True, None
        except (sqlite3.Error, OSError) as exc:
            return False, f"{type(exc).__name__}: {exc}"[:200]

    def paper_trades(self, limit: int, offset: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM paper_trades ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    @staticmethod
    def _adopt_recorded_contexts(connection: sqlite3.Connection) -> None:
        """T-2144, once (only while nifty_contexts is empty): the NIFTY contexts the retired decision engine recorded
        inside its decisions are copied to nifty_contexts as recorded, so the desk watch bias and the paper replay
        labels keep their history (their stored as_of is UTC; the session is its IST date)."""
        if connection.execute("SELECT 1 FROM nifty_contexts LIMIT 1").fetchone() is not None:
            return
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'decisions'").fetchone() is None:
            return
        rows = connection.execute(
            "SELECT json_extract(payload_json, '$.nifty_context') AS ctx FROM decisions "
            "WHERE json_extract(payload_json, '$.nifty_context.as_of') IS NOT NULL").fetchall()
        for row in rows:
            ctx = json.loads(row["ctx"])
            try:
                at = datetime.fromisoformat(str(ctx["as_of"]))
            except (TypeError, ValueError):
                continue
            session = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(clk.IST).date().isoformat()
            connection.execute("INSERT OR IGNORE INTO nifty_contexts (as_of, session, payload_json) VALUES (?, ?, ?)",
                               (ctx["as_of"], session, _json(ctx)))

    def save_nifty_context(self, context: dict[str, Any]) -> None:
        """T-2144: one recorded NIFTY context (nifty_context.build_payload); its session is the IST date of as_of."""
        at = datetime.fromisoformat(str(context["as_of"]))
        session = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(clk.IST).date().isoformat()
        with self.connect() as connection:
            connection.execute("INSERT OR REPLACE INTO nifty_contexts (as_of, session, payload_json) VALUES (?, ?, ?)",
                               (context["as_of"], session, _json(context)))

    def latest_nifty_context(self) -> dict[str, Any] | None:
        return next(iter(self.recent_nifty_contexts(1)), None)

    def nifty_contexts_for_date(self, iso_date: str) -> list[dict[str, Any]]:
        """The recorded NIFTY contexts of one IST session, oldest first."""
        # T-2672 / T-2654 (watch / nifty-context: a day's ~735 contexts 11 ms alone -> 1.4 s beside one busy thread on
        # the 4 Nov copy, one GIL hand-off per row): one sqlite3 step for all of them (ideas.sqlite_rows)
        with self.connect() as connection:
            rows = rows_at_once(connection, "nifty_contexts", ["payload_json"], where="session = ?", params=(iso_date,),
                                order="as_of")
        return [json.loads(r["payload_json"]) for r in rows]

    def recent_nifty_contexts(self, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` recorded NIFTY contexts, newest first."""
        with self.connect() as connection:
            rows = rows_at_once(connection, "nifty_contexts", ["payload_json"], order="as_of DESC", tail="LIMIT ?",
                                tail_params=(limit,))
        return [json.loads(r["payload_json"]) for r in rows]

    def save_regime_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO regime_snapshots (
                    instrument, captured_at, regime, confidence,
                    trend_score, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.get("instrument", "NIFTY"),
                    utc_iso(),
                    snapshot.get("regime", "UNCERTAIN"),
                    snapshot.get("confidence", "WEAK"),
                    snapshot.get("trend_score", 0),
                    _json(snapshot),
                ),
            )
            connection.execute(
                "DELETE FROM regime_snapshots WHERE id NOT IN "
                "(SELECT id FROM regime_snapshots ORDER BY captured_at DESC LIMIT 200)"
            )

    def latest_regime_snapshot(self, instrument: str = "NIFTY") -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM regime_snapshots
                WHERE instrument = ?
                ORDER BY captured_at DESC LIMIT 1
                """,
                (instrument,),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def decisions_for_date(self, iso_date: str) -> list[dict[str, Any]]:
        """Return decisions in the India exchange date, with UTC storage boundaries."""
        from datetime import timedelta
        start = datetime.fromisoformat(iso_date).replace(tzinfo=clk.IST)
        end = start + timedelta(days=1)
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM decisions "
                "WHERE created_at >= ? AND created_at < ? ORDER BY created_at",
                (utc_iso(start), utc_iso(end)),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def save_daily_summary(self, summary: dict[str, Any]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_summaries (
                    trade_date TEXT PRIMARY KEY,
                    instrument TEXT NOT NULL,
                    total_decisions INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO daily_summaries (trade_date, instrument, total_decisions, payload_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(trade_date) DO UPDATE SET
                    total_decisions=excluded.total_decisions,
                    payload_json=excluded.payload_json
                """,
                (
                    summary["date"],
                    summary.get("instrument", "NIFTY"),
                    summary.get("total_decisions", 0),
                    _json(summary),
                ),
            )

    def list_daily_summaries(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT payload_json FROM daily_summaries ORDER BY trade_date DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [json.loads(r["payload_json"]) for r in rows]
