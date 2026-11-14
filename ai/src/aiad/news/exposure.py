"""T-3611 step 4: exposure relations (relational, in the news store; no graph database) and the entities an event reaches.

A relation joins two entity keys: SYM:<symbol> (a company), SECTOR:<NSE industry>, INDEX:<index>, COMMODITY:<name>,
CURRENCY:<pair>, MACRO:<indicator>. Two kinds:
  - company -> sector (MEMBER_OF_SECTOR): from the official NIFTY 50 list's industry column (core/config/
    nifty50_constituents.json, NSE); membership has no sign;
  - modelled relations (exposure_relations.json, which the owner edits): driver -> sector / index / company, and
    sector -> index. Each has a type, a path (DIRECT / INDIRECT), a sign for a RISE in the driver (POSITIVE, NEGATIVE,
    MIXED, CONDITIONAL), its conditions, evidence (source, URL, retrieved date), a confidence, a horizon, a validation
    date and calibration UNCALIBRATED.
Rows are versions, only ever added: a changed relation is a new version, a removed one is marked retired. A read for a
moment uses the version loaded by then whose validation date had passed and that was not yet retired (known before T).

Observed sensitivity is a separate table (news_exposure_observed), written only by a measurement (event studies, step
7); nothing here writes it and a modelled relation never fills it: until measured it is None.

How an event reaches entities (affected): a company event reaches its company DIRECT (its own news), and its sector and
that sector's index INDIRECT with sign UNKNOWN (membership only); its peers are never reached. A driver event (an
event_drivers rule: an RBI policy decision moves the policy rate) reaches each relation target with the relation's path
and sign; a sector reached that way passes on INDIRECT to its index (same sign when the index relation is POSITIVE) and
to its member companies with sign UNKNOWN: same-sector companies are not assumed to move alike; only a company's own
relation gives it a sign.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from aiad.news import events

CONFIG_PATH = Path(__file__).with_name("exposure_relations.json")
SECTOR_MAP_NAME = "nifty50_constituents.json"
KINDS = ("SYM", "SECTOR", "INDEX", "COMMODITY", "CURRENCY", "MACRO")
PATHS = ("DIRECT", "INDIRECT")
SIGNS = ("POSITIVE", "NEGATIVE", "MIXED", "CONDITIONAL")
CONFIDENCE = ("HIGH", "MEDIUM", "LOW")
HORIZONS = ("DAYS", "WEEKS", "MONTHS")
UNKNOWN = "UNKNOWN"
MEMBER = "MEMBER_OF_SECTOR"

TABLES = """
    CREATE TABLE IF NOT EXISTS news_exposure_relations (relation_id TEXT NOT NULL, version INTEGER NOT NULL,
        config_version TEXT NOT NULL, from_key TEXT NOT NULL, to_key TEXT NOT NULL, relation_type TEXT NOT NULL,
        path TEXT NOT NULL, sign TEXT, conditions TEXT NOT NULL, evidence TEXT NOT NULL, confidence TEXT NOT NULL,
        horizon TEXT NOT NULL, calibration TEXT NOT NULL, validated_on TEXT NOT NULL, body_hash TEXT NOT NULL,
        loaded_at TEXT NOT NULL, retired_at TEXT, PRIMARY KEY (relation_id, version));
    CREATE INDEX IF NOT EXISTS idx_news_exposure_from ON news_exposure_relations(from_key);
    CREATE INDEX IF NOT EXISTS idx_news_exposure_to ON news_exposure_relations(to_key);
    CREATE TABLE IF NOT EXISTS news_exposure_observed (relation_id TEXT NOT NULL, measured_at TEXT NOT NULL,
        value REAL NOT NULL, unit TEXT NOT NULL, method TEXT NOT NULL, sample_size INTEGER NOT NULL,
        PRIMARY KEY (relation_id, measured_at));
    CREATE TABLE IF NOT EXISTS news_exposure_sync (id INTEGER PRIMARY KEY CHECK (id = 1), digest TEXT NOT NULL,
        synced_at TEXT NOT NULL);
