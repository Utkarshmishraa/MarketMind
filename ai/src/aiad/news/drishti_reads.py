"""T-4119 (owner 19 Nov 2026: use the new sources to verify and understand market sentiment): the Drishti sentiment read
of a company, of a set of companies (an index's members) and, known before a moment, of an alert's instrument, with the
MEASURED value of the label beside it. Stored data only (0 credits, no Drishti call, no Kite call).

A read counts the stored stories the provider linked to a company (``aiad.news.drishti_intel.items``: its positive /
negative / neutral labels, the traded companies it named), over the last ``days`` days, and says: how many, how the labels
split, the newest, and a recency-weighted score (each story weighs 0.5 ** (age / HALF_LIFE_HOURS), +1 positive, 0 neutral,
-1 negative). The words "lean" and "strong" are UNCALIBRATED house cut-offs (below); the read is a description of what was
published, never a forecast.

The measured value is the News › Drishti label table (``drishti_intel.view``: the next-session and 3-session return against
the traded universe by label, with a placebo and 95 % intervals) reduced to one verdict per label (EDGE / NO_EDGE / EARLY /
TOO_FEW, ``drishti_intel.verdict``). It is kept in the news store (one row, ``drishti_record``) because a full view reads
recorded prices from market-data: a read never waits for it, and asks for a background refresh when the row is older than
RECORD_TTL_HOURS. Until a row exists the read says the measured value is being prepared.

INFORMATION ONLY: nothing here gates, scores, sizes or approves; an AI read is not made here (the label is the provider's).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from aiad.news import drishti_facts, drishti_intel as di

log = logging.getLogger(__name__)   # routed through shared logging by the service setup

SCHEMA = "aiad.news.drishti_reads.v1"
LABEL = di.LABEL
HALF_LIFE_HOURS = 36.0        # UNCALIBRATED house value: a story's weight halves every 36 hours
LEAN_SCORE = 0.35             # UNCALIBRATED: |weighted score| at or above this, with MIN_STORIES stories: a lean
STRONG_SCORE = 0.6            # UNCALIBRATED: |weighted score| at or above this, with STRONG_STORIES stories and fresh news: strong
MIN_STORIES = 2
STRONG_STORIES = 3
FRESH_HOURS = 48              # UNCALIBRATED: the newest story is "recent" inside this
RECORD_TTL_HOURS = 12.0       # the stored label record is refreshed in the background when older
RECORD_DAYS = 90              # the window of the label record
MAX_SYMBOLS = 400
STORY_PREVIEW_LIMIT = 3   # the watchlist needs a few readable headlines, not the full research history
TABLE = """
CREATE TABLE IF NOT EXISTS drishti_record (id INTEGER PRIMARY KEY CHECK (id = 1), computed_at TEXT NOT NULL,
    body_json TEXT NOT NULL);
