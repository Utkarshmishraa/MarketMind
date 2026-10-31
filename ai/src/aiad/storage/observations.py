"""Append-only capability observations (AI-017 seed). Only real runs are recorded; unknown is NULL.

Quality outcomes (pass/fail) are kept apart from infrastructure errors (outcome='error' with a
failure_type), so slow hardware or OOM never reads as reasoning failure.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from pydantic import BaseModel


class Observation(BaseModel):
    model_id: str
    task_category: str
    outcome: str
    model_digest: str | None = None
    runtime_version: str | None = None
    hardware_profile: str | None = None
    num_ctx: int | None = None
    strategy: str | None = None
    validator: str | None = None
    failure_type: str | None = None
    latency_seconds: float | None = None
    tokens_per_second: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    observed_vram_fraction: float | None = None
    peak_vram_bytes: int | None = None
    peak_gpu_util_percent: float | None = None
    mode: str | None = None


def record(conn: sqlite3.Connection, obs: Observation) -> int:
    data = obs.model_dump()
    data["observed_at"] = datetime.now(UTC).isoformat()
    cols = ", ".join(data)
    marks = ", ".join(f":{k}" for k in data)
    with conn:
        cur = conn.execute(f"INSERT INTO capability_observations ({cols}) VALUES ({marks})", data)
    return int(cur.lastrowid or 0)


def summary(conn: sqlite3.Connection) -> list[dict]:
    """Per model/category counts. Reports sample size; makes no trust claim."""
    rows = conn.execute(
        """SELECT model_id, task_category,
                  COUNT(*) AS runs,
                  SUM(outcome='pass') AS passed,
                  SUM(outcome='fail') AS failed,
                  SUM(outcome='error') AS infra_errors,
                  SUM(validator IS NULL AND outcome='completed') AS unvalidated,
                  AVG(tokens_per_second) AS avg_tps
           FROM capability_observations GROUP BY model_id, task_category
           ORDER BY model_id, task_category"""
    )
    keys = ["model_id", "task_category", "runs", "passed", "failed", "infra_errors",
            "unvalidated", "avg_tokens_per_second"]
    return [dict(zip(keys, r, strict=True)) for r in rows]


RUN_COLUMNS = (
    "id", "observed_at", "model_id", "task_category", "outcome", "validator", "failure_type",
    "strategy", "num_ctx", "latency_seconds", "tokens_per_second", "prompt_tokens",
    "completion_tokens", "peak_vram_bytes", "observed_vram_fraction", "hardware_profile", "mode",
)


def recent(
    conn: sqlite3.Connection,
    limit: int = 50,
    category: str | None = None,
    outcome: str | None = None,
) -> list[dict]:
    """Newest-first run records for display. Never includes prompts, replies or file content."""
    where, params = [], []
    if category:
        where.append("o.task_category = ?")
        params.append(category)
    if outcome:
        where.append("o.outcome = ?")
        params.append(outcome)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    cols = ", ".join(f"o.{c}" for c in RUN_COLUMNS)
    rows = conn.execute(
        f"SELECT {cols}, (SELECT COUNT(*) FROM observation_reviews r WHERE r.observation_id = o.id) "
        f"FROM capability_observations o {clause} ORDER BY o.id DESC LIMIT ?",
        [*params, max(1, min(limit, 200))],
    ).fetchall()
    return [dict(zip((*RUN_COLUMNS, "reviews"), r, strict=True)) for r in rows]


def categories(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT task_category FROM capability_observations ORDER BY 1")]
