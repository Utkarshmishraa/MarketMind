"""T-3611 step 3: event identity, separate from the article (one source's report) and the story (the page's row).

An EVENT is one thing that happened to one subject: a company's board meeting, an RBI policy decision. It is resolved by
fixed rules, never by headline likeness:
  - same subject (a RESOLVED company, aiad.news.entities; or a macro event's region) + same event type + the article's
    time within the type's window (label_rules.json) of the event's first report = the same event;
  - a subject that is not resolved (several companies, an ambiguous or unknown name) opens its own event, joined by none;
  - two official filings are two events (a company files each thing once); a correction or denial links to the event;
  - an official filing that joins a reported event becomes its lead: the event's time and CONFIRMED status come from it.
Evidence rows link the event to article VERSIONS (article id + revision) and are only ever added: a correction or a later
version is a new link, never an overwrite. The event's state (status, confidence, time, lead) is read from the links
made by a moment, so a past read never sees a later correction (aiad.news.history.known_before).

Status: DEVELOPING (reports only), CONFIRMED (an official filing), CORRECTED (a correction linked), CONTRADICTED (a
denial linked). Confidence: HIGH (official, not contradicted), MEDIUM (two or more independent reporting sources),
LOW (one report, unverified reports only, or contradicted).
"""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta

from aiad.news import labels

TABLES = """
    CREATE TABLE IF NOT EXISTS news_events (event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, category TEXT NOT NULL,
        subject_key TEXT, subject_status TEXT NOT NULL, anchor_at TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_news_events_subject ON news_events(subject_key, event_type);
    CREATE TABLE IF NOT EXISTS news_event_evidence (event_id TEXT NOT NULL, article_id TEXT NOT NULL,
        revision INTEGER NOT NULL, role TEXT NOT NULL, credibility TEXT NOT NULL, source_id TEXT NOT NULL,
        occurred_at TEXT NOT NULL, linked_at TEXT NOT NULL, PRIMARY KEY (event_id, article_id, revision));
    CREATE INDEX IF NOT EXISTS idx_news_event_evidence_article ON news_event_evidence(article_id);
"""
ROLES = ("PRIMARY", "REPORT", "CORRECTION", "CONTRADICTION", "REVISION")
NOVELTY_OF_ROLE = {"PRIMARY": "NEW", "REPORT": "REPEAT", "CORRECTION": "CORRECTION", "CONTRADICTION": "CONTRADICTION",
                   "REVISION": "REVISED"}
_GENERAL = {"GENERAL_UPDATE", "PRESS_RELEASE", labels.UNKNOWN}


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLES)


