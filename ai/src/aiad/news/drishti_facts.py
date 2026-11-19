"""T-4119 (owner 19 Nov 2026, fundamentals context): the company facts of a saved, already-paid Drishti run, kept next to
the stories and read back per company, 0 credits and no request.

Four kinds, from the saved answers of `/v1/earnings`, `/v1/concalls`, `/v1/announcements` and `/v1/block-deals`
(capability matrix 19 Nov 2026): RESULT (a quarter's results summary), CONCALL (the management call's own tone: how
many positive and negative points Drishti's summary lists), ANNOUNCEMENT (an exchange filing with its category and whether
Drishti lists the category as important) and BLOCK_DEAL (shares, price, value, exchange). A row is kept by its Drishti
id (loading the same run again adds nothing). Signed file links (audio, transcript, logos) are NEVER stored: a row is
rebuilt field by field.

What this is not: a forward calendar. Drishti's `upcoming` routes answered no row for the traded universe on 18 Nov 2026
(earnings and concalls, three groups), so the next results date on a card stays the NSE calendar's (core
ideas/event_check.py); these facts are what already happened. Information only: nothing here gates, scores or approves.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = "aiad.news.drishti_facts.v1"
RESULT, CONCALL, ANNOUNCEMENT, BLOCK_DEAL = "RESULT", "CONCALL", "ANNOUNCEMENT", "BLOCK_DEAL"
ROUTES = {"/v1/earnings": RESULT, "/v1/concalls": CONCALL, "/v1/announcements": ANNOUNCEMENT,
          "/v1/block-deals": BLOCK_DEAL}
TEXT_MAX = 300
RECENT_DAYS = {RESULT: 45, CONCALL: 45, ANNOUNCEMENT: 7, BLOCK_DEAL: 7}   # how far back a fact is still "recent" (UNCALIBRATED)
MAX_ANNOUNCEMENTS = 4
TABLE = """
CREATE TABLE IF NOT EXISTS drishti_facts (fact_id TEXT PRIMARY KEY, kind TEXT NOT NULL, symbol TEXT NOT NULL,
    event_at TEXT NOT NULL, category TEXT, text TEXT NOT NULL, detail_json TEXT NOT NULL, run TEXT NOT NULL,
    loaded_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS drishti_facts_symbol ON drishti_facts (symbol, kind, event_at);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)


def quarter_words(value: object) -> str | None:
    """'q2_27' -> 'Q2 FY27' (Drishti's quarter code: the quarter, then the financial year's end)."""
    m = re.fullmatch(r"q([1-4])_(\d{2})", str(value or "").strip().lower())
    return f"Q{m.group(1)} FY{m.group(2)}" if m else None


def _clip(value: object, size: int = TEXT_MAX) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:size]


def _points(analysis: object) -> tuple[int, int] | None:
    """(positive, negative) point counts of a concall's sentiment analysis; None when it has no such lists."""
    sentiment = analysis.get("sentiment") if isinstance(analysis, dict) else None
    key = sentiment.get("key_indicators") if isinstance(sentiment, dict) else None
    if not isinstance(key, dict):
        return None
    pos, neg = key.get("positive"), key.get("negative")
    if not isinstance(pos, list) and not isinstance(neg, list):
        return None
    return len(pos) if isinstance(pos, list) else 0, len(neg) if isinstance(neg, list) else 0


def to_fact(kind: str, row: dict, important: set[str]) -> dict | None:
    """One saved answer row as a fact (field by field: no link, no logo), or None without a symbol or a time."""
    symbol = str(row.get("symbol") or "").strip().upper()
    at = str(row.get("date") or "").strip()
    fid = str(row.get("id") or "").strip()
    if not (symbol and at and fid):
        return None
    base = {"fact_id": f"{kind}:{fid}", "kind": kind, "symbol": symbol, "event_at": at}
    if kind == RESULT:
        quarter = quarter_words(row.get("quarter"))
        detail = {"quarter": quarter, "significant": str(row.get("earnings_significant")).lower() == "true"
                  if row.get("earnings_significant") is not None else None,
                  "guidance": _clip(row.get("management_guidance")) or None}
        return {**base, "category": quarter, "text": _clip(row.get("summary")), "detail": detail}
    if kind == CONCALL:
        quarter = quarter_words(row.get("quarter"))
        points = _points(row.get("sentiment_analysis"))
        short = row.get("short_analysis") if isinstance(row.get("short_analysis"), dict) else {}
        detail = {"quarter": quarter, "positive_points": points[0] if points else None,
                  "negative_points": points[1] if points else None, "red_flags": _clip(short.get("redflags")) or None}
        text = (f"{quarter or 'Latest'} management call: {points[0]} positive and {points[1]} negative points"
                if points else f"{quarter or 'Latest'} management call held")
        return {**base, "category": quarter, "text": text, "detail": detail}
    if kind == ANNOUNCEMENT:
        category = _clip(row.get("category"), 80) or None
        return {**base, "category": category, "text": _clip(row.get("summary")),
                "detail": {"important": category in important if category else None}}
    if kind == BLOCK_DEAL:
        try:
            shares, price, value = int(row["shares"]), float(row["price"]), float(row["trade_value_cr"])
        except (KeyError, TypeError, ValueError):
            return None
        exchange = _clip(row.get("exchange"), 8) or None
        return {**base, "category": exchange,
                "text": f"{shares:,} shares at Rs {price:,.2f} (Rs {value:,.2f} crore) on {exchange or 'an exchange'}",
                "detail": {"shares": shares, "price": price, "value_crore": value, "exchange": exchange}}
    return None


