"""Idea journal and session record (T-494; reviews 05 §11.3-5, §12, §14; 06 §6.4; expert panel Q1).

RECORDING ONLY. Nothing in this module approves, gates, sizes, alerts or orders anything, and no decision path reads it:
it keeps the numbers a later analysis needs and that were computed on read and lost before.

Tables (in the idea database, created on first use, additive, nothing is rewritten):

* ``idea_alert_snapshots`` - one row per entry card, first write wins: when the inbox first served the card
  (``first_shown_at``), the idea's own price, and the live bid / ask / LTP the inbox fetched for it.
* ``idea_marks`` - prices of the idea's own instrument at fixed moments, first write wins: ``PLAN_EXIT`` (close of
  the bar ending at the plan exit on the entry session), ``NEXT_OPEN`` (open of the first bar of the next session with
  bars) and ``NEXT_PLAN_EXIT``. They feed the carry measurement (panel Q1: the 15:15 result beside the horizon result,
  gap-through-stop rate). A mark is only written when the exact bar is present; it is never interpolated.
* ``idea_process_journal`` - append-only notes by the user per idea (05 §11.3 "Process" group): followed the plan,
  which rule was broken, failure reason from the FIXED vocabulary of 05 §11.4, free-text note, optional mood tag.

Read side (``session_journal``) joins these with what the inbox and the idea-position links already store: inbox
``received_at`` (MIA put the card up), ``decided_at`` / status (approve / reject = ``acted_at``), an approval whose note
starts with ``OVERRIDE`` (the written override reason, risk.yaml idea_gate.min_override_chars) and the link state
(ENTERED / SKIPPED / LAPSED, the user's own take).
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta, timezone

from orchestrator.ideas.series import IST

_log = logging.getLogger(__name__)   # routed to the central Operations collector by market_observability
SCHEMA = "idea_journal/1"
# 05 §11.4 (trading-domain review, 5 Oct 2026): failure reasons as a fixed vocabulary so they can be counted.
FAILURE_CODES = ("NO_FOLLOW_THROUGH", "REVERSED_AFTER_T1", "STOPPED_THEN_WORKED", "IV_CRUSH", "THETA_TIME_OUT",
                 "SPREAD_SLIPPAGE", "AGAINST_REGIME", "EVENT", "OVERSIZED_LIMIT_EXIT", "LATE_ENTRY_CHASE", "DATA_GAP")
MARK_KINDS = ("PLAN_EXIT", "NEXT_OPEN", "NEXT_PLAN_EXIT")
TAKEN_LINK_STATES = ("ENTERED", "CLOSED")
NOT_TAKEN_LINK_STATES = ("SKIPPED", "LAPSED")
NOTE_MAX, TAG_MAX = 500, 32
_TABLES = """
CREATE TABLE IF NOT EXISTS idea_alert_snapshots (
  event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT, event_type TEXT,
  received_at TEXT, first_shown_at TEXT NOT NULL, idea_price REAL, bid REAL, ask REAL, ltp REAL, spread_pct REAL,
  quote_as_of TEXT, quote_source TEXT, quote_verdict TEXT, quote_missing_reason TEXT);
CREATE INDEX IF NOT EXISTS idea_alert_snapshots_idea ON idea_alert_snapshots(idea_id);
CREATE TABLE IF NOT EXISTS idea_marks (
  idea_id TEXT NOT NULL, kind TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, at TEXT NOT NULL,
  price REAL NOT NULL, bar_minutes INTEGER NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY (idea_id, kind));
CREATE TABLE IF NOT EXISTS idea_process_journal (
  entry_id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL, mode TEXT NOT NULL, recorded_at TEXT NOT NULL,
  followed_plan INTEGER, rule_broken TEXT, failure_code TEXT, note TEXT, mood TEXT);