"""
_refreshing = threading.Lock()


def _age_words(hours: float) -> str:
    if hours < 1:
        return "under 1 h ago"
    if hours < 48:
        return f"{int(hours)} h ago"
    return f"{int(hours // 24)} days ago"


def _read_of(stories: list[dict], now: datetime, days: int) -> dict:
    """The sentiment read of these stories (newest first): counts, share, newest, weighted score, lean, strong and words."""
    counts = {s: 0 for s in di.SENTIMENTS}
    weight = score = 0.0
    newest: datetime | None = None
    for story in stories:
        label = story.get("sentiment")
        if label:
            counts[label] += 1
        at = datetime.fromisoformat(story["published_at"])
        newest = at if newest is None or at > newest else newest
        if label:
            w = 0.5 ** (max((now - at).total_seconds(), 0.0) / 3600 / HALF_LIFE_HOURS)
            weight += w
            score += w * di.SCORE[label]
    total = len(stories)
    weighted = round(score / weight, 3) if weight else None
    age_h = (now - newest).total_seconds() / 3600 if newest else None
    lean = None
    if total >= MIN_STORIES and weighted is not None and abs(weighted) >= LEAN_SCORE:
        lean = "positive" if weighted > 0 else "negative"
    elif total >= MIN_STORIES and weighted is not None:
        lean = "mixed"
    strong = bool(lean in ("positive", "negative") and total >= STRONG_STORIES and abs(weighted) >= STRONG_SCORE
                  and age_h is not None and age_h <= FRESH_HOURS)
    words = None
    if total:
        parts = [f"{counts[s]} {s}" for s in ("positive", "negative", "neutral") if counts[s]]
        words = (f"{total} {'story' if total == 1 else 'stories'} in {days} days: {', '.join(parts)}, newest "
                 f"{_age_words(age_h)}")
    return {"stories": total, "counts": counts, "weighted_score": weighted, "lean": lean, "strong": strong,
            "newest_at": newest.isoformat() if newest else None, "newest_age_hours": round(age_h, 1) if age_h is not None else None,
            "window_days": days, "text": words}


# ---- the measured value of the label ----------------------------------------------------------------------------------

def ensure_record(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)


def record_of(view_body: dict) -> dict:
    """The part of a News › Drishti view the reads keep: the verdict per label and horizon, the sample size and the sessions
    behind it, in the plain words a card shows."""
    sample = view_body.get("sample") or {}
    out: dict = {"window_days": view_body.get("window_days"), "sessions": sample.get("sessions"),
                 "items": sample.get("items"), "labels": {}}
    for label, horizons in (view_body.get("record") or {}).items():
        out["labels"][label] = {h: dict(v) for h, v in horizons.items()}
    return out


def save_record(conn: sqlite3.Connection, view_body: dict, now: datetime) -> dict:
    """Keep the label record of a computed view (the one row)."""
    ensure_record(conn)
    body = {**record_of(view_body), "computed_at": now.astimezone(UTC).isoformat()}
    with conn:
        conn.execute("INSERT INTO drishti_record VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET computed_at = excluded.computed_at, "
                     "body_json = excluded.body_json", (body["computed_at"], json.dumps(body)))
    return body


def stored_record(conn: sqlite3.Connection) -> dict | None:
    ensure_record(conn)
    row = conn.execute("SELECT body_json FROM drishti_record WHERE id = 1").fetchone()
    return json.loads(row[0]) if row else None


def _pct(value: float | None) -> str:
    return "?" if value is None else f"{value * 100:+.2f}%"


def label_value(rec: dict | None, label: str) -> dict:
    """What the record says about ``label``: {state, word, text} from its next-session row. state NONE (no record kept yet)
    is told apart from TOO_FEW / EARLY / NO_EDGE / EDGE; the text is the one line a card quotes."""
    row = ((rec or {}).get("labels") or {}).get(label, {}).get("next_1")
    if not row:
        return {"state": "NONE", "word": "no record kept yet", "text": f"{label.capitalize()} labels so far: no record kept yet"}
    mean = row.get("mean")
    text = (f"{label.capitalize()} labels so far: {_pct(mean)} next session against the market (n {row['n']}, "
            f"{row['sessions']} sessions): {row['word']}")
    return {"state": row["state"], "word": row["word"], "n": row["n"], "sessions": row["sessions"], "mean": mean,
            "hit_rate": row.get("hit_rate"), "placebo_hit_rate": row.get("placebo_hit_rate"), "text": text}


def record_view(conn: sqlite3.Connection, now: datetime) -> dict:
    """{state, computed_at, sessions, values: {positive, negative}}; state READY, STALE (older than RECORD_TTL_HOURS) or
    NONE. A read of it never waits for a computation."""
    rec = stored_record(conn)
    state = "NONE"
    if rec:
        age = now - datetime.fromisoformat(rec["computed_at"])
        state = "READY" if age <= timedelta(hours=RECORD_TTL_HOURS) else "STALE"
    return {"state": state, "computed_at": (rec or {}).get("computed_at"), "sessions": (rec or {}).get("sessions"),
            "items": (rec or {}).get("items"), "window_days": (rec or {}).get("window_days"),
            "values": {s: label_value(rec, s) for s in ("positive", "negative")}}


def refresh_record(now: datetime | None = None, **view_kwargs) -> dict:
    """Compute the News › Drishti view over RECORD_DAYS and keep its record (reads recorded closes from market-data, so it
    can take seconds: run it in the background). Never raises."""
    from aiad.news import store as news_store

    now = now or datetime.now(UTC)
    try:
        conn = news_store.connect()
        try:
            body = di.view(conn, now, days=RECORD_DAYS, **view_kwargs)
            if body.get("status") == "EMPTY":
                return {"state": "EMPTY"}
            return {"state": "SAVED", **save_record(conn, body, now)}
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - a read goes on without the record
        log.warning("drishti_record_refresh_failed error=%s", type(exc).__name__)
        return {"state": "FAILED"}


def _kick_refresh(starter: Callable[[Callable[[], None]], None] | None = None) -> bool:
    """Ask for one background refresh of the record (never two at once). ``starter`` runs the job (tests pass one that
    runs it at once)."""
    if not _refreshing.acquire(blocking=False):
        return False

    def run() -> None:
        try:
            refresh_record()
        finally:
            _refreshing.release()
    if starter is not None:
        starter(run)
    else:
        threading.Thread(target=run, name="drishti-record", daemon=True).start()
    return True


# ---- the reads ---------------------------------------------------------------------------------------------------------

def reads(conn: sqlite3.Connection, now: datetime, symbols: list[str], *, days: int = 3, aggregate: bool = False,
          loaded_by: datetime | None = None, starter: Callable | None = None, with_facts: bool = True,
          refresh: bool = True) -> dict:
    """The Drishti sentiment read of each of ``symbols`` (and, with ``aggregate``, of the distinct stories of all of them:
    an index's members), the company facts and the measured value of the labels. ``loaded_by``: a known-before read: only
    stories first seen and facts stored by then. ``refresh``: ask for a background refresh of an old label record (a
    known-before read, an alert's context, asks for none). Never raises for missing data: it says so."""
    days = max(1, min(30, int(days)))
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))[:MAX_SYMBOLS]
    found = [i for i in di.items(conn, now - timedelta(days=days))
             if datetime.fromisoformat(i["published_at"]) <= now
             and (loaded_by is None or (i["first_seen_at"] and datetime.fromisoformat(i["first_seen_at"]) <= loaded_by))]
    by_name: dict[str, list[dict]] = {s: [] for s in wanted}
    for story in found:
        for sym in story["companies"]:
            if sym in by_name:
                by_name[sym].append(story)
    rec = record_view(conn, now)
    if refresh and rec["state"] != "READY":
        _kick_refresh(starter)
    names = {}
    for symbol, stories in by_name.items():
        reading = _read_of(stories, now, days)
        reading["articles"] = [{"title": story["title"], "sentiment": story["sentiment"],
                                "published_at": story["published_at"],
                                "age": _age_words(max((now - datetime.fromisoformat(story["published_at"])).total_seconds(), 0) / 3600)}
                               for story in stories[:STORY_PREVIEW_LIMIT] if story.get("title")]
        names[symbol] = reading
    body: dict = {"schema": SCHEMA, "as_of": now.astimezone(UTC).isoformat(), "label": LABEL, "credits": 0,
                  "window_days": days, "record": rec, "names": names}
    if aggregate:
        distinct = {st["key"]: st for v in by_name.values() for st in v}
        body["aggregate"] = {**_read_of(sorted(distinct.values(), key=lambda i: i["published_at"], reverse=True), now, days),
                             "names_asked": len(wanted),
                             "names_with_news": sum(1 for v in by_name.values() if v)}
    if with_facts:
        body["facts"] = drishti_facts.facts_for(conn, wanted, now, loaded_by=loaded_by)
    return body