def saved_facts(folder: Path) -> list[dict]:
    """Every fact of a saved discovery run (report.json names each step's route; a step's <step>.json is read). A row
    seen in several steps (a detailed pass repeats a list row) is kept once, the last reading of it."""
    steps = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    important: set[str] = set()
    cats = folder / "categories.json"
    if cats.is_file():
        data = (json.loads(cats.read_text(encoding="utf-8")) or {}).get("data") or {}
        important = {str(c) for c in data.get("important") or []}
    out: dict[str, dict] = {}
    for step, finding in steps.items():
        kind = ROUTES.get(finding.get("route")) if isinstance(finding, dict) else None
        answer = folder / f"{step}.json"
        if kind is None or not answer.is_file():
            continue
        body = json.loads(answer.read_text(encoding="utf-8"))
        for row in (body.get("data") if isinstance(body, dict) else None) or []:
            fact = to_fact(kind, row, important) if isinstance(row, dict) else None
            if fact:
                out[fact["fact_id"]] = fact
    return list(out.values())


def store(conn: sqlite3.Connection, facts: list[dict], run: str, now: datetime) -> int:
    """Keep the facts (a known id is refreshed in place); the number of NEW facts."""
    ensure(conn)
    new = 0
    with conn:
        for f in facts:
            known = conn.execute("SELECT 1 FROM drishti_facts WHERE fact_id = ?", (f["fact_id"],)).fetchone()
            new += 0 if known else 1
            conn.execute("INSERT INTO drishti_facts VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(fact_id) DO UPDATE SET "
                         "text = excluded.text, detail_json = excluded.detail_json, category = excluded.category",
                         (f["fact_id"], f["kind"], f["symbol"], f["event_at"], f["category"], f["text"],
                          json.dumps(f["detail"], ensure_ascii=False, sort_keys=True), run,
                          now.astimezone(UTC).isoformat()))
    return new


def load_saved(conn: sqlite3.Connection, folder: Path, now: datetime | None = None) -> dict:
    """Load a saved run's facts (0 credits, no request). Idempotent."""
    facts = saved_facts(folder)
    new = store(conn, facts, folder.name, now or datetime.now(UTC))
    return {"facts": len(facts), "new": new, "kinds": {k: sum(1 for f in facts if f["kind"] == k) for k in ROUTES.values()}}


def _when(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def facts_for(conn: sqlite3.Connection, symbols: list[str], now: datetime, *, loaded_by: datetime | None = None) -> dict:
    """{symbol: {result, concall, announcements, block_deals}} of the facts known at ``now`` (event at or before it; with
    ``loaded_by`` only those stored by then: a known-before read). The newest RESULT and CONCALL inside RECENT_DAYS,
    the newest announcements and every block deal inside theirs; each carries ``days_ago``. A name with none: {}."""
    ensure(conn)
    wanted = sorted({s.upper() for s in symbols if s})
    out: dict[str, dict] = {}
    if not wanted:
        return out
    marks = ",".join("?" * len(wanted))
    sql = (f"SELECT kind, symbol, event_at, category, text, detail_json, loaded_at FROM drishti_facts WHERE symbol IN ({marks}) "
           "ORDER BY event_at DESC")
    for kind, symbol, at, category, text, detail, loaded in conn.execute(sql, wanted).fetchall():
        when = _when(at)
        if when is None or when > now or (loaded_by is not None and (_when(loaded) or now) > loaded_by):
            continue
        age = (now - when).days
        if age > RECENT_DAYS[kind]:
            continue
        fact = {"kind": kind, "at": when.isoformat(), "days_ago": age, "category": category, "text": text,
                **json.loads(detail or "{}")}
        row = out.setdefault(symbol, {"result": None, "concall": None, "announcements": [], "block_deals": []})
        if kind == RESULT and row["result"] is None:
            row["result"] = fact
        elif kind == CONCALL and row["concall"] is None:
            row["concall"] = fact
        elif kind == ANNOUNCEMENT and len(row["announcements"]) < MAX_ANNOUNCEMENTS:
            row["announcements"].append(fact)
        elif kind == BLOCK_DEAL:
            row["block_deals"].append(fact)
    return out