"""
_FIELDS = ("relation_id", "version", "config_version", "from_key", "to_key", "relation_type", "path", "sign",
           "conditions", "evidence", "confidence", "horizon", "calibration", "validated_on", "body_hash", "loaded_at",
           "retired_at")


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLES)


def _kind(key: str) -> str:
    kind = key.split(":", 1)[0]
    if ":" not in key or kind not in KINDS:
        raise ValueError(f"exposure entity key {key!r}: expected one of {KINDS} then ':'")
    return kind


def sector_map_path() -> Path | None:
    """The official NIFTY 50 list: AIAD_SECTOR_MAP_FILE, the repository's core/config, or the copy in the ai image."""
    env = os.environ.get("AIAD_SECTOR_MAP_FILE")
    for p in ([Path(env)] if env else [Path(__file__).resolve().parents[4] / "core" / "config" / SECTOR_MAP_NAME,
                                        Path("/opt/aiad-shared/config") / SECTOR_MAP_NAME]):
        if p.is_file():
            return p
    return None


def _sector_rows(path: Path | None) -> list[dict]:
    if path is None:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    evidence = [{"source": f"NSE {data.get('index', 'index')} constituent list, industry column",
                 "url": data["source_url"], "retrieved": data["fetched_on"]}]
    return [{"id": f"sector:{r['symbol']}", "from": f"SYM:{r['symbol']}", "to": f"SECTOR:{r['industry']}",
             "type": MEMBER, "path": "DIRECT", "sign": None, "conditions": [], "evidence": evidence,
             "confidence": "HIGH", "horizon": UNKNOWN, "calibration": "SOURCED", "validated_on": data["fetched_on"]}
            for r in data["rows"] if r.get("industry")]


