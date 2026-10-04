"""Cloud vs local answers to the same request, for deciding when local Qwen can replace Claude/Codex.

Each row keeps both structured answers and simple, explainable agreement measures. They describe
agreement between two advisory explanations; they are not a measure of trading accuracy.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

_SCHEMA = """CREATE TABLE IF NOT EXISTS provider_comparisons (
    request_id TEXT NOT NULL, created_at TEXT NOT NULL, domain TEXT NOT NULL, task TEXT NOT NULL,
    cloud_provider TEXT NOT NULL, local_model TEXT, local_status TEXT NOT NULL,
    cloud_json TEXT NOT NULL, local_json TEXT NOT NULL, agreement_json TEXT NOT NULL,
    PRIMARY KEY (request_id, created_at))"""


def _winner(result: dict[str, Any]) -> str | None:
    passed = [p.get("model_id") for p in result.get("model_path") or [] if p.get("outcome") == "pass"]
    return passed[-1] if passed else None


def _words(items: list[Any] | None) -> set[str]:
    return {w for item in items or [] for w in str(item).lower().split() if len(w) > 3}


def agreement(cloud: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    c, l = cloud.get("result") or {}, local.get("result") or {}
    if local.get("status") != "ok":
        return {"local_answered": False}
    out: dict[str, Any] = {"local_answered": True}
    for key in ("contradictions", "missing_information", "risk_flags"):
        a, b = bool(c.get(key)), bool(l.get(key))
        out[f"{key}_presence_agrees"] = a == b
        wa, wb = _words(c.get(key)), _words(l.get(key))
        out[f"{key}_word_overlap"] = round(len(wa & wb) / len(wa | wb), 2) if (wa or wb) else 1.0
    return out


def record(conn: sqlite3.Connection, cloud: dict[str, Any], local: dict[str, Any]) -> None:
    conn.execute(_SCHEMA)
    conn.execute(
        "INSERT OR REPLACE INTO provider_comparisons VALUES (?,?,?,?,?,?,?,?,?,?)",
        (cloud.get("request_id"), datetime.now(UTC).isoformat(), cloud.get("domain"), cloud.get("task"),
         _winner(cloud) or "unknown", _winner(local), local.get("status", "unknown"),
         json.dumps(cloud.get("result")), json.dumps(local.get("result")), json.dumps(agreement(cloud, local))))
    conn.commit()


def summary(conn: sqlite3.Connection, limit: int = 500) -> dict[str, Any]:
    conn.execute(_SCHEMA)
    rows = conn.execute("SELECT cloud_provider, local_model, local_status, agreement_json FROM provider_comparisons "
                        "ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    if not rows:
        return {"comparisons": 0, "note": "No cloud answers have been shadowed by local yet (AIAD_LOCAL_SHADOW=1)."}
    answered = [json.loads(r[3]) for r in rows if r[2] == "ok"]
    def rate(key: str) -> float | None:
        vals = [a.get(key) for a in answered if key in a]
        return round(sum(1 for v in vals if v) / len(vals), 2) if vals else None
    return {
        "comparisons": len(rows),
        "local_answer_rate": round(len(answered) / len(rows), 2),
        "contradictions_presence_agreement": rate("contradictions_presence_agrees"),
        "missing_information_presence_agreement": rate("missing_information_presence_agrees"),
        "risk_flags_presence_agreement": rate("risk_flags_presence_agrees"),
        "by_cloud_provider": {p: sum(1 for r in rows if r[0] == p) for p in {r[0] for r in rows}},
        "local_models": sorted({r[1] for r in rows if r[1]}),
        "note": "Agreement between two advisory explanations, not trading accuracy. Review samples before cutting cloud.",
    }
