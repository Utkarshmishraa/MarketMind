from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from market_observability.sqlite_pool import pooled_connection
from orchestrator.side_stores import decode_evidence, encode_evidence, evidence_store
from orchestrator.contracts import CanonicalMarketSnapshot, DataStatus, Source
from orchestrator import clock as clk


def utc_iso(value: datetime | None = None) -> str:
    current = value or clk.now()
    return current.astimezone(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


READ_BUSY_MS = 500   # T-374: short busy_timeout for read paths (the 30 s default stays for writers)


class Repository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        # T-567: append-only decision evidence (~80 MB/day) is kept out of the trading database's write lock.
        self.evidence = evidence_store(database_path)

    @contextmanager
    def connect(self, busy_ms: int = 30000) -> Iterator[sqlite3.Connection]:
        # T-374 (M-003): read paths on a request/loop thread pass a short busy_ms (BUSY = retry on the next tick).
        # T-565: one long-lived connection per database per thread (WAL kept alive, synchronous=NORMAL); commit on
        # success, rollback on error, exactly as before. See market_observability/sqlite_pool.py.
        with pooled_connection(self.database_path, busy_ms=busy_ms, foreign_keys=True) as connection:
            yield connection

    def initialize(self) -> None:
        self.evidence.initialize()
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS provider_health (
                    source TEXT PRIMARY KEY,
                    configured INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    last_attempt_at TEXT,
                    last_success_at TEXT,
                    latency_ms REAL,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    upstream_source TEXT
                );
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    event_key TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    upstream_source TEXT,
                    provider_instrument TEXT,
                    payload_json TEXT NOT NULL,
                    UNIQUE(source, event_key)
                );
                CREATE INDEX IF NOT EXISTS idx_observations_instrument_time
                    ON observations(instrument, observed_at DESC);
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
                -- T-567: decision_evidence lives in <stem>-evidence.sqlite3 (orchestrator/side_stores.py).
                CREATE TABLE IF NOT EXISTS paper_trades (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS technical_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    candle_count INTEGER NOT NULL,
                    sufficient_data INTEGER NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_technical_snapshots_time
                    ON technical_snapshots(instrument, captured_at DESC);
                CREATE TABLE IF NOT EXISTS breadth_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    captured_at TEXT NOT NULL,
                    total_constituents INTEGER NOT NULL,
                    advancers INTEGER NOT NULL,
                    decliners INTEGER NOT NULL,
                    breadth_signal TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_breadth_snapshots_time
                    ON breadth_snapshots(captured_at DESC);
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
                CREATE TABLE IF NOT EXISTS forecasts (
                    forecast_id TEXT PRIMARY KEY,
                    instrument TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    direction_candidate TEXT NOT NULL,
                    trade_quality TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_forecasts_time
                    ON forecasts(instrument, updated_at DESC);
                -- T-2144: the NIFTY market context, one row per refresh (orchestrator/nifty_context_source.py)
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
            observation_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(observations)")
            }
            if "provider_instrument" not in observation_columns:
                connection.execute(
                    "ALTER TABLE observations ADD COLUMN provider_instrument TEXT"
                )
            # T-1165: the Kite-built Insight data service was stored as source 'FYERS' (the retired remote server's
            # name). One-time, idempotent rename of its health row; observations stay as recorded (evidence).
            connection.execute("UPDATE OR IGNORE provider_health SET source = 'INSIGHT' WHERE source = 'FYERS'")
            connection.execute("DELETE FROM provider_health WHERE source = 'FYERS'")

    def set_provider_health(
        self,
        source: Source,
        *,
        configured: bool,
        status: DataStatus,
        attempted_at: datetime | None = None,
        succeeded_at: datetime | None = None,
        latency_ms: float | None = None,
        error_count: int = 0,
        last_error: str | None = None,
        upstream_source: str | None = None,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO provider_health (
                    source, configured, status, last_attempt_at, last_success_at,
                    latency_ms, error_count, last_error, upstream_source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    configured=excluded.configured,
                    status=excluded.status,
                    last_attempt_at=excluded.last_attempt_at,
                    last_success_at=COALESCE(excluded.last_success_at, provider_health.last_success_at),
                    latency_ms=excluded.latency_ms,
                    error_count=provider_health.error_count + excluded.error_count,
                    last_error=excluded.last_error,
                    upstream_source=COALESCE(excluded.upstream_source, provider_health.upstream_source)
                """,
                (
                    source.value,
                    int(configured),
                    status.value,
                    utc_iso(attempted_at) if attempted_at else None,
                    utc_iso(succeeded_at) if succeeded_at else None,
                    latency_ms,
                    error_count,
                    last_error,
                    upstream_source,
                ),
            )

    def initialize_provider_health(
        self,
        source: Source,
        *,
        configured: bool,
        status: DataStatus,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO provider_health (
                    source, configured, status, error_count
                ) VALUES (?, ?, ?, 0)
                ON CONFLICT(source) DO UPDATE SET
                    configured = excluded.configured,
                    status = CASE
                        WHEN excluded.configured = 0 THEN excluded.status
                        WHEN provider_health.status = 'UNCONFIGURED'
                            THEN excluded.status
                        ELSE provider_health.status
                    END,
                    last_error = CASE
                        WHEN excluded.configured = 1
                            AND provider_health.status = 'UNCONFIGURED'
                            THEN NULL
                        ELSE provider_health.last_error
                    END
                """,
                (source.value, int(configured), status.value),
            )

    def provider_health(self) -> list[dict[str, Any]]:
        with self.connect(busy_ms=READ_BUSY_MS) as connection:
            rows = connection.execute(
                "SELECT * FROM provider_health ORDER BY source"
            ).fetchall()
        return [dict(row) for row in rows]

    def record_observation(self, snapshot: CanonicalMarketSnapshot) -> None:
        meta = snapshot.metadata
        key = meta.event_id or "|".join(
            (
                meta.instrument,
                meta.observed_at.astimezone(timezone.utc).isoformat(),
                format(snapshot.price, ".12g"),
            )
        )
        payload = {
            "price": snapshot.price,
            "bid": snapshot.bid,
            "ask": snapshot.ask,
            "open": snapshot.open,
            "high": snapshot.high,
            "low": snapshot.low,
            "previous_close": snapshot.previous_close,
            "volume": snapshot.volume,
        }
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO observations (
                    source, event_key, instrument, observed_at, received_at,
                    status, mode, upstream_source, provider_instrument, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, event_key) DO NOTHING
                """,
                (
                    meta.source.value,
                    key,
                    meta.instrument,
                    utc_iso(meta.observed_at),
                    utc_iso(meta.received_at),
                    meta.status.value,
                    meta.mode.value,
                    meta.upstream_source,
                    meta.provider_instrument,
                    _json(payload),
                ),
            )

    def save_decision(self, decision: dict[str, Any], evidence: dict[str, Any] | None = None) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO decisions (
                    id, created_at, instrument, decision, conflict,
                    data_confidence, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision["decision_id"],
                    decision["created_at"],
                    decision["instrument"],
                    decision["decision"],
                    int(decision["data_conflict"]),
                    decision["data_confidence"],
                    _json(decision),
                ),
            )
            # Decisions are research records. Paginate reads; evidence is never deleted silently: retention archives
            # it (verified, compressed) before pruning (T-567, Operations.prune). T-567: the evidence goes to its own
            # file. It is written LAST, inside the open trading transaction: if it fails, the decision rolls back
            # too; only a failed final trading commit can leave
            # an orphan evidence row, which harms nothing.
            # T-489: the payload is stored zlib-compressed (side_stores.encode_evidence; readers use decode_evidence).
            if evidence is not None:
                with self.evidence.connect() as ev:
                    ev.execute(
                        "INSERT INTO decision_evidence (decision_id, created_at, payload_json) VALUES (?, ?, ?)",
                        (decision["decision_id"], decision["created_at"], encode_evidence(_json(evidence))),
                    )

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

    def latest_decision(self) -> dict[str, Any] | None:
        with self.connect(busy_ms=READ_BUSY_MS) as connection:
            row = connection.execute(
                "SELECT payload_json FROM decisions ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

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

    def latest_snapshot(self, instrument: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT source, observed_at, received_at, status, mode,
                       upstream_source, provider_instrument, payload_json
                FROM observations
                WHERE instrument = ?
                ORDER BY observed_at DESC LIMIT 20
                """,
                (instrument,),
            ).fetchall()
        if not rows:
            return None
        return {
            "instrument": instrument,
            "observations": [
                {
                    "source": row["source"],
                    "observed_at": row["observed_at"],
                    "received_at": row["received_at"],
                    "status": row["status"],
                    "mode": row["mode"],
                    "upstream_source": row["upstream_source"],
                    "provider_instrument": row["provider_instrument"],
                    **json.loads(row["payload_json"]),
                }
                for row in rows
            ],
        }

    def paper_trades(self, limit: int, offset: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM paper_trades ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def save_technical_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO technical_snapshots (
                    instrument, interval, captured_at, candle_count,
                    sufficient_data, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot["instrument"],
                    snapshot["interval"],
                    snapshot.get("timestamp", utc_iso()),
                    snapshot.get("candle_count", 0),
                    int(snapshot.get("sufficient_data", False)),
                    _json(snapshot),
                ),
            )
            connection.execute(
                "DELETE FROM technical_snapshots WHERE id NOT IN "
                "(SELECT id FROM technical_snapshots ORDER BY captured_at DESC LIMIT 200)"
            )

    def latest_technical_snapshot(self, instrument: str, interval: str = "5m") -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM technical_snapshots
                WHERE instrument = ? AND interval = ?
                ORDER BY captured_at DESC LIMIT 1
                """,
                (instrument, interval),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def save_breadth_snapshot(self, snapshot: dict[str, Any]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO breadth_snapshots (
                    captured_at, total_constituents, advancers, decliners,
                    breadth_signal, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_iso(),
                    snapshot.get("total_constituents", 0),
                    snapshot.get("advancers", 0),
                    snapshot.get("decliners", 0),
                    snapshot.get("breadth_signal", "INSUFFICIENT"),
                    _json(snapshot),
                ),
            )
            connection.execute(
                "DELETE FROM breadth_snapshots WHERE id NOT IN "
                "(SELECT id FROM breadth_snapshots ORDER BY captured_at DESC LIMIT 200)"
            )

    def latest_breadth_snapshot(self) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM breadth_snapshots ORDER BY captured_at DESC LIMIT 1"
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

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
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM nifty_contexts ORDER BY as_of DESC LIMIT 1").fetchone()
        return json.loads(row["payload_json"]) if row else None

    def nifty_contexts_for_date(self, iso_date: str) -> list[dict[str, Any]]:
        """The recorded NIFTY contexts of one IST session, oldest first."""
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM nifty_contexts WHERE session = ? ORDER BY as_of", (iso_date,)).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def recent_nifty_contexts(self, limit: int) -> list[dict[str, Any]]:
        """The newest ``limit`` recorded NIFTY contexts, newest first."""
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM nifty_contexts ORDER BY as_of DESC LIMIT ?", (limit,)).fetchall()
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

    def save_forecast(self, forecast: dict[str, Any]) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO forecasts (
                    forecast_id, instrument, created_at, updated_at,
                    status, direction_candidate, trade_quality, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(forecast_id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    status = excluded.status,
                    direction_candidate = excluded.direction_candidate,
                    trade_quality = excluded.trade_quality,
                    payload_json = excluded.payload_json
                """,
                (
                    forecast["forecast_id"],
                    forecast.get("underlying", "NIFTY"),
                    forecast.get("created_at", utc_iso()),
                    forecast.get("updated_at", utc_iso()),
                    forecast.get("status", "NO_SETUP"),
                    forecast.get("direction_candidate", "NEUTRAL"),
                    forecast.get("trade_quality", "POOR"),
                    _json(forecast),
                ),
            )

    def latest_forecast(self, instrument: str = "NIFTY") -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM forecasts
                WHERE instrument = ?
                ORDER BY updated_at DESC LIMIT 1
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