def load_config(path: Path = CONFIG_PATH) -> dict:
    """The owner's file, checked; each relation's targets expanded to one row per pair (one company, one row)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sources = data.get("evidence", {})
    rows = []
    for rel in data["relations"]:
        if "observed_sensitivity" in rel:
            raise ValueError(f"{rel['id']}: observed sensitivity is measured, never written in the relation file")
        if rel["path"] not in PATHS or rel["sign"] not in SIGNS or rel["confidence"] not in CONFIDENCE \
                or rel["horizon"] not in HORIZONS:
            raise ValueError(f"{rel['id']}: path/sign/confidence/horizon outside {PATHS}/{SIGNS}/{CONFIDENCE}/{HORIZONS}")
        if rel["sign"] == "CONDITIONAL" and not rel.get("conditions"):
            raise ValueError(f"{rel['id']}: a CONDITIONAL sign needs its conditions")
        missing = [e for e in rel.get("evidence") or [] if e not in sources]
        if not rel.get("evidence") or missing:
            raise ValueError(f"{rel['id']}: every relation needs evidence (missing {missing or 'all'})")
        datetime.fromisoformat(rel["validated_on"])
        _kind(rel["from"])
        for target in rel["to"]:
            _kind(target)
            rows.append({"id": f"{rel['id']}:{target}", "from": rel["from"], "to": target, "type": rel["type"],
                         "path": rel["path"], "sign": rel["sign"], "conditions": list(rel.get("conditions") or []),
                         "evidence": [{k: sources[e][k] for k in ("source", "url", "retrieved")} for e in rel["evidence"]],
                         "confidence": rel["confidence"], "horizon": rel["horizon"],
                         "calibration": data.get("calibration", "UNCALIBRATED"), "validated_on": rel["validated_on"]})
    for rule in data.get("event_drivers") or []:
        _kind(rule["driver"])
    return {"version": data["version"], "rows": rows, "event_drivers": list(data.get("event_drivers") or [])}


def _body(row: dict) -> str:
    keep = {k: row[k] for k in ("from", "to", "type", "path", "sign", "conditions", "evidence", "confidence",
                                "horizon", "calibration", "validated_on")}
    return json.dumps(keep, sort_keys=True, ensure_ascii=False)


def sync(conn: sqlite3.Connection, now: datetime, *, config_path: Path = CONFIG_PATH,
         sector_map: Path | None | bool = True) -> dict:
    """Bring the relation table up to the files: a new or changed relation is a new version, a removed one retired.
    Skipped when neither file changed since the last sync. Returns the counts."""
    smap = sector_map_path() if sector_map is True else (sector_map or None)
    texts = [Path(config_path).read_bytes(), smap.read_bytes() if smap else b""]
    digest = hashlib.sha256(b"\0".join(texts)).hexdigest()
    seen = conn.execute("SELECT digest FROM news_exposure_sync WHERE id = 1").fetchone()
    if seen and seen[0] == digest:
        return {"added": 0, "retired": 0, "skipped": True}
    config = load_config(config_path)
    at = events._when(now.isoformat()).astimezone(UTC).isoformat(timespec="microseconds")
    wanted = {r["id"]: r for r in config["rows"] + _sector_rows(smap)}
    latest = {r[0]: r for r in conn.execute(
        "SELECT relation_id, version, body_hash, retired_at FROM news_exposure_relations r WHERE version = "
        "(SELECT MAX(version) FROM news_exposure_relations WHERE relation_id = r.relation_id)").fetchall()}
    added = retired = 0
    for rid, row in wanted.items():
        body = _body(row)
        digest_row = hashlib.sha256(body.encode()).hexdigest()
        last = latest.get(rid)
        if last and last[2] == digest_row and last[3] is None:
            continue
        conn.execute(f"INSERT INTO news_exposure_relations ({', '.join(_FIELDS)}) VALUES "
                     f"({', '.join('?' * len(_FIELDS))})",
                     (rid, (last[1] + 1) if last else 1, config["version"], row["from"], row["to"], row["type"],
                      row["path"], row["sign"], json.dumps(row["conditions"], ensure_ascii=False),
                      json.dumps(row["evidence"], ensure_ascii=False), row["confidence"], row["horizon"],
                      row["calibration"], row["validated_on"], digest_row, at, None))
        if last and last[3] is None:   # the old version stops counting from now (a past read still sees it)
            conn.execute("UPDATE news_exposure_relations SET retired_at = ? WHERE relation_id = ? AND version = ?",
                         (at, rid, last[1]))
        added += 1
    for rid, last in latest.items():
        if rid not in wanted and last[3] is None:
            conn.execute("UPDATE news_exposure_relations SET retired_at = ? WHERE relation_id = ? AND version = ?",
                         (at, rid, last[1]))
            retired += 1
    conn.execute("INSERT OR REPLACE INTO news_exposure_sync VALUES (1, ?, ?)", (digest, at))
    return {"added": added, "retired": retired, "skipped": False}


def relations(conn: sqlite3.Connection, upto: str, *, from_key: str | None = None, to_key: str | None = None) -> list[dict]:
    """The relation versions in force at `upto`: loaded by then, validated by then, not yet retired."""
    sql = ("SELECT * FROM news_exposure_relations WHERE loaded_at <= ? AND validated_on <= ? "
           "AND (retired_at IS NULL OR retired_at > ?)")
    args: list = [upto, upto[:10], upto]
    for column, value in (("from_key", from_key), ("to_key", to_key)):
        if value is not None:
            sql += f" AND {column} = ?"
            args.append(value)
    out = []
    for r in conn.execute(sql + " ORDER BY relation_id", args).fetchall():
        row = dict(zip(_FIELDS, r))
        row["conditions"], row["evidence"] = json.loads(row["conditions"]), json.loads(row["evidence"])
        row["observed_sensitivity"] = observed(conn, row["relation_id"], upto)
        out.append(row)
    return out


def observed(conn: sqlite3.Connection, relation_id: str, upto: str) -> dict | None:
    """The latest measurement made by `upto`; None until one exists (never the modelled sign)."""
    r = conn.execute("SELECT measured_at, value, unit, method, sample_size FROM news_exposure_observed WHERE "
                     "relation_id = ? AND measured_at <= ? ORDER BY measured_at DESC LIMIT 1", (relation_id, upto)).fetchone()
    return dict(zip(("measured_at", "value", "unit", "method", "sample_size"), r)) if r else None


@lru_cache(maxsize=4)
def _drivers(path: str = str(CONFIG_PATH)) -> tuple:
    return tuple(json.dumps(d, sort_keys=True) for d in load_config(Path(path))["event_drivers"])


def drivers_of(event: dict, config_path: Path = CONFIG_PATH) -> list[str]:
    """The driver keys an event moves (event_drivers rules: type + subject, and a source when the rule names one)."""
    source_ids = {e["source_id"] for e in event.get("evidence") or []}
    out = []
    for raw in _drivers(str(config_path)):
        rule = json.loads(raw)
        if rule["event_type"] == event["event_type"] and rule["subject"] == event["subject"] \
                and (not rule.get("source_id") or rule["source_id"] in source_ids) and rule["driver"] not in out:
            out.append(rule["driver"])
    return out


def _link(entity: str, path: str, hop: int, sign: str | None, rel: dict | None, via: str, note: str = "") -> dict:
    return {"entity": entity, "kind": _kind(entity), "path": path, "hop": hop, "sign": sign or UNKNOWN, "via": via,
            "relation_id": rel["relation_id"] if rel else None, "relation_version": rel["version"] if rel else None,
            "relation_type": rel["relation_type"] if rel else None,
            "conditions": (rel["conditions"] if rel else []) + ([note] if note else []),
            "evidence": rel["evidence"] if rel else [], "confidence": rel["confidence"] if rel else None,
            "horizon": rel["horizon"] if rel else None, "calibration": rel["calibration"] if rel else None,
            "observed_sensitivity": rel["observed_sensitivity"] if rel else None}


_MEMBERSHIP = "membership only: this entity's own exposure is not established"


def _onward(conn, sector: str, upto: str, hop: int, sign: str | None, via: str, skip: str | None) -> list[dict]:
    """A sector reached passes on to its index and (sign UNKNOWN) its member companies, all INDIRECT."""
    out = []
    for rel in relations(conn, upto, from_key=sector):
        if rel["relation_type"] == "SECTOR_INDEX":
            onward = sign if rel["sign"] == "POSITIVE" and sign in SIGNS else None
            out.append(_link(rel["to_key"], "INDIRECT", hop, onward, rel, via))
    for rel in relations(conn, upto, to_key=sector):
        if rel["relation_type"] == MEMBER and rel["from_key"] != skip:
            out.append(_link(rel["from_key"], "INDIRECT", hop, None, rel, via, _MEMBERSHIP))
    return out


def affected(conn: sqlite3.Connection, event_id: str, upto: str, *, config_path: Path = CONFIG_PATH) -> dict | None:
    """The entities an event reaches, as known at `upto` (the event's links and the relations in force then)."""
    event = events.state(conn, event_id, upto)
    if event is None:
        return None
    subject, links = event["subject"] or "", []
    if subject.startswith("SYM:"):
        links.append(_link(subject, "DIRECT", 0, None, None, subject, "the company's own event"))
        for rel in relations(conn, upto, from_key=subject):
            if rel["relation_type"] == MEMBER:
                links.append(_link(rel["to_key"], "INDIRECT", 1, None, rel, subject, _MEMBERSHIP))
                links += [x for x in _onward(conn, rel["to_key"], upto, 2, None, subject, subject) if x["kind"] == "INDEX"]
    drivers = drivers_of(event, config_path)
    for driver in drivers:
        for rel in relations(conn, upto, from_key=driver):
            links.append(_link(rel["to_key"], rel["path"], 1, rel["sign"], rel, driver))
            if rel["to_key"].startswith("SECTOR:"):
                links += _onward(conn, rel["to_key"], upto, 2, rel["sign"], driver, None)
    best: dict[str, dict] = {}
    for x in links:   # one row per entity: the nearest, a DIRECT before an INDIRECT, a signed before an UNKNOWN
        rank = (x["hop"], x["path"] != "DIRECT", x["sign"] == UNKNOWN)
        if x["entity"] not in best or rank < best[x["entity"]]["_rank"]:
            best[x["entity"]] = {**x, "_rank": rank}
    rows = sorted(best.values(), key=lambda x: (x["_rank"], x["entity"]))
    return {"event_id": event_id, "subject": event["subject"], "drivers": drivers,
            "links": [{k: v for k, v in x.items() if k != "_rank"} for x in rows],
            "note": "modelled relations, UNCALIBRATED; observed sensitivity stays empty until measured"}
