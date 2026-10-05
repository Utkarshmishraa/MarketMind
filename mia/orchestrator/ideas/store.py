"""Persistence for idea scans, ideas and immutable idea events (live or replay database)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator

from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.messages import render
from orchestrator.ideas.series import IST, Bar
from orchestrator.inbox import HELD_BACKTEST, Inbox

TERMINAL = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"}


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

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 30000")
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
                    conn.execute("INSERT INTO idea_events VALUES (?,?,?,?,?,?,?,?)",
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

    def ideas(self, status: str | None = None, limit: int = 200, session: str | None = None) -> list[dict]:
        """Newest first; `session` (IST trading date, YYYY-MM-DD) selects ideas opened on that day."""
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
            for idea in ideas:
                idea["events"] = [{"event_id": e["event_id"], "type": e["type"], "at": e["at"], "price": e["price"],
                                   "detail": json.loads(e["detail_json"]), "message": e["message"]}
                                  for e in conn.execute("SELECT * FROM idea_events WHERE idea_id=? ORDER BY at, rowid",
                                                        (idea["idea_id"],))]
        return ideas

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
