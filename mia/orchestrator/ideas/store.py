"""Persistence for idea scans, ideas and immutable idea events (live or replay database)."""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Iterator

from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.messages import render
from orchestrator.ideas.series import IST, Bar
from orchestrator.inbox import HELD_BACKTEST, Inbox

TERMINAL = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}
# T-229 (RC5): an IDEA_EXPIRED followed by a later ACTIVATED / NEW_IDEA of the same idea was stamped at a cut-off that
# had not arrived. Such events stay in the database (append-only evidence) with this void_reason; read models skip them.
PREMATURE_EXPIRY = "premature expiry (RC5)"
LINK_STATES = ("WAITING_ENTRY", "ENTERED", "SKIPPED", "LAPSED", "CLOSED")
_LINKS_SCHEMA = """
CREATE TABLE IF NOT EXISTS idea_position_links (
  link_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, inbox_event_id TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
  segment TEXT NOT NULL, tradingsymbol TEXT, exchange TEXT, instrument_token INTEGER, underlying TEXT,
  session TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('WAITING_ENTRY','ENTERED','SKIPPED','LAPSED','CLOSED')),
  state_reason TEXT, link_basis TEXT CHECK (link_basis IN ('AUTO_SYMBOL','MANUAL') OR link_basis IS NULL),
  position_id TEXT UNIQUE,
  approved_at TEXT NOT NULL, lapse_at TEXT, entered_at TEXT, closed_at TEXT, updated_at TEXT NOT NULL,
  history_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS links_state ON idea_position_links(state, session);
CREATE INDEX IF NOT EXISTS links_idea ON idea_position_links(idea_id);
"""
_log = logging.getLogger(__name__)   # routed to the central Operations collector by market_observability


