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
* ``idea_card_verdicts`` (T-1579) - one row per entry card, first write wins: when the worker pass first saw the card
  pending, held or refused, the live quote it was judged on (bid / ask / LTP / spread / day volume / open interest, its
  as-of time and age) and the risk gate's verdict with each check (status, value, limit, unit), plus the approval state
  (OK / OVERRIDE / REFUSED) and its reasons. Bounded: at most CHECKS_MAX checks and REASONS_MAX reasons per row, every
  text cut to TEXT_MAX characters. The approvals study (local-data/perf/approvals-2026-10-24.md) could not count these
  before: they were computed on read and lost.
* ``idea_process_journal`` - append-only notes by the user per idea (05 §11.3 "Process" group): followed the plan,
  which rule was broken, failure reason from the FIXED vocabulary of 05 §11.4, free-text note, optional mood tag.

Read side (``session_journal``) joins these with what the inbox and the idea-position links already store: inbox
``received_at`` (core put the card up), ``decided_at`` / status (approve / reject = ``acted_at``), an approval whose note
starts with ``OVERRIDE`` (the written override reason, risk.yaml idea_gate.min_override_chars) and the link state
(ENTERED / SKIPPED / LAPSED, the user's own take).
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, time, timedelta, timezone

from shared.session import IST
from ideas import clock as clk, memory_policy
from ideas.inbox import IDEA_ID_EXPR

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
SCHEMA = "idea_journal/1"
# 05 §11.4 (trading-domain review, 5 Oct 2026): failure reasons as a fixed vocabulary so they can be counted.
FAILURE_CODES = ("NO_FOLLOW_THROUGH", "REVERSED_AFTER_T1", "STOPPED_THEN_WORKED", "IV_CRUSH", "THETA_TIME_OUT",
                 "SPREAD_SLIPPAGE", "AGAINST_REGIME", "EVENT", "OVERSIZED_LIMIT_EXIT", "LATE_ENTRY_CHASE", "DATA_GAP")
MARK_KINDS = ("PLAN_EXIT", "NEXT_OPEN", "NEXT_PLAN_EXIT")
TAKEN_LINK_STATES = ("ENTERED", "CLOSED")
NOT_TAKEN_LINK_STATES = ("SKIPPED", "LAPSED")
NOTE_MAX, TAG_MAX = 500, 32
CHECKS_MAX, REASONS_MAX, TEXT_MAX = 40, 10, 300   # T-1579: the bounds of one idea_card_verdicts row
VERDICT_STATUSES = ("PENDING_APPROVAL", "HELD_BACKTEST")   # T-1579: the queue states a card is judged in
VERDICTS_PER_PASS = 50
_ready: set[str] = set()
# (database, event_id) already snapshotted by this process: no repeat writes (a forgotten key costs one INSERT OR IGNORE)
_shown: dict[tuple[str, str], bool] = memory_policy.BoundedDict(memory_policy.SEEN_KEYS_MAX)   # T-3062
_lock = threading.Lock()


class JournalError(ValueError):
    """A process-journal entry that does not fit the fixed vocabulary or limits (HTTP 422 at the API)."""


def _now() -> str:
    return clk.now().isoformat()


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
        from ideas.ideas.persistence_migrations import ensure_persistence_schema
        ensure_persistence_schema(store.database_path)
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
    shown_at = (now or clk.now()).astimezone(timezone.utc).isoformat()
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
    _shown[key] = True
    return cursor.rowcount == 1


def record_near_miss(store, symbol: str, trace: dict, at: datetime, session: date) -> bool:
    """T-2040: one index staged side's watch-rule trace (staged.watch_near_miss) of a live pass, appended to
    ``index_near_misses`` only when the condition that holds the side back changed since the last row of that session,
    symbol and side (or the setup formed: blocked_by None), so a session keeps the sequence of what blocked each pass,
    a few rows per side. True when a row was written. Recording only: no decision reads it."""
    side = trace.get("side")
    if side not in ("CE", "PE"):
        return False
    ensure_schema(store)
    blocked = trace.get("blocked_by")
    with store.connect() as conn:
        last = conn.execute("SELECT blocked_by FROM index_near_misses WHERE mode = ? AND session = ? AND symbol = ?"
                            " AND side = ? ORDER BY id DESC LIMIT 1",
                            (store.mode, session.isoformat(), symbol, side)).fetchone()
        if last is not None and last[0] == blocked:
            return False
        conn.execute("INSERT INTO index_near_misses (mode, session, symbol, side, at, blocked_by, trace_json)"
                     " VALUES (?,?,?,?,?,?,?)",
                     (store.mode, session.isoformat(), symbol, side, at.isoformat(), blocked,
                      json.dumps(trace, sort_keys=True, default=str)))
    return True


def near_misses(store, session: date) -> list[dict]:
    """T-2040: the session's near-miss rows, oldest first (read only; [] before the first one)."""
    ensure_schema(store)
    with store.connect() as conn:
        rows = conn.execute("SELECT symbol, side, at, blocked_by, trace_json FROM index_near_misses WHERE mode = ? AND"
                            " session = ? ORDER BY id", (store.mode, session.isoformat())).fetchall()
    return [{"symbol": r[0], "side": r[1], "at": r[2], "blocked_by": r[3], "trace": json.loads(r[4])} for r in rows]


def _text(value) -> str | None:
    return None if value is None else str(value)[:TEXT_MAX]


def _plain(value):
    """A check value / limit as stored: a number, a short text, or None (never an object of unknown size)."""
    if value is None or isinstance(value, bool):
        return value
    number = _num(value)
    return number if number is not None else _text(value)


def _age_s(as_of, at: datetime) -> float | None:
    moment = _parse(as_of)
    return None if moment is None else round((at - moment).total_seconds(), 1)


def quote_missing_reason(quote: dict | None, at: datetime) -> str | None:
    """Why the card's quote is not a usable live quote, or (T-2696: 5 of 2 Nov's 60 decision moments had no quote time
    and no reason) why its quote time is unknown. None only for an OK / THIN quote that carries its own time."""
    q = quote or {}
    if quote is None:
        return "no live quote fetched for this card"
    if q.get("verdict") not in ("OK", "THIN"):
        return _text(f"live quote verdict {q.get('verdict')}: " + "; ".join(str(r) for r in q.get("reasons") or []))
    if _age_s(q.get("as_of"), at) is None:
        return _text(f"the {q.get('source') or 'live'} quote carried no quote time")
    return None


def verdict_row(item: dict, at: datetime) -> dict:
    """T-1579: the idea_card_verdicts columns of one annotated card (item["liquidity"], item["risk_gate"],
    item["approval"], as router.annotate_gate leaves them). Missing parts stay None, never invented."""
    payload = item.get("payload") or {}
    quote = item.get("liquidity") if isinstance(item.get("liquidity"), dict) else None
    gate = item.get("risk_gate") if isinstance(item.get("risk_gate"), dict) else {}
    approval = item.get("approval") if isinstance(item.get("approval"), dict) else {}
    checks = [{"name": _text(c.get("name")), "status": _text(c.get("status")), "value": _plain(c.get("value")),
               "limit": _plain(c.get("limit")), "unit": _text(c.get("unit") or "")}
              for c in (gate.get("checks") or [])[:CHECKS_MAX] if isinstance(c, dict)]
    reasons = [_text(r) for r in [*(approval.get("never") or []), *(approval.get("override") or [])][:REASONS_MAX]]
    q = quote or {}
    return {"event_id": item.get("event_id"), "idea_id": payload.get("idea_id"), "session": _ist_day(item.get("event_at")),
            "event_type": payload.get("event_type"), "inbox_status": item.get("status"),
            "received_at": item.get("received_at"), "recorded_at": at.astimezone(timezone.utc).isoformat(),
            "quote_verdict": q.get("verdict"), "bid": _num(q.get("bid")), "ask": _num(q.get("ask")),
            "ltp": _num(q.get("ltp")), "spread_pct": _num(q.get("spread_pct")), "volume_lots": _num(q.get("volume_lots")),
            "oi_lots": _num(q.get("oi_lots")), "quote_as_of": q.get("as_of"), "quote_age_s": _age_s(q.get("as_of"), at),
            "quote_source": _text(q.get("source")),
            "quote_missing_reason": quote_missing_reason(quote, at),
            "risk_verdict": gate.get("verdict"), "risk_checks_json": json.dumps(checks, separators=(",", ":")),
            "approval_state": approval.get("state"), "approval_reasons_json": json.dumps(reasons, separators=(",", ":"))}


VERDICT_COLUMNS = ("event_id", "idea_id", "mode", "session", "event_type", "inbox_status", "received_at", "recorded_at",
                   "quote_verdict", "bid", "ask", "ltp", "spread_pct", "volume_lots", "oi_lots", "quote_as_of",
                   "quote_age_s", "quote_source", "quote_missing_reason", "risk_verdict", "risk_checks_json",
                   "approval_state", "approval_reasons_json")


def record_card_verdict(store, item: dict, at: datetime | None = None) -> bool:
    """T-1579: store one card's quote and gate verdict, first write wins. True when a row was written. Recording only."""
    row = verdict_row(item, at or clk.now())
    if not row["event_id"] or not row["idea_id"]:
        return False
    ensure_schema(store)
    row["mode"] = store.mode
    with store.connect() as conn:
        return conn.execute(f"INSERT OR IGNORE INTO idea_card_verdicts ({','.join(VERDICT_COLUMNS)}) VALUES "
                            f"({','.join('?' * len(VERDICT_COLUMNS))})", [row[c] for c in VERDICT_COLUMNS]).rowcount == 1


# T-1579: the annotation the Desk and the approve route use (router.annotate_gate, registered by build_router), so the
# recorded verdict is the one the card showed; never a second gate. None until a router is built (then nothing is recorded).
_annotator: dict = {"fn": None}


def set_card_annotator(fn) -> None:
    _annotator["fn"] = fn


def card_annotator():
    """The registered card annotation (None until a router is built). T-3658: the worker pass annotates lane rows."""
    return _annotator["fn"]


async def record_new_card_verdicts(store, now: datetime | None = None, limit: int = VERDICTS_PER_PASS) -> int:
    """T-1579 (worker pass only, never a GET; early_exit.run_once): the entry cards of today that are pending or held
    and have no idea_card_verdicts row get one, judged as the Desk judges them (the registered annotation: live quote,
    risk gate, approval; since T-1605 that annotation quotes held option cards too, so the row stores exactly the quote
    the card showed and no second quote is read here, T-1629). At most ``limit`` cards per pass, oldest first. Returns
    rows written; never raises into the pass."""
    import asyncio
    annotate = _annotator["fn"]
    if annotate is None:
        return 0
    from ideas.ideas import monitor
    at = now or clk.now()
    try:
        cfg = await asyncio.to_thread(monitor.load_monitoring)
        notices = monitor._notice_events()
        today = at.astimezone(IST).date().isoformat()

        def candidates() -> list[dict]:
            ensure_schema(store)
            rows = store.inbox.select(statuses=list(VERDICT_STATUSES), categories=cfg["queue_categories"], limit=5000)
            rows = [r for r in rows if (r.get("payload") or {}).get("idea_id") and _ist_day(r.get("event_at")) == today
                    and monitor.queue_kind(r, cfg) == "entry" and monitor._event_type(r) not in notices]
            if not rows:
                return []
            with store.connect() as conn:
                done = {r["event_id"] for r in _select(conn, "SELECT event_id FROM idea_card_verdicts", "event_id",
                                                        [r["event_id"] for r in rows])}
            return [dict(r) for r in rows if r["event_id"] not in done][:limit]
        items = await asyncio.to_thread(candidates)
        if not items:
            return 0
        await annotate(items)
        written = 0
        for item in items:
            written += bool(await asyncio.to_thread(record_card_verdict, store, item, at))
        return written
    except Exception:  # noqa: BLE001 - recording only; retried on the next pass (first write wins)
        _log.warning("card_verdicts_failed", exc_info=True)
        return 0


# Owner 10 Nov 2026 (System > Daily reliability: idea cards recorded p50 21 s, p95 128 s after their trigger candle closed;
# the options lane's target is 10 s). Root cause: the card record rode on the early-exit worker's pass (every 30 s, AFTER
# a full positions monitor build with its quote reads, single-flight, so a slow build skipped passes), so a new card
# waited for the next pass and then for the positions work ahead of it. It is now its own small loop, woken at once by
# the ideas service's own change hint for a new card (events: new_idea / inbox_changed), with an idle pass as a safety net.
CARD_WAKE_TYPES = frozenset({"new_idea", "inbox_changed"})
CARD_IDLE_SECONDS = 30.0   # the safety-net pass when no hint arrives (a missed hint costs at most this)


class CardRecorder:
    """The card-verdict loop: one ``record_new_card_verdicts`` pass per wake (a change hint) or per idle period."""

    def __init__(self, store, *, record=None, clock=None, idle_seconds: float = CARD_IDLE_SECONDS, beat=None):
        self.store = store
        self.record = record or record_new_card_verdicts
        self.clock = clock or clk.now
        self.idle = idle_seconds
        self.beat = beat or (lambda: None)
        self.passes = 0
        self._wake = None
        self._loop = None

    def attach(self, bus, loop) -> None:
        import asyncio
        self._loop, self._wake = loop, asyncio.Event()
        if bus is not None:
            bus.add_listener(self.on_change)

    def on_change(self, body: dict) -> None:
        """The bus's in-process hook (the writer's thread): a new card wakes the loop."""
        if self._loop is not None and isinstance(body, dict) and body.get("type") in CARD_WAKE_TYPES:
            self._loop.call_soon_threadsafe(self._wake.set)

    async def once(self) -> int:
        self.passes += 1
        if getattr(self.store, "mode", "LIVE") != "LIVE":
            return 0
        return await self.record(self.store, self.clock())

    async def run(self) -> None:
        import asyncio
        if self._wake is None:
            self.attach(None, asyncio.get_running_loop())
        while True:
            self.beat()
            try:
                await asyncio.wait_for(self._wake.wait(), self.idle)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            await self.once()


def _verdict_view(row: dict | None) -> dict | None:
    """T-1579: the stored verdict row as the review reads it."""
    if not row:
        return None
    out = {k: row.get(k) for k in VERDICT_COLUMNS if k not in ("event_id", "idea_id", "mode", "risk_checks_json",
                                                                 "approval_reasons_json")}
    out["risk_checks"] = json.loads(row.get("risk_checks_json") or "[]")
    out["approval_reasons"] = json.loads(row.get("approval_reasons_json") or "[]")
    return out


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
    limits = process_vocabulary()["limits"]
    for name, text in (("rule_broken", rule_broken), ("note", note), ("mood", mood)):
        limit = limits[name]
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


def process_vocabulary() -> dict:
    """T-1657: what a process note may hold (the form reads this, never a copy): the fixed 05 §11.4 failure codes and
    the text limits add_process_entry enforces."""
    return {"failure_codes": list(FAILURE_CODES),
            "limits": {"rule_broken": TAG_MAX * 4, "note": NOTE_MAX, "mood": TAG_MAX},
            "rule_needed_when_not_followed": True}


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
        verdicts = {r["event_id"]: r for r in _select(conn, "SELECT * FROM idea_card_verdicts", "idea_id", ids)}
        cards = []
        if "notification_inbox" in tables:
            found = (_select(conn, "SELECT rowid AS rid, * FROM notification_inbox", "event_id",
                             sorted({e for e in event_ids if e})) if event_ids is not None else
                     # T-2130: the inbox's indexed idea expression (inbox_idea), not a scan decoding every payload
                     _select(conn, "SELECT rowid AS rid, * FROM notification_inbox", IDEA_ID_EXPR, ids))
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
                          "quote_missing_reason": snap.get("quote_missing_reason"),
                          "quote_verdict": snap.get("quote_verdict")} if snap else None),   # T-1594 Day review
            "at_queue": _verdict_view(verdicts.get(card["event_id"])),   # T-1579: quote + gate verdict when queued
            "status": card["status"], "acted_at": card["decided_at"],
            "minutes_to_act": _minutes(card["received_at"], card["decided_at"]),
            "override": override, "override_reason": note if override else None})
        out[card["idea_id"]]["override"] = out[card["idea_id"]]["override"] or override
    for link in links:   # the latest link of the idea is its take
        # T-1587: + the Tracker position id and the link basis (AUTO_ALERT = bought in Kite without approving), the
        # join keys the paper ledger and the alert review need; without them a recorded link could not reach a trade
        out[link["idea_id"]]["link"] = {"state": link["state"], "approved_at": link["approved_at"],
                                        "entered_at": link["entered_at"], "closed_at": link["closed_at"],
                                        "state_reason": link["state_reason"], "position_id": link.get("position_id"),
                                        "link_basis": link.get("link_basis")}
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
