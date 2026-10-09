"""Evidence intake from MIA's Orchestrator into the knowledge store (moved from MIA's knowledge_bridge, T-104).

AIAD pulls MIA's public, read-only Orchestrator endpoints (recent decisions, daily reports, reviews of
closed live ideas), keeps an explicit field projection (credentials and account bodies never enter the
store), skips SIMULATED/DEMO/MOCK/REPLAY/TEST records, and indexes each record once under an immutable identity.
Run by the `aiad-knowledge-intake` timer (`ai-router knowledge intake`).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector
from aiad.knowledge import store

DECISION_FIELDS = ("decision_id", "created_at", "instrument", "decision", "mode", "reasons", "risk", "regime",
                   "direction", "configuration_version")
REPORT_FIELDS = ("date", "created_at", "generated_at", "as_of", "instrument", "mode", "total_decisions",
                 "actionable_decisions", "decision_counts", "data_quality", "notes")
REVIEW_FIELDS = ("idea_id", "instrument", "outcome", "result_pct", "entry", "initial_stop", "targets",
                 "initial_risk_pct", "max_favourable_excursion_pct", "max_adverse_excursion_pct", "minutes_in_trade",
                 "converted", "realised_legs", "bars_examined", "flags", "method", "mode")
CLOSING = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}
NOT_LIVE = {"SIMULATED", "DEMO", "MOCK", "REPLAY", "TEST"}   # T-473 (review S9f): replay and test rows are not live
MAX_REVIEWS_PER_RUN = 5


def _schema() -> None:
    store.ensure_rag_schema()
    with store._connect_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS intake_runs (created_at TEXT PRIMARY KEY, result_json TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS intake_review_checkpoints (external_id TEXT PRIMARY KEY, event_hash TEXT NOT NULL)")
        conn.commit()


def _index(kind: str, key: str, evidence: dict[str, Any], received: str) -> bool:
    raw = json.dumps(evidence, sort_keys=True, ensure_ascii=True, default=str)
    identity = sha256((kind + key + raw).encode()).hexdigest()  # a changed record is a new version, never an overwrite
    with store._connect_db() as conn:
        if conn.execute("SELECT 1 FROM rag_documents WHERE source_key=?", (identity,)).fetchone():
            return False  # already indexed
    result = store.ingest_document(
        source_type=kind, source_key=identity, title=f'{kind.replace("_", " ")} · {key}', body=raw,
        symbol=str(evidence.get("instrument") or evidence.get("symbol") or ""),
        published_at=str(evidence.get("created_at") or evidence.get("generated_at") or evidence.get("as_of") or received),
        source_name="MIA Orchestrator HTTP evidence",
        metadata={"external_id": key, "payload_sha256": sha256(raw.encode()).hexdigest(), "received_at": received,
                  "mode": evidence.get("mode", "UNKNOWN")})
    return bool(result.get("updated")) and not result.get("locked")


def run_once(connector: MiaConnector) -> dict[str, Any]:
    _schema()
    received = datetime.now(UTC).isoformat()
    observed = indexed = 0
    failures: list[dict[str, str]] = []
    for path, kind, fields, params in (
        ("/api/orchestrator/history", "orchestrator_decision", DECISION_FIELDS, {"limit": 200}),
        ("/api/orchestrator/batch/daily", "orchestrator_daily_report", REPORT_FIELDS, {"limit": 30}),
    ):
        try:
            for item in connector.raw_items(path, params):
                if str(item.get("mode", "")).upper() in NOT_LIVE:
                    continue
                key = str(item.get("decision_id") or item.get("date") or "")
                if not key:
                    continue
                observed += 1
                indexed += _index(kind, key, {f: item[f] for f in fields if f in item}, received)
        except ConnectorError as exc:
            failures.append({"source": kind, "error": str(exc)})
    try:
        reviewed = 0
        for idea in connector.ideas("live", 100):
            events = idea.get("events") or []
            closings = [e for e in events if e.get("type") in CLOSING
                        or (str(e.get("type", "")).startswith("TARGET_") and (e.get("detail") or {}).get("final"))]
            if not closings or reviewed >= MAX_REVIEWS_PER_RUN:
                continue
            key = str(idea.get("idea_id") or "")
            digest = sha256(json.dumps(events, sort_keys=True, default=str).encode()).hexdigest()
            with store._connect_db() as conn:
                known = conn.execute("SELECT event_hash FROM intake_review_checkpoints WHERE external_id=?", (key,)).fetchone()
            if not key or (known and known[0] == digest):
                continue
            body = connector.idea_review(key)
            evidence = {f: body[f] for f in REVIEW_FIELDS if f in body}
            evidence.update(created_at=closings[-1].get("at"), costs_verified=False,
                            result_kind="STRATEGY_IDEA_REVIEW_NOT_BROKER_EXECUTION")
            observed += 1
            indexed += _index("orchestrator_review", key, evidence, received)
            with store._connect_db() as conn:
                conn.execute("INSERT INTO intake_review_checkpoints VALUES(?,?) ON CONFLICT(external_id) "
                             "DO UPDATE SET event_hash=excluded.event_hash", (key, digest))
                conn.commit()
            reviewed += 1
    except ConnectorError as exc:
        failures.append({"source": "reviews", "error": str(exc)})
    result = {"status": "DEGRADED" if failures else "OK", "observed": observed, "indexed": indexed, "errors": failures,
              "coverage": "Latest 200 decisions / 30 reports / 5 new reviews per run; older backfill is not claimed."}
    with store._connect_db() as conn:
        conn.execute("INSERT OR REPLACE INTO intake_runs VALUES(?,?)", (received, json.dumps(result)))
        conn.execute("DELETE FROM intake_runs WHERE created_at NOT IN "
                     "(SELECT created_at FROM intake_runs ORDER BY created_at DESC LIMIT 100)")
        conn.commit()
    return result


def recent_runs(limit: int = 20) -> list[dict[str, Any]]:
    _schema()
    with store._connect_db() as conn:
        rows = conn.execute("SELECT created_at, result_json FROM intake_runs ORDER BY created_at DESC LIMIT ?",
                            (limit,)).fetchall()
    return [{"at": at, **json.loads(raw)} for at, raw in rows]