CREATE INDEX IF NOT EXISTS idea_process_journal_idea ON idea_process_journal(idea_id, entry_id);
"""
_ready: set[str] = set()
_shown: set[tuple[str, str]] = set()   # (database, event_id) already snapshotted by this process: no repeat writes
_lock = threading.Lock()


class JournalError(ValueError):
    """A process-journal entry that does not fit the fixed vocabulary or limits (HTTP 422 at the API)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _num(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _parse(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def _ist_day(value) -> str | None:
    moment = _parse(value)
    return moment.astimezone(IST).date().isoformat() if moment else None


def ensure_schema(store) -> None:
    key = str(store.database_path)
    if key in _ready:
        return
    with _lock:
        if key in _ready:
            return
        with store.connect() as conn:
            conn.executescript(_TABLES)
        _ready.add(key)


# ── writers (recording only) ─────────────────────────────────────────────────────────────────────────────────────

def record_first_shown(store, item: dict, now: datetime | None = None) -> bool:
    """Snapshot an entry card the first time the inbox serves it: when, the idea's price and the live quote the inbox
    fetched for it (``item["liquidity"]``, liquidity.option_quote). First write wins; True when a row was written.
    Meant to be called once per annotated pending entry card; it never changes the item or any verdict."""
    payload = item.get("payload") or {}
    event_id, idea_id = item.get("event_id"), payload.get("idea_id")
    if not event_id or not idea_id:
        return False
    key = (str(store.database_path), str(event_id))
    if key in _shown:
        return False
    ensure_schema(store)
    quote = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    two_sided = bool(quote) and quote.get("verdict") in ("OK", "THIN")
    missing = None if two_sided else (
        "no live quote fetched for this card (only live option entry cards fetch one)" if quote is None
        else f"live quote verdict {quote.get('verdict')}: " + "; ".join(str(r) for r in quote.get("reasons") or []))
    shown_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    with store.connect() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO idea_alert_snapshots (event_id, idea_id, mode, session, event_type, received_at,"
            " first_shown_at, idea_price, bid, ask, ltp, spread_pct, quote_as_of, quote_source, quote_verdict,"
            " quote_missing_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (event_id, idea_id, store.mode, _ist_day(item.get("event_at")), payload.get("event_type"),
             item.get("received_at"), shown_at, _num(payload.get("price")),
             _num(quote.get("bid")) if two_sided else None, _num(quote.get("ask")) if two_sided else None,
             _num(quote.get("ltp")) if quote else None, _num(quote.get("spread_pct")) if two_sided else None,
             (quote or {}).get("as_of"), (quote or {}).get("source"), (quote or {}).get("verdict"), missing))
    _shown.add(key)
    return cursor.rowcount == 1


def marks_from_bars(entry_at, bars, bar_minutes: int, plan_exit: time) -> list[dict]:
    """Marks for one idea from closed bars of its own instrument (``Bar``: ts = open time, tz-aware). Only exact bars
    count: PLAN_EXIT needs the bar that ENDS at the plan exit on the entry session; NEXT_OPEN is the open of the first
    bar of the next session that has bars; NEXT_PLAN_EXIT the bar ending at the plan exit on that session."""
    entry = _parse(entry_at)
    if entry is None or not bars or not bar_minutes:
        return []
    step = timedelta(minutes=int(bar_minutes))
    day = entry.astimezone(IST).date()
    ordered = sorted(bars, key=lambda b: b.ts)
    out: list[dict] = []

    def ending_at(session: date) -> dict | None:
        target = datetime.combine(session, plan_exit, IST)
        bar = next((b for b in ordered if b.ts + step == target), None)
        if bar is None:
            return None
        return {"session": session.isoformat(), "at": target.isoformat(), "price": float(bar.close)}

    if entry < datetime.combine(day, plan_exit, IST):
        found = ending_at(day)
        if found:
            out.append({"kind": "PLAN_EXIT", **found})
    nxt = next((b for b in ordered if b.ts.astimezone(IST).date() > day), None)
    if nxt is not None:
        session = nxt.ts.astimezone(IST).date()
        out.append({"kind": "NEXT_OPEN", "session": session.isoformat(), "at": nxt.ts.isoformat(),
                    "price": float(nxt.open)})
        found = ending_at(session)
        if found:
            out.append({"kind": "NEXT_PLAN_EXIT", **found})
    return out


def record_marks(store, idea_id: str, marks: list[dict], bar_minutes: int) -> int:
    """Store marks, first write wins (a mark is a closed bar's price and never changes). Returns rows written."""
    if not marks:
        return 0
    ensure_schema(store)
    written, now = 0, _now()
    with store.connect() as conn:
        for mark in marks:
            if mark.get("kind") not in MARK_KINDS or _num(mark.get("price")) is None:
                continue
            written += conn.execute(
                "INSERT OR IGNORE INTO idea_marks (idea_id, kind, mode, session, at, price, bar_minutes, recorded_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (idea_id, mark["kind"], store.mode, mark["session"], mark["at"], float(mark["price"]),
                 int(bar_minutes), now)).rowcount
    return written


