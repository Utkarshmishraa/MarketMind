"""Record reference alerts durably, once each, with strict validation. Never raises on bad input
files: unreadable records are counted and reported."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from aiad.intelligence.safety import ContextRejected, check_context

SYMBOL_RE = re.compile(r"^[A-Z0-9&\-]{1,20}$")
MAX_FILE_BYTES = 5_000_000
SOURCES = {"liquide"}


class ReferenceAlert(BaseModel):
    """One alert published by the external service, transcribed by a person or tool."""
    model_config = ConfigDict(extra="ignore")
    source: str = "liquide"
    external_id: str | None = Field(default=None, max_length=80)
    symbol: str
    kind: str | None = Field(default=None, max_length=20)
    horizon: str | None = Field(default=None, max_length=20)
    session: date
    event: str = Field(max_length=40)
    alert_at: datetime | None = None
    published: dict[str, Any] = Field(default_factory=dict)
    provenance: str = "USER_SUPPLIED_EXTERNAL_REFERENCE"

    @field_validator("source")
    @classmethod
    def _source(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in SOURCES:
            raise ValueError(f"unknown source {v!r}")
        return v

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, v: str) -> str:
        v = v.strip().upper()
        if not SYMBOL_RE.match(v):
            raise ValueError("symbol must be 1-20 letters, digits, & or -")
        return v

    @field_validator("event")
    @classmethod
    def _event(cls, v: str) -> str:
        v = re.sub(r"[\s\-]+", "_", v.strip().upper())
        if not re.fullmatch(r"[A-Z_]{2,40}", v):
            raise ValueError("event must be letters and underscores")
        return v

    @field_validator("alert_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        # A naive time is ambiguous (IST or UTC?) and is not used for lead/lag, so it is dropped.
        return v if v is not None and v.tzinfo is not None else None


def uid_for(alert: ReferenceAlert) -> str:
    key = json.dumps(
        [alert.source, alert.external_id, alert.symbol, alert.session.isoformat(), alert.event,
         sorted(alert.published.items(), key=lambda kv: kv[0])],
        default=str, sort_keys=True,
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def add_alert(conn: sqlite3.Connection, alert: ReferenceAlert) -> bool:
    """Store one alert. Returns False when the same alert was already recorded."""
    try:
        check_context(alert.published)
    except ContextRejected as exc:
        raise ValueError(f"alert refused: {exc}") from exc
    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO reference_alerts
               (alert_uid, source, external_id, symbol, kind, horizon, session, event, alert_at,
                published_json, provenance, status, received_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,'TRANSCRIBED',?)""",
            (uid_for(alert), alert.source, alert.external_id, alert.symbol, alert.kind, alert.horizon,
             alert.session.isoformat(), alert.event,
             alert.alert_at.isoformat() if alert.alert_at else None,
             json.dumps(alert.published, default=str, sort_keys=True), alert.provenance,
             datetime.now(UTC).isoformat()),
        )
    return cur.rowcount == 1


def add_pending_image(conn: sqlite3.Connection, sha256: str, archived_path: str | None,
                      session: date | None = None) -> bool:
    """A screenshot that still has to be transcribed. Counted, kept, never guessed at."""
    uid = hashlib.sha256(("image:" + sha256).encode()).hexdigest()
    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO reference_alerts
               (alert_uid, source, session, provenance, status, image_sha256, image_path, received_at)
               VALUES (?,?,?,?,'PENDING_TRANSCRIPTION',?,?,?)""",
            (uid, "liquide", session.isoformat() if session else None, "USER_SUPPLIED_SCREENSHOT",
             sha256, archived_path, datetime.now(UTC).isoformat()),
        )
    return cur.rowcount == 1


def import_file(conn: sqlite3.Connection, path: Path) -> dict[str, int]:
    """Import a JSON file in MIA's reference_alerts.json shape ({"alerts": [...]}) or a plain list.

    Returns counts; a bad file or bad record is counted, not fatal.
    """
    counts = {"added": 0, "duplicate": 0, "unreadable": 0}
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("file too large")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        counts["unreadable"] += 1
        return counts
    items = data.get("alerts") if isinstance(data, dict) else data
    if not isinstance(items, list):
        counts["unreadable"] += 1
        return counts
    for raw in items:
        try:
            alert = ReferenceAlert.model_validate(raw)
            counts["added" if add_alert(conn, alert) else "duplicate"] += 1
        except (ValidationError, ValueError, TypeError):
            counts["unreadable"] += 1
    return counts


def alerts_for(conn: sqlite3.Connection, session: date) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM reference_alerts WHERE session=? AND status='TRANSCRIBED' ORDER BY id",
            (session.isoformat(),),
        ).fetchall()
    finally:
        conn.row_factory = None
    out = []
    for r in rows:
        d = dict(r)
        d["published"] = json.loads(d.pop("published_json") or "{}")
        out.append(d)
    return out


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT status, COUNT(*) FROM reference_alerts GROUP BY status").fetchall()
    return {status: n for status, n in rows}
