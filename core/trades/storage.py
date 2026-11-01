from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from shared.session import IST
from shared.observability.sqlite_pool import pooled_connection


def _utc_iso(dt: datetime | None = None) -> str:
    t = dt or datetime.now(timezone.utc)
    return t.astimezone(timezone.utc).isoformat()


def _utc_day_where(day: str) -> tuple[str, tuple[str, str, str]] | None:
    """T-2130: ``date(created_at) = day`` (the UTC date of the stored ISO time) with a range on the raw text in front,
    so idx_pt_created serves it instead of a scan (a function on the column hides it from the index). A stored time's
    own date is at most one day from its UTC date (offsets stay under 24 h), so [day - 1, day + 2) holds every match
    and date() keeps the answer exactly as before. None: ``day`` is not a date (the old filter matched nothing)."""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return None
    if d.isoformat() != day:   # e.g. '20261029': date() never returns that spelling, so nothing matched
        return None
    lo, hi = (date.fromordinal(d.toordinal() + k).isoformat() for k in (-1, 2))
    return "created_at >= ? AND created_at < ? AND date(created_at) = ?", (lo, hi, d.isoformat())


def _parse_time(value: str) -> datetime:
    """ISO timestamps as stored by pydantic ("...Z") on Python 3.10, whose fromisoformat rejects "Z"."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


class TradeRepository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        # T-565: one long-lived connection per database per thread (WAL kept alive, synchronous=NORMAL); commit on
        # success, rollback on error, as before. foreign_keys stays OFF here as it always was for the tracker.
        with pooled_connection(self.database_path, busy_ms=30000, foreign_keys=False) as conn:
            yield conn

    def initialize(self) -> None:
        # T-977 (ADR-16): numbered migrations first (backup before the first pending one; a brand-new file has nothing
        # to back up, so this runs before the legacy CREATE TABLE IF NOT EXISTS block below).
        from shared.observability.sqlite_migrations import migrate
        from trades.migrations import MIGRATIONS
        migrate(self.database_path, MIGRATIONS, foreign_keys=False)
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS paper_trades (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    instrument TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    state TEXT NOT NULL,
                    entry_price REAL,
                    exit_price REAL,
                    pnl_points REAL,
                    lot_size INTEGER NOT NULL DEFAULT 25,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tracked_setups (
                    trade_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    state TEXT NOT NULL, last_observed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS lifecycle_events (
                    event_id TEXT PRIMARY KEY, trade_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notification_outbox (
                    event_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_pt_created
                    ON paper_trades(created_at DESC);
                -- T-2125: a setup's events (risk-limit pass, record_event) scanned every lifecycle event
                CREATE INDEX IF NOT EXISTS idx_lifecycle_trade ON lifecycle_events(trade_id);
                CREATE TABLE IF NOT EXISTS equity_setups (
                    idea_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    state TEXT NOT NULL,
                    instrument_token INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    last_observed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS daily_summaries (
                    trade_date TEXT PRIMARY KEY,
                    instrument TEXT NOT NULL,
                    total_trades INTEGER NOT NULL DEFAULT 0,
                    winning_trades INTEGER NOT NULL DEFAULT 0,
                    total_pnl_points REAL NOT NULL DEFAULT 0,
                    decision_counts_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                """
            )
            # T-2134 (data migration, once per row): the equity idea contract has no `mode` any more (retired trading
            # mode, T-2122); a setup stored with its old "ALERT" label would fail the contract's extra="forbid".
            conn.execute("UPDATE equity_setups SET payload=json_remove(payload, '$.mode') "
                         "WHERE json_extract(payload, '$.mode') IS NOT NULL")
            # T-222 (F-05-5): delivery attempts and a final outcome per outbox row (added in place on old DBs).
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(notification_outbox)")}
            for name, ddl in (("attempts", "INTEGER NOT NULL DEFAULT 0"), ("outcome", "TEXT"),
                              ("last_error", "TEXT"), ("last_attempt_at", "TEXT")):
                if name not in columns:
                    conn.execute(f"ALTER TABLE notification_outbox ADD COLUMN {name} {ddl}")
            # T-2125: pending_notifications (every delivery pass) scanned the whole outbox once nothing was pending
            conn.execute("CREATE INDEX IF NOT EXISTS idx_outbox_pending ON notification_outbox(delivered, outcome)")

    def accept_equity_idea(self, idea: "EquityIdea") -> bool:
        """Idempotent insert; returns True when first accepted, False if already known."""
        payload = idea.model_dump_json()
        with self.connect() as conn:
            row = conn.execute("SELECT payload FROM equity_setups WHERE idea_id=?", (idea.idea_id,)).fetchone()
            if row:
                return False
            conn.execute(
                "INSERT INTO equity_setups(idea_id,symbol,side,state,instrument_token,payload) VALUES (?,?,?,?,?,?)",
                (idea.idea_id, idea.symbol, idea.side, "ACTIVE", idea.instrument_token, payload))
        return True

    def tracked_equity_setups(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM equity_setups ORDER BY idea_id").fetchall()
        return [{**dict(row), "setup": json.loads(row["payload"])} for row in rows]

    def observe_equity(self, idea_id: str, price: float, event_id: str, now: datetime,
                       observed_at: datetime | None = None) -> dict | None:
        """Apply a price observation to an equity setup; emit state-change events.

        T-222 (F-05-4): `last_observed_at` is the quote's own timestamp (as for options), not the poll time, so a
        later quote is compared with the previous quote. `observed_at` defaults to `now` for older callers."""
        observed_at = observed_at or now
        if observed_at.tzinfo is None:
            raise ValueError("Quote timestamp requires timezone")
        from trades.lifecycle import equity_transition
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM equity_setups WHERE idea_id=?", (idea_id,)).fetchone()
            if not row:
                raise KeyError(idea_id)
            full_event_id = f"{idea_id}:{event_id}"
            old = conn.execute("SELECT payload FROM lifecycle_events WHERE event_id=?",
                               (full_event_id,)).fetchone()
            if old:
                return json.loads(old["payload"])
            if row["last_observed_at"] and observed_at <= _parse_time(row["last_observed_at"]):
                return None
            setup = json.loads(row["payload"])
            state = equity_transition(setup, row["state"], price)
            event = {"event_id": full_event_id, "idea_id": idea_id, "event_type": state,
                     "previous_state": row["state"], "event_timestamp": now.isoformat(),
                     "symbol": setup["symbol"], "side": setup["side"],
                     "instrument": setup["symbol"], "underlying": setup["symbol"],
                     "price": price, "observed_at": observed_at.isoformat(), "changed": state != row["state"],
                     "setup": setup, "kind": "EQUITY"}
            conn.execute("INSERT INTO lifecycle_events VALUES (?,?,?)",
                         (full_event_id, idea_id, _json(event)))
            if event["changed"]:
                conn.execute("INSERT INTO notification_outbox(event_id,payload) VALUES (?,?)",
                             (full_event_id, _json(event)))
            conn.execute("UPDATE equity_setups SET state=?,last_observed_at=? WHERE idea_id=?",
                         (state, observed_at.isoformat(), idea_id))
        return event

    def equity_monitoring_state(self, idea_id: str, state: str, now: datetime, reason: str) -> None:
        if state not in {"DATA_DEGRADED"}:
            raise ValueError("Unsupported equity monitor-only transition")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM equity_setups WHERE idea_id=?", (idea_id,)).fetchone()
            terminal = {"TARGET_HIT", "STOP_HIT", "CLOSED", "EXPIRED"}
            if not row or row["state"] in terminal or row["state"] == state:
                return
            setup = json.loads(row["payload"])
            event = {"event_id": f"{idea_id}:{state}:{now.isoformat()}", "idea_id": idea_id,
                     "event_type": state, "event_timestamp": now.isoformat(),
                     "symbol": setup["symbol"], "instrument": setup["symbol"], "changed": True,
                     "reason": reason, "price_available": False, "kind": "EQUITY"}
            conn.execute("INSERT INTO lifecycle_events VALUES(?,?,?)",
                         (event["event_id"], idea_id, _json(event)))
            conn.execute("INSERT INTO notification_outbox(event_id,payload) VALUES(?,?)",
                         (event["event_id"], _json(event)))
            conn.execute("UPDATE equity_setups SET state=? WHERE idea_id=?", (state, idea_id))

    def expire_equity(self, idea_id: str, now: datetime, reason: str) -> bool:
        """T-374 (M-005): an equity setup that outlived its horizon stops being polled (state EXPIRED, terminal). One
        lifecycle event is kept as evidence; no notification (an expiry is not a trade event)."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM equity_setups WHERE idea_id=?", (idea_id,)).fetchone()
            if not row or row["state"] in {"TARGET_HIT", "STOP_HIT", "CLOSED", "EXPIRED"}:
                return False
            setup = json.loads(row["payload"])
            event = {"event_id": f"{idea_id}:EXPIRED", "idea_id": idea_id, "event_type": "EXPIRED",
                     "previous_state": row["state"], "event_timestamp": now.isoformat(),
                     "symbol": setup["symbol"], "instrument": setup["symbol"], "changed": True, "reason": reason,
                     "price_available": False, "kind": "EQUITY"}
            conn.execute("INSERT OR IGNORE INTO lifecycle_events VALUES(?,?,?)", (event["event_id"], idea_id, _json(event)))
            conn.execute("UPDATE equity_setups SET state='EXPIRED' WHERE idea_id=?", (idea_id,))
        return True

    def accept_setup(self, setup):
        payload = setup.model_dump_json()
        with self.connect() as conn:
            row = conn.execute("SELECT payload FROM tracked_setups WHERE trade_id=?", (setup.trade_id,)).fetchone()
            if row and row["payload"] != payload:
                raise ValueError("Original trade setup is immutable")
            conn.execute("INSERT OR IGNORE INTO tracked_setups(trade_id,payload,state) VALUES (?,?,'ACTIVE')", (setup.trade_id, payload))

    def risk_day(self, trade_date: str) -> dict:
        """Account-wide risk state for one IST trading day (T-020 part 2), rebuilt from tracked setups and
        their lifecycle events so it survives Orchestrator restarts. Every tracked option setup counts (PAPER
        setups, so the limits behave as if the hypothetical trades were taken).
        Loss is in option premium points (exit premium - entry) and in rupees (x lot size)."""
        terminal_loss, terminal = {"STOP_HIT"}, {"TARGET_2_HIT", "STOP_HIT", "INVALIDATED", "EXPIRED"}
        closed, taken, last_trade_at, last_stop_at = [], 0, None, None
        with self.connect() as conn:
            setups = conn.execute("SELECT trade_id, payload FROM tracked_setups").fetchall()
            for row in setups:
                setup = json.loads(row["payload"])
                triggered = _parse_time(setup["triggered_at"]).astimezone(IST)
                if triggered.date().isoformat() != trade_date:
                    continue
                taken += 1
                last_trade_at = max(filter(None, (last_trade_at, triggered)))
                events = [json.loads(e["payload"]) for e in conn.execute(
                    "SELECT payload FROM lifecycle_events WHERE trade_id=?", (row["trade_id"],)).fetchall()]
                end = next((e for e in sorted(events, key=lambda e: e["event_timestamp"])
                            if e.get("event_type") in terminal), None)
                if end is None:
                    continue
                ended = _parse_time(end["event_timestamp"]).astimezone(IST)
                pnl = end.get("pnl_points")
                if pnl is None and end["event_type"] == "STOP_HIT":
                    pnl = setup["stop"] - setup["entry"]
                closed.append((ended, end["event_type"], pnl, setup.get("lot_size") or 1))
                if end["event_type"] in terminal_loss:
                    last_stop_at = max(filter(None, (last_stop_at, ended)))
        closed.sort(key=lambda c: c[0])
        consecutive = 0
        for _, event_type, pnl, _ in reversed(closed):
            # A close without a known P&L counts as a loss for the streak (conservative; Codex review of T-020).
            if event_type == "STOP_HIT" or pnl is None or pnl < 0:
                consecutive += 1
            else:
                break
        known = [(pnl, lot) for _, _, pnl, lot in closed if pnl is not None]
        net = sum(p for p, _ in known)
        return {"trade_date": trade_date, "source": "TRACKER", "trades_taken": taken, "trades_closed": len(closed),
                "consecutive_losses": consecutive,
                "daily_loss_premium_points": round(max(0.0, -net), 2), "net_premium_points": round(net, 2),
                "daily_loss_rupees": round(max(0.0, -sum(p * lot for p, lot in known)), 2),
                "closes_with_unknown_pnl": len(closed) - len(known),
                "last_stop_at": last_stop_at.isoformat() if last_stop_at else None,
                "last_trade_at": last_trade_at.isoformat() if last_trade_at else None}

    def tracked_trades(self):
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM tracked_setups ORDER BY trade_id").fetchall()
        return [{**dict(row), "setup": json.loads(row["payload"])} for row in rows]

    def observe(self, trade_id, quote, now):
        from trades.lifecycle import TrackedSetup, transition
        event_id = f"{trade_id}:{quote.event_id}"
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM tracked_setups WHERE trade_id=?", (trade_id,)).fetchone()
            if not row:
                raise KeyError(trade_id)
            old = conn.execute("SELECT payload FROM lifecycle_events WHERE event_id=?", (event_id,)).fetchone()
            if old:
                previous = json.loads(old["payload"])
                if previous["observation"] != quote.model_dump(mode="json"):
                    raise ValueError("Observation event ID cannot be reused with different data")
                return previous
            if row["last_observed_at"] and quote.observed_at <= datetime.fromisoformat(row["last_observed_at"]):
                raise ValueError("Out-of-order observation")
            setup = TrackedSetup.model_validate_json(row["payload"])
            monitoring_state = row["state"]
            if monitoring_state == "DATA_DEGRADED":
                history = conn.execute("SELECT payload FROM lifecycle_events WHERE trade_id=?", (trade_id,)).fetchall()
                if any(json.loads(item["payload"])["event_type"] == "TARGET_1_HIT" for item in history):
                    monitoring_state = "TARGET_1_HIT"
            state = transition(setup, monitoring_state, quote, now)
            event = {"event_id": event_id, "trade_id": trade_id,
                     "event_type": state, "previous_state": row["state"],
                     "event_timestamp": now.isoformat(), "mode": setup.mode,
                     "instrument": setup.underlying, "underlying": setup.underlying,
                     "provider_symbol": setup.provider_symbol,
                     "instrument_token": setup.instrument_token,
                     "option_type": setup.option_type, "strike": setup.strike,
                     "expiry": setup.expiry.isoformat(),
                     "forecast_id": setup.forecast_id, "decision_id": setup.decision_id,
                     "setup": setup.model_dump(mode="json"),
                     "premium": quote.premium, "spot": quote.spot,
                     "changed": state != row["state"],
                     "pnl_points": quote.premium - setup.entry,
                     "observation": quote.model_dump(mode="json")}
            conn.execute("INSERT INTO lifecycle_events VALUES (?,?,?)", (event_id, trade_id, _json(event)))
            if event["changed"]:
                conn.execute("INSERT INTO notification_outbox(event_id,payload) VALUES (?,?)", (event_id, _json(event)))
            conn.execute("UPDATE tracked_setups SET state=?,last_observed_at=? WHERE trade_id=?",
                         (state, quote.observed_at.isoformat(), trade_id))
        return event

    def monitoring_state(self, trade_id, state, now, reason):
        if state not in {'DATA_DEGRADED','EXPIRED'}:
            raise ValueError('Unsupported monitor-only transition')
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT * FROM tracked_setups WHERE trade_id=?',(trade_id,)).fetchone()
            if not row or row['state'] in {'TARGET_2_HIT','STOP_HIT','INVALIDATED','EXPIRED'} or row['state']==state:
                return
            setup=json.loads(row['payload'])
            event={'event_id':f'{trade_id}:{state}:{now.isoformat()}','trade_id':trade_id,'event_type':state,
                'event_timestamp':now.isoformat(),'mode':setup['mode'],'setup':setup,'changed':True,
                'reason':reason,'price_available':False,'instrument':setup['underlying']}
            conn.execute('INSERT INTO lifecycle_events VALUES(?,?,?)',(event['event_id'],trade_id,_json(event)))
            conn.execute('INSERT INTO notification_outbox(event_id,payload) VALUES(?,?)',(event['event_id'],_json(event)))
            conn.execute('UPDATE tracked_setups SET state=? WHERE trade_id=?',(state,trade_id))

    def pending_notifications(self):
        """Oldest undelivered events that are not FAILED (a failed event no longer holds up the queue)."""
        with self.connect() as conn:
            rows = conn.execute("SELECT payload FROM notification_outbox WHERE delivered=0 AND outcome IS NULL "
                                "ORDER BY rowid LIMIT 20").fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def mark_notification_accepted(self, event_id):
        with self.connect() as conn:
            conn.execute("UPDATE notification_outbox SET delivered=1, outcome='ACCEPTED' WHERE event_id=?", (event_id,))

    def mark_notification_skipped(self, event_id: str, reason: str, now: datetime) -> None:
        """The inbox answered `skipped` (e.g. a SHADOW event): final, not retried, reason kept."""
        with self.connect() as conn:
            conn.execute("UPDATE notification_outbox SET delivered=1, outcome='SKIPPED', last_error=?, "
                         "last_attempt_at=? WHERE event_id=?", (reason, now.isoformat(), event_id))

    def record_notification_rejection(self, event_id: str, reason: str, max_attempts: int, now: datetime) -> bool:
        """Count one rejected delivery; after `max_attempts` the event becomes FAILED. Returns True when FAILED."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT attempts FROM notification_outbox WHERE event_id=? AND delivered=0 "
                               "AND outcome IS NULL", (event_id,)).fetchone()
            if not row:
                return False
            attempts = int(row["attempts"] or 0) + 1
            failed = attempts >= max(1, max_attempts)
            conn.execute("UPDATE notification_outbox SET attempts=?, last_error=?, last_attempt_at=?, outcome=? "
                         "WHERE event_id=?", (attempts, reason, now.isoformat(), "FAILED" if failed else None, event_id))
        return failed

    def outbox_status(self, limit: int = 50) -> dict[str, Any]:
        """Counts per outbox outcome plus the FAILED events (kept visible, never silently dropped)."""
        with self.connect() as conn:
            counts = {row["state"]: row["n"] for row in conn.execute(
                "SELECT COALESCE(outcome, CASE WHEN delivered=1 THEN 'ACCEPTED' ELSE 'PENDING' END) AS state, "
                "COUNT(*) AS n FROM notification_outbox GROUP BY state")}
            rows = conn.execute("SELECT event_id, payload, attempts, last_error, last_attempt_at FROM notification_outbox "
                                "WHERE outcome='FAILED' ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
        failed = []
        for row in rows:
            event = json.loads(row["payload"])
            failed.append({"event_id": row["event_id"], "event_type": event.get("event_type"),
                           "kind": event.get("kind", "OPTION"), "instrument": event.get("instrument"),
                           "event_timestamp": event.get("event_timestamp"), "attempts": row["attempts"],
                           "reason": row["last_error"], "last_attempt_at": row["last_attempt_at"]})
        return {"counts": {key: counts.get(key, 0) for key in ("PENDING", "ACCEPTED", "SKIPPED", "FAILED")},
                "failed": failed}

    def log_trade(self, trade: dict[str, Any]) -> None:
        """A paper trade needs the contract's lot from the instrument list (T-146, the API refuses one without it);
        the store refuses it too: never a default lot (it was 25, a stale NIFTY lot; NIFTY's lot is 65 now)."""
        lot = trade.get("lot_size")
        if type(lot) is not int or lot <= 0:
            raise ValueError("lot_size (contract lot from the instrument list) is required")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_trades (
                    id, created_at, instrument, direction, state,
                    entry_price, exit_price, pnl_points, lot_size, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    state=excluded.state,
                    exit_price=excluded.exit_price,
                    pnl_points=excluded.pnl_points,
                    payload_json=excluded.payload_json
                """,
                (
                    trade["id"],
                    trade.get("created_at", _utc_iso()),
                    trade.get("instrument", "NIFTY"),
                    trade.get("direction", "UNKNOWN"),
                    trade.get("state", "OPEN"),
                    trade.get("entry_price"),
                    trade.get("exit_price"),
                    trade.get("pnl_points"),
                    lot,
                    _json(trade),
                ),
            )

    def list_trades(
        self,
        limit: int = 50,
        offset: int = 0,
        trade_date: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if trade_date:
                where = _utc_day_where(trade_date)
                rows = conn.execute(
                    f"SELECT payload_json FROM paper_trades WHERE {where[0]} "
                    "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (*where[1], limit, offset),
                ).fetchall() if where else []
            else:
                rows = conn.execute(
                    "SELECT payload_json FROM paper_trades "
                    "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def daily_performance(self, trade_date: str | None = None) -> dict[str, Any]:
        """Calculate P&L for a given date (ISO date string) or today."""
        from shared.contracts.session_date import ist_today
        d = trade_date or ist_today().isoformat()   # T-443: the IST session date
        where = _utc_day_where(d)
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT state, direction, pnl_points, entry_price, exit_price "
                f"FROM paper_trades WHERE {where[0]}",
                where[1],
            ).fetchall() if where else []
        total = len(rows)
        closed = [r for r in rows if r["state"] == "CLOSED" and r["pnl_points"] is not None]
        winning = [r for r in closed if (r["pnl_points"] or 0) > 0]
        total_pnl = sum((r["pnl_points"] or 0) for r in closed)
        return {
            "date": d,
            "total_trades": total,
            "closed_trades": len(closed),
            "winning_trades": len(winning),
            "losing_trades": len(closed) - len(winning),
            "win_rate_pct": round(len(winning) / len(closed) * 100, 1) if closed else None,
            "total_pnl_points": round(total_pnl, 2),
            "open_trades": total - len(closed),
        }

    def save_daily_summary(self, summary: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_summaries (
                    trade_date, instrument, total_trades, winning_trades,
                    total_pnl_points, decision_counts_json, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date) DO UPDATE SET
                    total_trades=excluded.total_trades,
                    winning_trades=excluded.winning_trades,
                    total_pnl_points=excluded.total_pnl_points,
                    decision_counts_json=excluded.decision_counts_json,
                    payload_json=excluded.payload_json
                """,
                (
                    summary["date"],
                    summary.get("instrument", "NIFTY"),
                    summary.get("total_trades", 0),
                    summary.get("winning_trades", 0),
                    summary.get("total_pnl_points", 0.0),
                    _json(summary.get("decision_counts", {})),
                    _json(summary),
                ),
            )

    def list_summaries(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM daily_summaries ORDER BY trade_date DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]