def _json(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


def idea_payload(idea: Idea) -> dict:
    data = asdict(idea)
    data.pop("events")
    data["silent_events"] = sorted(idea.silent_events)
    return data


class IdeaStore:
    def __init__(self, database_path: Path, mode: str) -> None:
        self.database_path, self.mode = Path(database_path), mode
        self.inbox = Inbox(self.database_path, test=mode == "REPLAY")
        # T-229: () -> (catalogue rows | None, loaded_at | None) from the cached Kite instrument list (never a fetch).
        self.catalogue_source = None

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")   # never rely on initialise order (T-229 adds concurrent writers)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.inbox.initialize()
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS idea_daily_bars (symbol TEXT NOT NULL, session TEXT NOT NULL,
                    open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY (symbol, session));
                CREATE TABLE IF NOT EXISTS idea_scans (scan_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    as_of TEXT NOT NULL, mode TEXT NOT NULL, config_version TEXT, payload_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ideas (idea_id TEXT PRIMARY KEY, mode TEXT NOT NULL, kind TEXT, symbol TEXT,
                    side TEXT, family TEXT, horizon TEXT, status TEXT, opened_session TEXT, entry_at TEXT,
                    updated_at TEXT, payload_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS idea_events (event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL,
                    mode TEXT NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL, price REAL, detail_json TEXT NOT NULL,
                    message TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idea_events_at ON idea_events(at);
                CREATE TABLE IF NOT EXISTS equity_handoffs (idea_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0);
            """)
            conn.executescript(_LINKS_SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(idea_events)")}
            if "void_reason" not in columns:
                conn.execute("ALTER TABLE idea_events ADD COLUMN void_reason TEXT")
            self._void_premature_expiries(conn)
        if self.mode == "LIVE":   # T-229 migration 2 (D4): the pre-today pending backlog lapses by the sweep's rule
            from orchestrator.ideas.monitor import MonitoringConfigError, migrate_backlog
            try:
                migrate_backlog(self)
            except MonitoringConfigError as exc:   # fail closed: nothing lapses on rules that cannot be read
                _log.warning("t229_backlog_lapse_skipped reason=%s", exc)

    def _void_premature_expiries(self, conn: sqlite3.Connection) -> int:
        """T-229 migration 3 (idempotent): void every IDEA_EXPIRED that has an ACTIVATED / NEW_IDEA of the same idea
        recorded after it, and lapse its still-pending inbox row with the same reason. Nothing is deleted."""
        rows = conn.execute("""SELECT e.event_id FROM idea_events e WHERE e.type='IDEA_EXPIRED' AND e.void_reason IS NULL
                               AND EXISTS (SELECT 1 FROM idea_events l WHERE l.idea_id=e.idea_id
                                           AND l.type IN ('ACTIVATED','NEW_IDEA') AND l.rowid > e.rowid)""").fetchall()
        for row in rows:
            conn.execute("UPDATE idea_events SET void_reason=? WHERE event_id=?", (PREMATURE_EXPIRY, row["event_id"]))
            self.inbox.lapse(row["event_id"], PREMATURE_EXPIRY, by="T-229 migration", conn=conn)
        if rows:
            Inbox.mark_migration(conn, "t229_void_premature_expiry", len(rows))
            _log.warning("t229_void_premature_expiry voided=%d", len(rows))
        return len(rows)

    def upsert_daily_bars(self, symbol: str, bars: list[Bar]) -> None:
        with self.connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)",
                             [(symbol, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])

    def daily_bars(self, symbol: str) -> list[Bar]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM idea_daily_bars WHERE symbol=? ORDER BY session", (symbol,)).fetchall()
        return [Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"], r["high"],
                    r["low"], r["close"], r["volume"]) for r in rows]

    def last_daily_session(self, symbol: str) -> date | None:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(session) AS s FROM idea_daily_bars WHERE symbol=?", (symbol,)).fetchone()
        return date.fromisoformat(row["s"]) if row and row["s"] else None

    def save_scan(self, scan: dict) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO idea_scans VALUES (?,?,?,?,?,?)",
                         (scan["scan_id"], scan["created_at"], scan["as_of"], self.mode, scan.get("config_version"),
                          _json(scan)))

    def latest_scan(self) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT payload_json FROM idea_scans ORDER BY created_at DESC LIMIT 1").fetchone()
        return json.loads(row["payload_json"]) if row else None

    def save_ideas(self, ideas: list[Idea], label: str | None = None, screen=None) -> list[dict]:
        """Upsert ideas; append unseen events and route each to the approval inbox. Returns new inbox items.

        ``screen`` (``backtest_gate.Screen``): the T-225 gate routing the caller already used for the notification
        budget; computed here when absent. In shadow it only carries the verdicts (routing unchanged)."""
        created: list[dict] = []
        triggered: list[tuple[dict, object]] = []  # live ideas whose entry triggered now, for AIAD analysis
        test = self.mode == "REPLAY"
        now = datetime.now(timezone.utc).isoformat()
        ideas = self._contract_screen(ideas)
        if screen is None:   # T-225 verdicts (read-only, before the write transaction) and, in enforce, the holds
            screen = self.backtest_screen(ideas)
        gate, holds = screen.verdicts, screen.holds
        with self.connect() as conn:
            for idea in ideas:
                conn.execute("INSERT OR REPLACE INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (idea.idea_id, self.mode, idea.kind, idea.symbol, idea.side, idea.family, idea.horizon,
                              idea.status, idea.opened_session.isoformat(), idea.entry_at.isoformat(), now,
                              _json(idea_payload(idea))))
                known = {r["event_id"] for r in conn.execute("SELECT event_id FROM idea_events WHERE idea_id=?",
                                                             (idea.idea_id,))}
                subject = idea.contract["label"] if idea.contract else idea.symbol
                prefix = f"[{label}] " if test and label else ""
                for event in idea.events:
                    if event.event_id in known:
                        continue
                    message = render(idea, event, test=test)
                    verdict = gate.get(event.event_id)
                    hold = holds.get(event.event_id)   # enforce only: held by the backtest gate
                    detail = {**event.detail, "backtest_gate": verdict} if verdict is not None else event.detail
                    if hold is not None:
                        detail = {**detail, "backtest_hold": hold}
                    conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json,"
                                 " message) VALUES (?,?,?,?,?,?,?,?)",
                                 (event.event_id, idea.idea_id, self.mode, event.type, event.at.isoformat(), event.price,
                                  _json(detail), message))
                    if not idea.notify or event.event_id in idea.silent_events:
                        continue
                    if not test and hold is None:
                        triggered.append((idea_payload(idea), event))
                    category = ("WATCHLIST" if event.type == "WATCHLIST" else
                                "OPTION_IDEA" if idea.kind == "OPTION" else "STOCK_IDEA")
                    note = f" · {idea.annotations[event.event_id]}" if event.event_id in idea.annotations else ""
                    payload = {"idea_id": idea.idea_id, "event_type": event.type, "price": event.price,
                               "detail": event.detail, "mode": "TEST" if test else "ALERT", "kind": idea.kind,
                               "symbol": idea.symbol, "side": idea.side, "contract": idea.contract}
                    if verdict is not None:   # shadow: stored and shown only; status/category/routing unchanged
                        payload["backtest_gate"] = verdict
                    extra = {}
                    if hold is not None:      # enforce: recorded and listed as held, never pending
                        payload["backtest_hold"] = hold
                        extra["status"] = HELD_BACKTEST
                    created.append(self.inbox.accept_in(
                        conn, event_id=event.event_id, source="REPLAY" if test else "IDEAS",
                        category=category,
                        title=f"{prefix}{event.type.replace('_', ' ')} · {subject}{note}", message=message,
                        payload=payload, symbol=idea.symbol, event_at=event.at.isoformat(), **extra))
        if triggered:
            from orchestrator import aiad_validation  # advisory only; never affects the idea or its alert
            for payload, event in triggered:
                aiad_validation.submit_idea(self, payload, event)
        return created

    def _contract_screen(self, ideas: list[Idea]) -> list[Idea]:
        """T-229: never create an idea on an EXPIRED or INVALID_CONTRACT contract. EXPIRED compares the contract
        expiry with the idea's own session (replay of past sessions is unaffected); INVALID_CONTRACT needs today's
        cached Kite list (live only). An idea already stored keeps updating, so its history is never cut short."""
        from orchestrator.contract_validity import NOT_LIVE, contract_check
        candidates = [i for i in ideas if i.contract]
        if not candidates:
            return ideas
        rows = None
        if self.mode == "LIVE" and self.catalogue_source is not None:
            try:
                rows, _ = self.catalogue_source()
            except Exception:
                rows = None
        ids = sorted({i.idea_id for i in candidates})
        stored: set[str] = set()
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                stored |= {r["idea_id"] for r in conn.execute(
                    f"SELECT idea_id FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk)}
        refused: set[str] = set()
        today = datetime.now(IST).date()
        for idea in candidates:
            if idea.idea_id in stored:
                continue
            # the catalogue is today's list, so it only judges ideas of today's session
            day_rows = rows if rows is not None and idea.opened_session == today else None
            check = contract_check(idea.contract, day_rows, idea.opened_session)
            if check and (check["state"] in NOT_LIVE):
                refused.add(idea.idea_id)
                _log.warning("idea_contract_invalid idea_id=%s contract=%s state=%s reason=%s", idea.idea_id,
                             idea.contract.get("tradingsymbol"), check["state"], check["reason"])
        return [i for i in ideas if i.idea_id not in refused]

    # ── T-229 idea <-> position links (user bookkeeping; never an order) ──

    def create_link(self, item: dict, idea: dict | None, approved_at: str, lapse_at: str | None,
                    session: str) -> dict:
        """WAITING_ENTRY link for an approved inbox item. Idempotent per inbox event; an idea that already has an open
        (WAITING_ENTRY / ENTERED) link returns that link, so one idea never waits twice for the same contract."""
        payload = item.get("payload") or {}
        idea_id = payload.get("idea_id")
        contract = (idea or {}).get("contract") or payload.get("contract") or {}
        link_id = sha256(item["event_id"].encode()).hexdigest()[:16]
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE inbox_event_id=?", (item["event_id"],)).fetchone()
            if row is None:
                row = conn.execute("SELECT * FROM idea_position_links WHERE idea_id=? AND state IN"
                                   " ('WAITING_ENTRY','ENTERED') ORDER BY approved_at LIMIT 1", (idea_id,)).fetchone()
            if row is not None:
                return self._link(row)
            history = [{"at": approved_at, "from": None, "to": "WAITING_ENTRY", "basis": None, "by": "person",
                        "note": f"approved inbox item {item['event_id']}"}]
            token = contract.get("instrument_token")
            conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment,"
                         " tradingsymbol, exchange, instrument_token, underlying, session, state, state_reason,"
                         " link_basis, position_id, approved_at, lapse_at, entered_at, closed_at, updated_at,"
                         " history_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (link_id, idea_id, item["event_id"], item["category"], item.get("segment") or "FNO",
                          contract.get("tradingsymbol"), contract.get("exchange") or "NFO",
                          int(token) if token is not None else None,
                          contract.get("underlying") or payload.get("symbol"), session, "WAITING_ENTRY", "approved",
                          None, None, approved_at, lapse_at, None, None, approved_at, _json(history)))
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    def link(self, link_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
        return self._link(row) if row else None

    def links(self, states: tuple[str, ...] | None = None, session: str | None = None,
              idea_ids: list[str] | None = None) -> list[dict]:
        where, params = [], []
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})")
            params += list(states)
        if session:
            where.append("session=?")
            params.append(session)
        if idea_ids is not None:
            if not idea_ids:
                return []
            where.append(f"idea_id IN ({','.join('?' * len(idea_ids))})")
            params += list(idea_ids)
        query = "SELECT * FROM idea_position_links" + (" WHERE " + " AND ".join(where) if where else "")
        with self.connect() as conn:
            return [self._link(r) for r in conn.execute(query + " ORDER BY approved_at, link_id", params).fetchall()]

    def transition_link(self, link_id: str, to: str, *, only_from: tuple[str, ...], reason: str, at: str,
                        basis: str | None = None, position_id: str | None = None, clear_position: bool = False,
                        by: str = "system") -> dict:
        """One audited state change. Raises KeyError (unknown link) or ValueError (wrong state, or the position is
        already linked elsewhere). The history keeps every transition, including the position an unlink removed."""
        if to not in LINK_STATES:
            raise ValueError(f"Unknown link state {to}")
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone()
            if row is None:
                raise KeyError(link_id)
            if row["state"] not in only_from:
                raise ValueError(f"Link is {row['state']}")
            if position_id is not None:
                other = conn.execute("SELECT link_id FROM idea_position_links WHERE position_id=? AND link_id<>?",
                                     (position_id, link_id)).fetchone()
                if other is not None:
                    raise ValueError("That position is already linked to another idea")
            history = json.loads(row["history_json"] or "[]")
            history.append({"at": at, "from": row["state"], "to": to, "basis": basis, "note": reason[:300], "by": by,
                            "position_id": position_id if position_id is not None else row["position_id"]})
            keep = None if clear_position else (position_id if position_id is not None else row["position_id"])
            conn.execute("UPDATE idea_position_links SET state=?, state_reason=?, link_basis=?, position_id=?,"
                         " entered_at=?, closed_at=?, updated_at=?, history_json=? WHERE link_id=?",
                         (to, reason[:300], None if clear_position else (basis or row["link_basis"]), keep,
                          at if to == "ENTERED" else (None if clear_position else row["entered_at"]),
                          at if to in ("CLOSED", "SKIPPED", "LAPSED") else row["closed_at"], at, _json(history),
                          link_id))
            return self._link(conn.execute("SELECT * FROM idea_position_links WHERE link_id=?", (link_id,)).fetchone())

    @staticmethod
    def _link(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["history"] = json.loads(item.pop("history_json") or "[]")
        # positions a person unlinked from this idea are never auto-linked to it again
        item["unlinked_positions"] = sorted({h["position_id"] for h in item["history"]
                                             if h.get("from") == "ENTERED" and h.get("to") == "WAITING_ENTRY"
                                             and h.get("position_id")})
        return item

    def backtest_screen(self, ideas: list[Idea]):
        """T-225: the gate's verdicts for the new entry events and, only when risk.yaml backtest_gate.mode is
        enforce, which new events are held (``backtest_gate.holds_for``). Read-only. In off / shadow the holds are
        empty, so saving and routing are exactly the Batch 2 path."""
        from orchestrator.ideas import backtest_gate
        verdicts = self._backtest_verdicts(ideas)
        try:
            settings = backtest_gate.load_settings()
        except Exception:
            settings = None
        if settings is None or not backtest_gate.enforce_mode(settings):
            return backtest_gate.Screen(False, verdicts)
        known, stored = self._stored_gate(ideas)
        holds, held = backtest_gate.holds_for(ideas, verdicts, stored, known, set(settings["entry_events"]))
        return backtest_gate.Screen(True, verdicts, holds, held)

    def _stored_gate(self, ideas: list[Idea]) -> tuple[set[str], dict[str, dict]]:
        """Saved event ids of these ideas and the verdicts frozen into their detail. A read failure returns nothing
        saved, so every entry event counts as new: its verdict (or EVALUATION_ERROR) then decides, never a pass."""
        known: set[str] = set()
        stored: dict[str, dict] = {}
        try:
            ids = sorted({i.idea_id for i in ideas})
            with self.connect() as conn:
                for start in range(0, len(ids), 500):
                    chunk = ids[start:start + 500]
                    for row in conn.execute("SELECT event_id, detail_json FROM idea_events WHERE idea_id IN "
                                            f"({','.join('?' * len(chunk))})", chunk):
                        known.add(row["event_id"])
                        gate = json.loads(row["detail_json"]).get("backtest_gate")
                        if isinstance(gate, dict):
                            stored[row["event_id"]] = gate
        except Exception:
            import logging
            logging.getLogger(__name__).warning("backtest_gate_stored_read_failed", exc_info=True)
            return set(), {}
        return known, stored

    def _backtest_verdicts(self, ideas: list[Idea]) -> dict[str, dict]:
        """T-225 Batch 2: backtest gate verdicts of the not-yet-stored entry events, computed once and frozen at
        accept time (``orchestrator.ideas.backtest_gate``). Read-only; any failure records no verdict and never
        changes what is saved or routed."""
        try:
            if not ideas:
                return {}
            ids = sorted({i.idea_id for i in ideas})
            known: set[str] = set()
            with self.connect() as conn:
                for start in range(0, len(ids), 500):
                    chunk = ids[start:start + 500]
                    known |= {r["event_id"] for r in conn.execute(
                        f"SELECT event_id FROM idea_events WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk)}
            new = [(idea, event) for idea in ideas for event in idea.events if event.event_id not in known]
            if not new:
                return {}
            from orchestrator.ideas import backtest_gate
            verdicts = backtest_gate.verdicts_for(self, new)
            events = {event.event_id: (idea, event) for idea, event in new}
            for event_id, verdict in list(verdicts.items()):
                try:
                    _json(verdict)   # the inbox payload is strict JSON (allow_nan=False)
                except (TypeError, ValueError):
                    idea, event = events[event_id]
                    verdicts[event_id] = backtest_gate.error_verdict(
                        backtest_gate._idea_dict(idea), backtest_gate._event_dict(event), "verdict not serialisable",
                        verdict.get("mode") if isinstance(verdict, dict) else None)
            return verdicts
        except Exception:  # the gate must never break saving or routing ideas
            import logging
            logging.getLogger(__name__).warning("backtest_gate_skipped", exc_info=True)
            return {}

    def ideas(self, status: str | None = None, limit: int = 200, session: str | None = None,
              include_void: bool = False) -> list[dict]:
        """Newest first; `session` (IST trading date, YYYY-MM-DD) selects ideas opened on that day. Voided events
        (T-229) are skipped unless ``include_void`` (audit), which marks them with their void_reason."""
        where, params = [], []
        if status:
            where.append("status=?")
            params.append(status)
        if session:
            where.append("opened_session=?")
            params.append(session)
        query = "SELECT payload_json FROM ideas" + (" WHERE " + " AND ".join(where) if where else "") + \
            " ORDER BY entry_at DESC LIMIT ?"
        with self.connect() as conn:
            rows = conn.execute(query, (*params, limit)).fetchall()
            ideas = [json.loads(r["payload_json"]) for r in rows]
            # SELECT-only readers (replay_lab tools) may open a database that was never migrated
            voidable = "void_reason" in {c["name"] for c in conn.execute("PRAGMA table_info(idea_events)")}
            for idea in ideas:
                rows = conn.execute("SELECT * FROM idea_events WHERE idea_id=?"
                                    + ("" if include_void or not voidable else " AND void_reason IS NULL")
                                    + " ORDER BY at, rowid", (idea["idea_id"],)).fetchall()
                idea["events"] = [{"event_id": e["event_id"], "type": e["type"], "at": e["at"], "price": e["price"],
                                   "detail": json.loads(e["detail_json"]), "message": e["message"],
                                   **({"void_reason": e["void_reason"]} if voidable and e["void_reason"] else {})}
                                  for e in rows]
        return ideas

    def ideas_by_id(self, idea_ids) -> dict[str, dict]:
        """{idea_id: idea} with non-voided events, for the T-229 lapse sweep and monitor (no session scan)."""
        ids = sorted({i for i in idea_ids if i})
        found: dict[str, dict] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                for row in conn.execute(f"SELECT payload_json FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})",
                                        chunk):
                    idea = json.loads(row["payload_json"])
                    found[idea["idea_id"]] = idea
                for idea_id in chunk:
                    if idea_id in found:
                        found[idea_id]["events"] = []
                for e in conn.execute(f"SELECT event_id, idea_id, type, at, price FROM idea_events WHERE idea_id IN"
                                      f" ({','.join('?' * len(chunk))}) AND void_reason IS NULL ORDER BY at, rowid",
                                      chunk):
                    if e["idea_id"] in found:
                        found[e["idea_id"]]["events"].append({"event_id": e["event_id"], "type": e["type"],
                                                              "at": e["at"], "price": e["price"]})
        return found

    def save_equity_handoff(self, idea_id: str, payload: dict) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO equity_handoffs(idea_id, payload_json) VALUES (?,?)",
                         (idea_id, _json(payload)))

    def pending_equity_handoffs(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT payload_json FROM equity_handoffs WHERE delivered=0 LIMIT 20").fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def accept_equity_handoff(self, idea_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE equity_handoffs SET delivered=1 WHERE idea_id=?", (idea_id,))

    def clear_replay(self, families: set[str], categories: set[str] = frozenset()) -> None:
        """Remove one replay's ideas (by family) with their events and inbox items; other replays are kept."""
        if self.mode != "REPLAY":
            raise ValueError("Only the replay database can be cleared")
        marks = ",".join("?" * len(families))
        ids = f"SELECT idea_id FROM ideas WHERE family IN ({marks})"
        with self.connect() as conn:
            conn.execute(f"DELETE FROM notification_inbox WHERE event_id IN "
                         f"(SELECT event_id FROM idea_events WHERE idea_id IN ({ids}))", tuple(families))
            conn.execute(f"DELETE FROM idea_events WHERE idea_id IN ({ids})", tuple(families))
            conn.execute(f"DELETE FROM ideas WHERE family IN ({marks})", tuple(families))
            for category in categories:
                conn.execute("DELETE FROM notification_inbox WHERE category = ?", (category,))
