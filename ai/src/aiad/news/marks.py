"""T-3611 step 8: what a reader of the News page needs beside each story, read from the step 3-4 tables (no new store).

marks       per story (all its reports' articles): the event category and type, the highest severity, the source mark
            (OFFICIAL when an official source carried it, else REPORTED or UNVERIFIED), the sentiment (UNKNOWN is never
            NEUTRAL), the classifier state (CLASSIFIED / PENDING: no label yet) and its event with the event's status.
filters     the page's category / severity / official-only / source / sector filters, applied before the page is cut.
event_view  one event: its state, every linked article version with its role (a correction or denial is a row of its
            own, never an overwrite), published vs first-seen time, and the entities it reaches (DIRECT / INDIRECT).
exposure_of one instrument's modelled links: the drivers that reach it directly, its sector, and the drivers that reach
            that sector (INDIRECT: same-sector companies are not assumed to move alike). All UNCALIBRATED.
Information only: nothing here is a signal, a gate or a forecast.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from aiad.news import events, exposure, labels, official

_SEVERITY = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
_CREDIBILITY = {"OFFICIAL": 3, "REPORTED": 2, "UNVERIFIED": 1}
CATEGORIES_NOTE = "category from the event type table (label_rules.json); UNKNOWN when no rule matched"


def _stamp(moment: datetime) -> str:
    from aiad.news.history import stamp
    return stamp(moment)


def _latest_labels(conn: sqlite3.Connection, keys: list[str], upto: str) -> dict[str, list[dict]]:
    """{story_id: [the newest available classification of each of its articles, with source and event link]}."""
    out: dict[str, list[dict]] = {}
    for i in range(0, len(keys), 400):
        chunk = keys[i:i + 400]
        rows = conn.execute(
            "SELECT s.story_id, s.article_id, c.labels, (SELECT source_id FROM news_observations o WHERE o.article_id = "
            "s.article_id ORDER BY revision DESC LIMIT 1), (SELECT event_id FROM news_event_evidence e WHERE e.article_id "
            "= s.article_id AND e.linked_at <= ? ORDER BY revision LIMIT 1) FROM news_article_story s LEFT JOIN "
            "news_classifications c ON c.article_id = s.article_id AND c.version = (SELECT MAX(version) FROM "
            "news_classifications x WHERE x.article_id = s.article_id AND x.available_at <= ?) "
            f"WHERE s.story_id IN ({','.join('?' * len(chunk))})", (upto, upto, *chunk)).fetchall()
        for story_id, article, body, source_id, event_id in rows:
            out.setdefault(story_id, []).append({"article_id": article, "labels": json.loads(body) if body else None,
                                                 "source_id": source_id or "", "event_id": event_id})
    return out


def mark_of(rows: list[dict], source_ids: list[str], conn: sqlite3.Connection | None = None, upto: str = "") -> dict:
    """One story's marks from its articles' labels (rows) and the feeds that carried it (source_ids)."""
    done = [r for r in rows if r["labels"]]
    is_official = any(official.is_official(s) for s in source_ids) or any(official.is_official(r["source_id"]) for r in rows)
    creds = [r["labels"].get("credibility") for r in done]
    credibility = "OFFICIAL" if is_official else max((c for c in creds if c in _CREDIBILITY), key=_CREDIBILITY.get,
                                                     default="REPORTED" if done else labels.UNKNOWN)
    types = [t for r in done for t in r["labels"].get("event_types") or [] if t != labels.UNKNOWN]
    category = labels.event_type_info(types[0])["category"] if types else labels.UNKNOWN
    severity = max((r["labels"].get("severity") for r in done if r["labels"].get("severity") in _SEVERITY),
                   key=_SEVERITY.get, default=labels.UNKNOWN)
    sentiments = {r["labels"].get("sentiment") for r in done} - {None, labels.UNKNOWN}
    leans = sentiments - {"NEUTRAL"}
    sentiment = (labels.UNKNOWN if not sentiments else "MIXED" if "MIXED" in leans or len(leans) > 1
                 else next(iter(leans)) if leans else "NEUTRAL")
    event_id = next((r["event_id"] for r in rows if r["event_id"]), None)
    state = events.state(conn, event_id, upto) if conn is not None and event_id and upto else None
    return {"category": category, "event_type": types[0] if types else labels.UNKNOWN, "severity": severity,
            "credibility": credibility, "official": is_official, "sentiment": sentiment,
            "classified": "CLASSIFIED" if done else "PENDING", "event_id": event_id,
            "event_status": state["status"] if state else None,
            "corrections": sum(1 for e in (state or {}).get("evidence", []) if e["role"] in ("CORRECTION", "CONTRADICTION"))}


def _group_keys(group: tuple[dict, list[dict]]) -> list[str]:
    return [r.get("dedup_key") for r in group[1] if r.get("dedup_key")] or [group[0].get("dedup_key")]


def _sources(group: tuple[dict, list[dict]]) -> list[str]:
    return [f for r in group[1] for f in ((r.get("provenance") or {}).get("feed_ids") or [r.get("source_id") or ""])]


def marks_for(conn: sqlite3.Connection, groups: list[tuple[dict, list[dict]]], now: datetime) -> list[dict]:
    upto = _stamp(now)
    found = _latest_labels(conn, sorted({k for g in groups for k in _group_keys(g)}), upto)
    return [mark_of([r for k in _group_keys(g) for r in found.get(k, [])], _sources(g), conn, upto) for g in groups]


def sector_of(conn: sqlite3.Connection, symbols: list[str], upto: str) -> dict[str, str]:
    out = {}
    for sym in symbols:
        rel = next((r for r in exposure.relations(conn, upto, from_key=f"SYM:{sym}") if r["relation_type"] == exposure.MEMBER), None)
        if rel:
            out[sym] = rel["to_key"].split(":", 1)[1]
    return out


def apply_filters(conn: sqlite3.Connection, groups: list, now: datetime, *, category: str = "", severity: str = "",
                  official_only: bool = False, source: str = "", sector: str = "") -> list:
    """The groups that pass every filter set (each filter empty = off). Marks are read only when a mark filter is set."""
    category, severity, source, sector = (category or "").upper(), (severity or "").upper(), (source or "").strip().lower(), \
        (sector or "").strip().lower()
    if source:
        groups = [g for g in groups if any(source in str(x).lower() for r in g[1] for x in
                                           [r.get("source_id"), r.get("publisher"), *((r.get("provenance") or {}).get("feed_ids") or [])])]
    if sector:
        upto = _stamp(now)
        syms = sorted({s for g in groups for s in g[0].get("symbols") or []})
        sectors = sector_of(conn, syms, upto)
        groups = [g for g in groups if any(sector in sectors.get(s, "").lower() for s in g[0].get("symbols") or [])]
    if category or severity or official_only:
        kept = []
        for g, m in zip(groups, marks_for(conn, groups, now)):
            if (not category or m["category"] == category) and (not severity or m["severity"] == severity) \
                    and (not official_only or m["official"]):
                kept.append(g)
        groups = kept
    return groups


def event_view(conn: sqlite3.Connection, event_id: str, now: datetime, *, owner: bool = False) -> dict | None:
    """T-4234: an owner-only source's article (BSE) is listed for the owner only; an event with nothing else to show a
    reader is not served to them at all (None)."""
    upto = _stamp(now)
    state = events.state(conn, event_id, upto)
    if state is None:
        return None
    shown = [e for e in state["evidence"] if owner or not official.owner_only(e["source_id"])]
    if state["evidence"] and not shown:
        return None
    rows = []
    for e in shown:
        o = conn.execute("SELECT title, url, published_at, first_seen_at, time_precision FROM news_observations WHERE "
                         "article_id = ? AND revision = ?", (e["article_id"], e["revision"])).fetchone()
        rows.append({**e, "title": o[0] if o else None, "url": o[1] if o else None, "published_at": o[2] if o else None,
                     "first_seen_at": o[3] if o else None, "time_precision": o[4] if o else None,
                     "official": official.is_official(e["source_id"])})
    return {"schema_version": "aiad.news.event.v1", "as_of": upto,
            **{k: v for k, v in state.items() if k != "evidence"}, "articles": rows,
            "exposure": exposure.affected(conn, event_id, upto)}


def exposure_of(conn: sqlite3.Connection, symbol: str, now: datetime) -> dict:
    upto, key = _stamp(now), f"SYM:{symbol.strip().upper()}"
    links = [{"driver": r["from_key"], "path": r["path"], "sign": r["sign"] or exposure.UNKNOWN, "via": key,
              "confidence": r["confidence"], "calibration": r["calibration"], "relation_type": r["relation_type"],
              "evidence": r["evidence"], "observed_sensitivity": r["observed_sensitivity"]}
             for r in exposure.relations(conn, upto, to_key=key)]
    sector = sector_of(conn, [key[4:]], upto).get(key[4:])
    if sector:
        for r in exposure.relations(conn, upto, to_key=f"SECTOR:{sector}"):
            if r["relation_type"] != exposure.MEMBER:
                links.append({"driver": r["from_key"], "path": "INDIRECT", "sign": exposure.UNKNOWN, "via": f"SECTOR:{sector}",
                              "confidence": r["confidence"], "calibration": r["calibration"], "relation_type": r["relation_type"],
                              "evidence": r["evidence"], "observed_sensitivity": None,
                              "sector_sign": r["sign"] or exposure.UNKNOWN})
    return {"schema_version": "aiad.news.exposure.v1", "symbol": key[4:], "sector": sector, "as_of": upto, "links": links,
            "note": "modelled relations, UNCALIBRATED; a sector link is the sector's, not this company's own"}