def add_process_entry(store, idea_id: str, *, followed_plan: bool | None = None, rule_broken: str | None = None,
                      failure_code: str | None = None, note: str | None = None, mood: str | None = None) -> dict:
    """Append the user's process note for an idea (05 §11.3 Process group). Never edits an earlier entry."""
    if not isinstance(idea_id, str) or not idea_id.strip():
        raise JournalError("idea_id is required")
    if failure_code is not None and failure_code not in FAILURE_CODES:
        raise JournalError(f"failure_code must be one of {', '.join(FAILURE_CODES)} (05 §11.4)")
    if followed_plan is False and not (rule_broken or "").strip():
        raise JournalError("say which rule was broken when the plan was not followed")
    for name, text, limit in (("rule_broken", rule_broken, TAG_MAX * 4), ("note", note, NOTE_MAX), ("mood", mood, TAG_MAX)):
        if text is not None and len(text) > limit:
            raise JournalError(f"{name} is longer than {limit} characters")
    if store.idea(idea_id, events="none") is None:
        raise JournalError(f"unknown idea {idea_id}")
    ensure_schema(store)
    row = (idea_id, store.mode, _now(), None if followed_plan is None else int(bool(followed_plan)),
           (rule_broken or "").strip() or None, failure_code, (note or "").strip() or None, (mood or "").strip() or None)
    with store.connect() as conn:
        entry_id = conn.execute(
            "INSERT INTO idea_process_journal (idea_id, mode, recorded_at, followed_plan, rule_broken, failure_code,"
            " note, mood) VALUES (?,?,?,?,?,?,?,?)", row).lastrowid
    return {"entry_id": entry_id, **_process(dict(zip(
        ("idea_id", "mode", "recorded_at", "followed_plan", "rule_broken", "failure_code", "note", "mood"), row)))}


# ── read side ────────────────────────────────────────────────────────────────────────────────────────────────────

def _process(row: dict) -> dict:
    followed = row.get("followed_plan")
    return {"recorded_at": row.get("recorded_at"), "followed_plan": None if followed is None else bool(followed),
            "rule_broken": row.get("rule_broken"), "failure_code": row.get("failure_code"), "note": row.get("note"),
            "mood": row.get("mood")}


def _minutes(start, end) -> float | None:
    a, b = _parse(start), _parse(end)
    return round((b - a).total_seconds() / 60.0, 1) if a and b else None


def _seconds(start, end) -> float | None:
    a, b = _parse(start), _parse(end)
    return round((b - a).total_seconds(), 1) if a and b else None


_CHUNK = 500


def _select(conn, sql: str, column: str, values: list[str]) -> list[dict]:
    """``sql`` + `` WHERE column IN (...)`` in chunks (SQLite host-parameter limit); rows in chunk order."""
    rows: list[dict] = []
    for start in range(0, len(values), _CHUNK):
        chunk = values[start:start + _CHUNK]
        rows += [dict(r) for r in conn.execute(f"{sql} WHERE {column} IN ({','.join('?' * len(chunk))})", chunk)]
    return rows


