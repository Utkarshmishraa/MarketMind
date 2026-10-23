from __future__ import annotations

import sqlite3

from src.services.wealth_db import connect_db, db_path


def get_liveness_status() -> dict:
    return {"status": "ok", "service": "server"}


def _kite_reads() -> dict:
    """T-1520: the server's Kite REST read counters (upstream calls per endpoint class, merged in-flight reads)."""
    from src.services import broker_positions
    return broker_positions.read_stats()


def get_readiness_status() -> dict:
    try:
        with connect_db() as conn:
            conn.execute("SELECT 1")
        return {
            "status": "ready",
            "service": "server",
            "database": {"status": "ok", "path": db_path()},
            "kite_reads": _kite_reads(),
        }
    except sqlite3.Error as exc:
        return {
            "status": "degraded",
            "service": "server",
            "database": {"status": "error", "path": db_path(), "error": str(exc)},
            "kite_reads": _kite_reads(),
        }