def _when(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def subject_key(entity: dict, labels_row: dict, region: str) -> str | None:
    """A company's symbol; a macro event's region (one RBI decision, one US CPI print); else None (joins nothing)."""
    if entity.get("status") == "RESOLVED" and entity.get("symbol"):
        return f"SYM:{entity['symbol']}"
    if labels_row["scope"] == "MACRO" and region:
        return f"MACRO:{region}"
    return None


def existing(conn: sqlite3.Connection, article_id: str, revision: int) -> tuple[str, str] | None:
    row = conn.execute("SELECT event_id, role FROM news_event_evidence WHERE article_id = ? AND revision = ?",
                       (article_id, revision)).fetchone()
    return (row[0], row[1]) if row else None


def _candidates(conn, key: str, at: str, occurred: datetime) -> list[dict]:
    out = []
    for r in conn.execute("SELECT event_id, event_type, anchor_at FROM news_events WHERE subject_key = ? AND created_at "
                          "<= ? ORDER BY anchor_at DESC, event_id", (key, at)).fetchall():
        window = timedelta(hours=float(labels.event_type_info(r[1]).get("window_hours") or 0))
        if window and abs(occurred - _when(r[2])) <= window:
            official = conn.execute("SELECT COUNT(*) FROM news_event_evidence WHERE event_id = ? AND credibility = "
                                    "'OFFICIAL' AND role IN ('PRIMARY', 'REPORT')", (r[0],)).fetchone()[0]
            out.append({"event_id": r[0], "event_type": r[1], "official": bool(official)})
    return out


def _target(found: list[dict], types: list[str], stance: str, official: bool) -> tuple[dict | None, str]:
    """The event an article joins (None = it opens its own) and its role there."""
    same = [c for c in found if c["event_type"] in types]
    if stance == "DENIAL":   # a denial links to what it denies: same type, or (a general clarification) the latest
        pick = same[0] if same else (found[0] if found and set(types) <= _GENERAL else None)
        return pick, "CONTRADICTION"
    if stance == "CORRECTION":
        return (same[0] if same else None), "CORRECTION"
    for c in same:
        if not (official and c["official"]):   # two filings are two events
            return c, "REPORT"
    return None, "PRIMARY"


def link(conn: sqlite3.Connection, *, article_id: str, revision: int, labels_row: dict, entity: dict, region: str,
         source_id: str, occurred_at: str, at: str) -> tuple[str | None, str | None]:
    """Link one article version to its event (opening one when none matches): (event_id, role), or (None, None) for an
    article with no known event type. Idempotent: a version already linked returns its link."""
    done = existing(conn, article_id, revision)
    if done:
        return done
    official = labels_row["credibility"] == "OFFICIAL"
    earlier = conn.execute("SELECT event_id FROM news_event_evidence WHERE article_id = ? ORDER BY revision LIMIT 1",
                           (article_id,)).fetchone()
    if earlier:   # a later version of a linked article: a new link, never a moved one
        event_id, role = earlier[0], ("CORRECTION" if labels_row["stance"] == "CORRECTION" else "REVISION")
    else:
        types = [t for t in labels_row["event_types"] if t != labels.UNKNOWN]
        if not types:
            return None, None
        key = subject_key(entity, labels_row, region)
        found = _candidates(conn, key, at, _when(occurred_at)) if key else []
        target, role = _target(found, types, labels_row["stance"], official)
        if target is None:
            role = "PRIMARY"   # nothing matched (a correction or denial of nothing known too): its own event
            event_id = "ev_" + hashlib.sha256(f"{key}|{types[0]}|{article_id}".encode()).hexdigest()[:24]
            conn.execute("INSERT OR IGNORE INTO news_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (event_id, types[0], labels.event_type_info(types[0])["category"], key,
                          entity.get("status") or "UNRESOLVED", occurred_at, at))
        else:
            event_id = target["event_id"]
    conn.execute("INSERT INTO news_event_evidence VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (event_id, article_id, revision, role, labels_row["credibility"], source_id, occurred_at, at))
    return event_id, role


def state(conn: sqlite3.Connection, event_id: str, upto: str) -> dict | None:
    """The event as known at `upto` (links made by then only)."""
    head = conn.execute("SELECT event_type, category, subject_key, subject_status, created_at FROM news_events "
                        "WHERE event_id = ? AND created_at <= ?", (event_id, upto)).fetchone()
    if not head:
        return None
    rows = conn.execute("SELECT article_id, revision, role, credibility, source_id, occurred_at, linked_at FROM "
                        "news_event_evidence WHERE event_id = ? AND linked_at <= ? ORDER BY linked_at, article_id, "
                        "revision", (event_id, upto)).fetchall()
    evidence = [dict(zip(("article_id", "revision", "role", "credibility", "source_id", "occurred_at", "linked_at"), r))
                for r in rows]
    reports = [e for e in evidence if e["role"] in ("PRIMARY", "REPORT")]
    official = [e for e in reports if e["credibility"] == "OFFICIAL"]
    roles = {e["role"] for e in evidence}
    status = ("CONTRADICTED" if "CONTRADICTION" in roles else "CORRECTED" if "CORRECTION" in roles
              else "CONFIRMED" if official else "DEVELOPING")
    reporting = {e["source_id"] for e in reports if e["credibility"] == "REPORTED"}
    confidence = ("LOW" if status == "CONTRADICTED" else "HIGH" if official
                  else "MEDIUM" if len(reporting) >= 2 else "LOW")
    lead = min(official or reports or evidence, key=lambda e: (e["occurred_at"], e["linked_at"]))
    return {"event_id": event_id, "event_type": head[0], "category": head[1], "subject": head[2],
            "subject_status": head[3], "status": status, "confidence": confidence, "occurred_at": lead["occurred_at"],
            "lead_article_id": lead["article_id"], "created_at": head[4], "evidence": evidence}


def prune(conn: sqlite3.Connection, article_ids: list[str]) -> None:
    """Links of removed articles go with them; an event left with no link goes too."""
    for article in article_ids:
        conn.execute("DELETE FROM news_event_evidence WHERE article_id = ?", (article,))
    conn.execute("DELETE FROM news_events WHERE event_id NOT IN (SELECT DISTINCT event_id FROM news_event_evidence)")