def load(store, idea_ids: list[str], event_ids: list[str] | None = None) -> dict[str, dict]:
    """{idea_id: journal} for these ideas: inbox timing / decision / override (inbox rows are keyed by the idea
    event id, so ``event_ids`` - the ideas' event ids - select them by primary key), link (the user's take), the
    first-shown snapshot with its quote, marks and process entries. Ideas with nothing recorded get an empty journal."""
    ids = sorted({i for i in idea_ids if i})
    out: dict[str, dict] = {i: {"cards": [], "link": None, "marks": {}, "process": [], "override": False}
                            for i in ids}
    if not ids:
        return out
    ensure_schema(store)
    with store.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        snaps = {r["event_id"]: r for r in _select(conn, "SELECT * FROM idea_alert_snapshots", "idea_id", ids)}
        cards = []
        if "notification_inbox" in tables:
            found = (_select(conn, "SELECT rowid AS rid, * FROM notification_inbox", "event_id",
                             sorted({e for e in event_ids if e})) if event_ids is not None else
                     _select(conn, "SELECT rowid AS rid, * FROM notification_inbox",
                             "json_extract(payload_json,'$.idea_id')", ids))
            for r in sorted(found, key=lambda row: row["rid"]):
                payload = json.loads(r["payload_json"] or "{}")
                if payload.get("idea_id") not in out:
                    continue
                cards.append({**{k: r.get(k) for k in ("event_id", "received_at", "event_at", "status", "decided_at",
                                                        "decision_note")},
                              "idea_id": payload.get("idea_id"), "event_type": payload.get("event_type")})
        links = (sorted(_select(conn, "SELECT * FROM idea_position_links", "idea_id", ids),
                        key=lambda row: (row["approved_at"] or "", row["link_id"]))
                 if "idea_position_links" in tables else [])
        marks = _select(conn, "SELECT * FROM idea_marks", "idea_id", ids)
        notes = sorted(_select(conn, "SELECT * FROM idea_process_journal", "idea_id", ids), key=lambda r: r["entry_id"])
    for card in cards:
        snap = snaps.get(card["event_id"]) or {}
        note = str(card.get("decision_note") or "")
        override = card["status"] == "APPROVED" and note.startswith("OVERRIDE")
        out[card["idea_id"]]["cards"].append({
            "event_id": card["event_id"], "event_type": card["event_type"], "event_at": card["event_at"],
            "received_at": card["received_at"], "first_shown_at": snap.get("first_shown_at"),
            "shown_after_received_s": _seconds(card["received_at"], snap.get("first_shown_at")),
            "at_alert": ({"idea_price": snap.get("idea_price"), "bid": snap.get("bid"), "ask": snap.get("ask"),
                          "ltp": snap.get("ltp"), "spread_pct": snap.get("spread_pct"),
                          "quote_as_of": snap.get("quote_as_of"), "quote_source": snap.get("quote_source"),
                          "quote_missing_reason": snap.get("quote_missing_reason")} if snap else None),
            "status": card["status"], "acted_at": card["decided_at"],
            "minutes_to_act": _minutes(card["received_at"], card["decided_at"]),
            "override": override, "override_reason": note if override else None})
        out[card["idea_id"]]["override"] = out[card["idea_id"]]["override"] or override
    for link in links:   # the latest link of the idea is its take
        out[link["idea_id"]]["link"] = {"state": link["state"], "approved_at": link["approved_at"],
                                        "entered_at": link["entered_at"], "closed_at": link["closed_at"],
                                        "state_reason": link["state_reason"]}
    for mark in marks:
        out[mark["idea_id"]]["marks"][mark["kind"]] = {"session": mark["session"], "at": mark["at"],
                                                       "price": mark["price"], "bar_minutes": mark["bar_minutes"]}
    for note in notes:
        out[note["idea_id"]]["process"].append(_process(note))
    return out


def taken(journal: dict | None) -> bool | None:
    """True = the user entered (link ENTERED / CLOSED), False = skipped or lapsed, None = no link recorded."""
    state = ((journal or {}).get("link") or {}).get("state")
    if state in TAKEN_LINK_STATES:
        return True
    if state in NOT_TAKEN_LINK_STATES:
        return False
    return None
