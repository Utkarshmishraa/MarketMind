from __future__ import annotations

import sqlite3

from src.services.wealth_db import connect_db, db_path


def get_liveness_status() -> dict:
    return {"status": "ok", "service": "athena-ai"}


def get_readiness_status() -> dict:
    try:
        with connect_db() as conn:
            conn.execute("SELECT 1")
        return {
            "status": "ready",
            "service": "athena-ai",
            "database": {"status": "ok", "path": db_path()},
        }
    except sqlite3.Error as exc:
        return {
            "status": "degraded",
            "service": "athena-ai",
            "database": {"status": "error", "path": db_path(), "error": str(exc)},
        }
