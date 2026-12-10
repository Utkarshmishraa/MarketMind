"""Personal trades (source PERSONAL): track the user's own broker positions against core rule levels.

Evidence and decision support only. The Tracker reads positions from the server (`GET /kite/positions`,
which itself only reads Kite), asks the Orchestrator for core rule levels (`POST /api/ideas/levels`), and
records events. It never places, modifies or cancels anything, never approves anything and makes no trading
decision: every event goes to the Orchestrator approval inbox as category PERSONAL_TRADE. Personal trades are
stored in their own tables and are NOT part of `risk_day` (core's own risk-day state reads `tracked_setups` only).

Fail-safe: a failed or partial position read never closes a position and never emits a price event; while positions
are open it raises ONE WATCH_LOST fact per confirmed outage (T-400, review should-fix 12: money at risk with no
watcher; T-408: never for a planned update or the warm-up after a restart). Raw
broker bodies are never stored or logged; only the normalised fields below are kept.
"""
from __future__ import annotations

import asyncio
import httpx
import json
import shared.session
import sqlite3
import threading
from datetime import date, datetime, time, timezone
from hashlib import sha256
from shared.contracts import nearby_strike
from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from shared.contracts.session_date import IST
from shared.observability.incidents import IncidentLog
from shared.observability.packed_read import packed_dicts
from shared.observability.service_token import service_headers
from trades import account_reads, awareness, idea_match, position_state, trade_advice
from trades.live_ticks import LivePriceMixin
from trades.personal_config import (
    _local,
    _monotonic,
    _provenance,
    account_of_key,
    CATEGORY,
    log,
    market_open,
    OFFHOURS_BACKOFF_MAX,
    PersonalConfig,
    POLL_FLOOR_SECONDS,
    position_key,
    positions_final_at,
    PREFIX,
    quiet_since,
    SOURCE,
    stable_id,
)
from trades.personal_rules import _iso, _parse, event_level, stop_in_force
from trades.pullback_read import PullbackWatch
from typing import Any
from urllib.parse import quote
from trades.personal_sync import SyncMixin
from trades.personal_legs import LegsMixin
from trades.personal_levels import LevelsMixin
from trades.personal_views import ViewsMixin
from trades.personal_closed import ClosedMixin


class PersonalTracker(SyncMixin, LegsMixin, LevelsMixin, ViewsMixin, ClosedMixin, LivePriceMixin):
    def __init__(self, repo, cfg: PersonalConfig | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 reads_cfg: "account_reads.AccountReadsConfig | None" = None):
        self.repo, self.cfg, self.transport = repo, cfg or PersonalConfig(), transport
        self.pullback = PullbackWatch(self)   # owner 7 Nov: the pullback read (trades/pullback_read.py)
        # T-1556: which account reads a pass makes (config/tracker.yaml `tracker.account_reads`, default poll = today)
        self.reads_cfg = reads_cfg or account_reads.load_config(
            quote_max_age_seconds=self.cfg.quote_max_age_seconds)
        self.reads = account_reads.AccountReadSchedule(self.reads_cfg)
        self.order_feed: account_reads.OrderUpdateFeed | None = None
        self.on_order_update: list = []   # extra listeners (the order-book recorder's "read now")
        # owner 8 Nov 2026 (Trades rebuild): listeners told after a pass, a price tick or a plan write changed what the
        # Trades view shows (trades.trades_view rebuilds it); the last Kite positions read, for the check against Kite
        self.on_change: list = []
        self.kite_read: dict | None = None
        self._account_wake = asyncio.Event()
        self._last_gtts: dict | None = None   # T-3846: {account: its last good GTT snapshot}
        self._expiry_closes: dict = {}   # T-4015: {(index, expiry day): (asked at, the official close answer)}
        self._last_fills: list[dict] | None = None
        self._last_fills_day: str | None = None   # T-2809: the broker session those fills were asked for
        self._positions_sig: tuple | None = None
        self._last_positions_read: float | None = None   # monotonic; POLL_FLOOR_SECONDS spacing holds for events too
        self.state: dict[str, Any] = {"last_sync_at": None, "last_sync_status": None, "last_error": None,
                                      "market": None}
        self._lock = asyncio.Lock()
        self._ready = False
        self._closed_wire: dict[tuple, tuple] = {}   # T-2241: (from, to) -> (change marker, bytes, ETag)
        self._closed_kept: dict[tuple, tuple] = {}   # T-4199: (from, to) -> (change marker, monotonic at, closed trades body)
        self._closed_lock = threading.Lock()   # T-4204: one closed-trades build at a time
        # T-2258: the positions answer shared by other services' reads: filter -> (built at, bytes) / the build running
        self._shared_positions: dict[str, tuple[float, bytes, int]] = {}   # (built at, bytes, change count at build)
        self._shared_builds: dict[str, asyncio.Future] = {}
        self._shared_build_seq: dict[str, int] = {}   # T-3833: the change count each running build was asked at
        self._change_seq = 0   # T-3428: changes announced (``changed``); an off-market kept body serves while unchanged
        self._monotonic = _monotonic
        # T-2389: (contract key, quantity sold from holdings) -> (monotonic at, holding carry) of the holdings read
        self._holding_carry_cache: dict[tuple[str, int], tuple[float, dict]] = {}
        # T-2809: per read day, the server's stored fills of earlier sessions and each carried contract's entry fills
        self._carry_entry_cache: dict[str, Any] = {}
        self._last_manual: float | None = None
        # T-914: a pending "read now" request (the server after a Kite login) and when the last one was accepted.
        self._sync_requested = False
        self._last_request: float | None = None
        self._quote_at: datetime | None = None
        self._line_cache: dict = {}   # T-3194: (underlying token, timeframe) -> (closed-bar stamp, closed bars)
        # T-408: warm-up, outage and missing-position state of THIS process (lost on restart by design: a restarted
        # Tracker starts in warm-up and counts reads afresh).
        self._started_at: datetime | None = None
        self._had_ok = False
        self._outage: dict[str, Any] | None = None
        # T-1467: a failing positions read is ONE warning per outage and one recovery line, not one per poll
        self._read_incident = IncidentLog(log, "personal_positions_unavailable")
        # Time-awareness audit G5 #12: failed off-hours account reads in a row (the back-off while the market is quiet)
        self._offhours_failures = 0
        # T-3600: refused positions reads in a row (broker starting): retried in seconds, not offhours_seconds
        self._refused_failures = 0
        self._last_read_refused = False
        self._missing: dict[str, int] = {}
        self._idea_days_failed: dict[str, float] = {}   # T-2512: IST day -> monotonic time its ideas read failed
        self.beat: Any = lambda: None   # T-261: the Tracker's supervisor heartbeat, called once per worker pass
        self.report: Any = lambda error=None: None   # T-1002: the supervisor's pass report (raised errors only)

    # ── storage (Tracker DB through TradeRepository.connect: WAL + busy_timeout) ──
    def initialize(self) -> None:
        if not self._ready:
            from trades.personal_migrations import ensure_personal_schema
            ensure_personal_schema(self.repo.database_path)
            self._ready = True

    def _open_rows(self, conn) -> dict[str, dict]:
        rows = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchall()
        return {p["position_key"]: p for p in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])}

    # T-3485: the async passes run their SQLite reads, writes and JSON hydration through these on a worker thread
    # (``asyncio.to_thread``), one call after another inside the pass's lock, so the event loop keeps serving ticks,
    # heartbeats and reads while the database is slow
    def _stored_open(self) -> dict[str, dict]:
        with self.repo.connect() as conn:
            return self._open_rows(conn)

    def _save_one(self, pos: dict, now: datetime) -> None:
        with self.repo.connect() as conn:
            self._save(conn, pos, now)

    def _save(self, conn, pos: dict, now: datetime) -> None:
        conn.execute("INSERT OR REPLACE INTO personal_positions (id, position_key, status, opened_at, first_seen,"
                     " closed_at, updated_at, payload, account_id) VALUES (?,?,?,?,?,?,?,?,?)",
                     (pos["id"], pos["position_key"], pos["status"], pos.get("opened_at"), pos["first_seen"],
                      pos.get("closed_at"), _iso(now),
                      json.dumps(trade_advice.payload_of(pos, self.cfg.advice_table_only), sort_keys=True,
                                 allow_nan=False),
                      account_of_key(pos["position_key"])))   # T-3311: whose account the leg is
        trade_advice.record(conn, pos, _iso(now))   # T-1185: the advice, versioned apart from the fill facts
        carry_day = pos.get("carry_day") or {}
        session = carry_day.get("day")
        if session:
            today = self._today(pos, session)
            facts = {"carry": {k: carry_day.get(k) for k in
                               ("quantity", "carry_price", "prev_close", "prev_close_source", "closed_quantity",
                                "reason")},
                     "carry_in": pos.get("carry_in"), "pnl_today": today["pnl_today"],
                     "pnl_today_basis": today["pnl_today_basis"], "pnl_today_reason": today["pnl_today_reason"],
                     "realised_today": today["realised_today"], "unrealised_today": today["unrealised_today"]}
            conn.execute("INSERT INTO personal_carry_outcomes(position_id, session, facts_json, updated_at) "
                         "VALUES (?,?,?,?) ON CONFLICT(position_id, session) DO UPDATE SET "
                         "facts_json=excluded.facts_json, updated_at=excluded.updated_at",
                         (pos["id"], session, json.dumps(facts, sort_keys=True, allow_nan=False), _iso(now)))

    def _emit(self, conn, pos: dict, type_: str, discriminator: str, price: float | None, now: datetime,
              text: str, extra: dict | None = None) -> bool:
        """Insert once; an existing event_id means it was already raised (dedupe across polls and restarts).
        ``extra``: event-specific payload keys (T-1115: a trail move's previous / new stop, a trailed stop's history)."""
        event_id = sha256(f"{pos['id']}|{type_}|{discriminator}".encode()).hexdigest()[:24]
        levels = pos.get("levels") or {}
        quote_at, quote_basis = self._price_time(pos)   # a live tick's Kite time, else the server's REST fetch time
        payload = {"event_id": event_id, "category": CATEGORY, "source": SOURCE, "mode": "PERSONAL",
                   "event_type": type_, "position_id": pos["id"], "tradingsymbol": pos["tradingsymbol"],
                   "exchange": pos["exchange"], "underlying": pos.get("underlying"), "kind": pos.get("kind"),
                   "side": pos.get("side"), "quantity": pos.get("quantity"), "price": price,
                   # T-218: the inbox card needs the contract and the average price (not the current premium).
                   "avg_price": pos.get("avg_price"),
                   "contract": {"tradingsymbol": pos["tradingsymbol"], "exchange": pos["exchange"],
                                "underlying": pos.get("underlying"), "option_type": pos.get("option_type"),
                                "strike": pos.get("strike"), "expiry": pos.get("expiry"),
                                "lot_size": pos.get("lot_size"),
                                "label": pos.get("display_name") or pos["tradingsymbol"]}
                   if pos.get("kind") in ("OPTION", "FUTURE") else None,
                   "event_timestamp": _iso(now),
                   # T-253: alert latency = quote time vs emitted time (the positions read carries one timestamp,
                   # The server's fetch time of last_price; the Kite quote itself has none).
                   "quote_at": _iso(quote_at), "emitted_at": _iso(now), "quote_basis": quote_basis,
                   "price_source": pos.get("price_source"),
                   "latency_seconds": round((now - quote_at).total_seconds(), 1) if quote_at else None,
                   "leg_no": pos.get("leg_no"),
                   "levels": {k: levels.get(k) for k in ("stop", "targets", "underlying_invalidation", "method",
                                                         "label", "config_version")},
                   "current_stop": pos.get("current_stop"),
                   "provenance": _provenance(),   # T-365: code commit + effective config id that raised it
                   "message": f"{PREFIX}. {text}", **(extra or {})}
        # T-3194: every event is stored (the position's History); only a change of the position's state is delivered
        level = (extra or {}).get("stop_in_force") if type_ == "STOP_NEAR" else event_level(payload)
        if level is None and type_ in STOP_HIT_KINDS:
            level = pos.get("current_stop")
        sounds, why, memory = position_state.decide(pos.get("alert_memory"), type_, level, position_state.day_of(now),
                                                    quiet=bool((extra or {}).get("quiet")),
                                                    deeper=bool((extra or {}).get("deeper")),
                                                    at_line=((extra or {}).get("at_the_line") or {}).get("timeframe"),
                                                    cfg=position_state.load_config())
        line = position_state.state_line(pos)
        payload.update(alert={"sounds": sounds, "why": why}, state_line=line)
        if sounds and (type_ in STOP_HIT_KINDS or target_number(type_) is not None):
            payload["message"] = f"{payload['message']} Now: {line}."
        cursor = conn.execute("INSERT OR IGNORE INTO personal_events (event_id, position_id, type, at, payload, delivered)"
                              " VALUES (?,?,?,?,?,?)", (event_id, pos["id"], type_, _iso(now),
                                                        json.dumps(payload, sort_keys=True, allow_nan=False),
                                                        0 if sounds else position_state.FOLDED))
        if cursor.rowcount == 1:
            pos["alert_memory"] = memory
        return cursor.rowcount == 1

    def _new_id(self, key: str, first_day: str) -> str:
        """Stable id from tradingsymbol+exchange+product+opened date; a re-open the same day gets #2, #3..."""
        with self.repo.connect() as conn:
            for n in range(1, 1000):
                candidate = stable_id(key, first_day if n == 1 else f"{first_day}#{n}")
                if not conn.execute("SELECT 1 FROM personal_positions WHERE id=?", (candidate,)).fetchone():
                    return candidate
        raise RuntimeError("too many re-opened positions for one key and day")

    @staticmethod
    def _in_chunks(conn, sql: str, ids) -> list:
        """``sql`` (with one ``{marks}`` placeholder list) run over the ids in chunks of 500 (SQLite's variable cap)."""
        ids = sorted({str(i) for i in ids if i})
        rows: list = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            # T-4303: one SQLite step per chunk, not one interpreter turn per row (shared.observability.packed_read)
            rows.extend(packed_dicts(conn, sql.format(marks=",".join("?" * len(chunk))), chunk))
        return rows

    @classmethod
    def _events_by_id(cls, conn, ids) -> dict[str, list[dict]]:
        """T-2683: the stored events of these legs, each leg's in (at, rowid) order: one query instead of one per leg."""
        out: dict[str, list[dict]] = {}
        for row in cls._in_chunks(conn, "SELECT position_id, payload FROM personal_events WHERE position_id IN "
                                        "({marks}) ORDER BY at, rowid", ids):
            out.setdefault(row["position_id"], []).append(json.loads(row["payload"]))
        return out

    @classmethod
    def _idea_links_by_id(cls, conn, ids) -> dict[str, dict | None]:
        """T-2683: each leg's newest idea-link event as ``idea_link_for`` answers it (None after an UNLINK)."""
        newest: dict[str, Any] = {}
        for row in cls._in_chunks(conn, "SELECT position_id, event_id, action, idea_id, recorded_at FROM "
                                        "personal_idea_link_events WHERE position_id IN ({marks}) ORDER BY rowid", ids):
            newest[row["position_id"]] = row
        return {pid: None if row["action"] == "UNLINK" else
                {"event_id": row["event_id"], "idea_id": row["idea_id"], "recorded_at": row["recorded_at"]}
                for pid, row in newest.items()}

    def events_for(self, position_id: str) -> list[dict]:
        self.initialize()
        with self.repo.connect() as conn:
            return self._events_by_id(conn, [position_id]).get(position_id, [])

    def carry_outcomes_for(self, position_id: str) -> list[dict]:
        self.initialize()
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT session, facts_json, updated_at FROM personal_carry_outcomes "
                                "WHERE position_id=? ORDER BY session", (position_id,)).fetchall()
        return [{"session": row["session"], "facts": json.loads(row["facts_json"]),
                 "updated_at": row["updated_at"]} for row in rows]

    def idea_link_for(self, position_id: str) -> dict | None:
        self.initialize()
        with self.repo.connect() as conn:
            return self._idea_links_by_id(conn, [position_id]).get(position_id)

    @staticmethod
    def _idea_of(user: dict | None, match: dict | None) -> dict | None:
        """The one rule of ``trade_idea`` over the owner's link and the recorded match."""
        if user is not None:
            same = match is not None and match.get("idea_id") == user.get("idea_id")
            return {"idea_id": user.get("idea_id"), "basis": "USER_LINK",
                    "idea_entry": match.get("idea_entry") if same else None}
        if match is not None and match.get("state") == idea_match.IDEA and match.get("idea_id"):
            return {"idea_id": match["idea_id"], "basis": match.get("basis"), "idea_entry": match.get("idea_entry"),
                    **({"nearby_label": match["nearby_label"]} if match.get("nearby_label") else {})}   # T-3460
        return None

    def trade_idea(self, position_id: str) -> dict | None:
        """T-2928 / T-2929: the idea this leg came from: the owner's own link (``idea_link_for``), else the recorded
        idea match (trades/idea_match.py: the ideas service's link, kept after the idea ended, or the rule).
        {"idea_id", "basis", "idea_entry"} or None (an own call, or not matched yet)."""
        user = self.idea_link_for(position_id)
        with self.repo.connect() as conn:
            match = idea_match.matches_for(conn, [position_id]).get(position_id)
        return self._idea_of(user, match)

    def _closed_lookups(self, ids) -> dict:
        """T-2683 (live 2 Nov: the closed-trades rebuild 318-432 ms p95, ~4 SQLite connections per leg): every closed
        leg's events, idea link and idea match in ONE connection, a few chunked queries."""
        ids = list(ids)
        with self.repo.connect() as conn:
            return {"events": self._events_by_id(conn, ids), "links": self._idea_links_by_id(conn, ids),
                    "matches": idea_match.matches_for(conn, ids)}

    def record_awareness(self, now: datetime) -> int:
        """T-3775: the PLAN snapshot (trades/awareness.py) of each open leg that has an ENTRY snapshot and, for the first
        time, a plan on screen. Returns the snapshots written. A failed write is logged, never stops the pass."""
        self.initialize()
        with self.repo.connect() as conn:
            written = 0
            try:
                for pos in awareness.plan_pending(conn, list(self._open_rows(conn).values())):
                    written += awareness.record(conn, pos, "PLAN", now, provenance=_provenance())
            except (sqlite3.Error, ValueError, TypeError) as exc:
                log.warning("awareness_plan_failed error=%s", type(exc).__name__, extra={"error_class": type(exc).__name__})
        return written

    def record_day_scores(self, now: datetime) -> int:
        """T-3769: after the close, the stored post-market review of the session (trades/day_score.py). Returns the rows
        written; a failed build is logged and never stops the pass."""
        self.initialize()
        from trades.day_score import DayScore
        try:
            return DayScore(self).store_post_market(now)
        except (sqlite3.Error, ValueError, KeyError, TypeError, shared.session.ScheduleError) as exc:
            log.warning("day_score_failed error=%s", type(exc).__name__, extra={"error_class": type(exc).__name__})
            return 0

    async def match_ideas(self, now: datetime) -> int:
        """T-2512: record the idea each leg came from (trades/idea_match.py: the rule, the window, the backfill). Every
        leg without a recorded match, at most idea_match.MAX_DAYS_PER_PASS IST days of ideas reads per pass; a day whose
        read failed writes nothing and is retried after RETRY_SECONDS. Returns the legs recorded."""
        self.initialize()
        with self.repo.connect() as conn:
            legs = idea_match.unmatched(conn)
        if not legs:
            return 0
        window = idea_match.load_window()
        nearby_rule = nearby_strike.load_rule()   # T-3460
        retry = self._idea_days_failed
        mono = self._monotonic()
        wanted: list[str] = []
        for leg in legs:
            for day in idea_match.days_for(leg, window):
                if day not in wanted and mono - retry.get(day, -1e18) >= idea_match.RETRY_SECONDS:
                    wanted.append(day)
        ideas: dict[str, list[dict]] = {}
        if wanted:
            _local(self.cfg.orchestrator_base)
            async with self._client() as client:
                for day in sorted(wanted)[:idea_match.MAX_DAYS_PER_PASS]:
                    try:
                        ideas[day] = await idea_match.shown_ideas(client, self.cfg.orchestrator_base, day,
                                                                  service_headers())
                        retry.pop(day, None)
                    except (httpx.HTTPError, ValueError) as exc:
                        retry[day] = mono
                        log.warning("personal_idea_match_read_failed day=%s error=%s", day, type(exc).__name__)
        recorded = 0
        with self.repo.connect() as conn:
            for leg in legs:
                days = idea_match.days_for(leg, window)
                if days and not all(d in ideas for d in days):
                    continue   # its ideas are not all read yet: never an "Own call" from a missing read
                found, basis = idea_match.decide(leg, [i for d in days for i in ideas[d]], window, nearby_rule)
                recorded += idea_match.record(conn, leg["id"], found, basis, window, now, recheck=leg["_recheck"])
        if recorded:
            log.info("personal_idea_match_recorded legs=%s", recorded)
        return recorded

    async def deliver_pending(self) -> int:
        """POST undelivered events to the Orchestrator approval inbox; marked delivered only when accepted."""
        if not self.cfg.inbox_path:
            return 0
        _local(self.cfg.orchestrator_base)
        rows = await asyncio.to_thread(self._undelivered)   # T-3485: off the event loop
        sent = 0
        async with self._client() as client:
            for row in rows:
                # An outage (no response, 5xx, 408, 429) ends this round and retries later. A rejection of this one
                # event (another 4xx, or a reply that is not "accepted") marks it delivered=2 (rejected, kept in the
                # table) and moves on, so one bad event never blocks later alerts (same rule as T-222's outbox).
                try:
                    response = await client.post(self.cfg.orchestrator_base + self.cfg.inbox_path,
                                                 json=row["payload"],
                                                 headers=service_headers())   # T-1190
                except httpx.HTTPError:
                    break
                if response.status_code >= 500 or response.status_code in (408, 429):
                    break
                try:
                    accepted = response.status_code < 400 and response.json().get("status") == "accepted"
                except ValueError:
                    accepted = False
                await asyncio.to_thread(self._mark_delivered, row["event_id"], 1 if accepted else 2)
                sent += 1 if accepted else 0
        return sent

    def _undelivered(self) -> list[dict]:
        """The undelivered events, oldest first, parsed (T-3485: run on a worker thread)."""
        with self.repo.connect() as conn:
            rows = conn.execute("SELECT event_id, payload FROM personal_events WHERE delivered=0 ORDER BY at, rowid"
                                ).fetchall()
        return [{"event_id": r["event_id"], "payload": json.loads(r["payload"])} for r in rows]

    def _mark_delivered(self, event_id: str, state: int) -> None:
        with self.repo.connect() as conn:
            conn.execute("UPDATE personal_events SET delivered=? WHERE event_id=?", (state, event_id))

    def request_sync(self) -> dict:
        """T-914 (owner 17 Oct 2026: the Trades page said "Kite has not completed a successful positions read" for six
        minutes after an 11:02 login, until the off-hours timer's next read at 11:08): ask the worker for one positions
        read on its next pass (at most `poll_seconds`, 3 s, away) instead of waiting up to `offhours_seconds`.

        Design: The server pushes a body-less "read now" after a new Kite token is saved, and the read itself stays in this
        worker, so the Tracker remains the only positions reader (R-110) and every Kite call still goes through the server
        and its shared kite_limiter. Chosen over the Tracker polling the server's /kite/status for connectedSince,
        which would add a status read every 3 s (and a live Kite profile check whenever its 5 min cache expires).
        Debounced by PERSONAL_SYNC_MIN_SECONDS: repeated logins inside that window add no read."""
        import time as _time
        now = _time.monotonic()
        if self._last_request is not None and now - self._last_request < self.cfg.sync_min_seconds:
            return {"status": "DEBOUNCED", "retry_after_seconds": round(self.cfg.sync_min_seconds - (now - self._last_request), 1)}
        self._last_request, self._sync_requested = now, True
        log.info("personal_sync_requested")
        return {"status": "QUEUED"}

    # ── T-1556: event-driven account reads ──
    def stream_healthy(self) -> bool:
        feed = self.order_feed
        return feed is not None and feed.healthy()

    def prices_need_rest(self, now: datetime) -> bool:
        """An open position whose price is not a fresh live tick: its price is the REST positions snapshot, so
        positions are read every pass exactly as today (never an older price than today's design allows)."""
        self.initialize()
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        return any(self.live_tick(p.get("instrument_token"), now) is None for p in stored.values())

    async def note_order_updates(self, updates: list[dict]) -> None:
        """Order updates from the passthrough: a read starts at once (the worker wakes) and today's cadence holds for
        the burst; the order-book recorder is woken too. Heartbeats (no update) only refresh the stream's health."""
        if not updates:
            return
        self.reads.note_event(any(u.get("fill") for u in updates))
        self._account_wake.set()
        for listener in self.on_order_update:
            listener()

    async def order_updates_worker(self) -> None:
        """The order-update stream reader (mode events only; in mode poll it only beats). Not required for readiness:
        while it is down the schedule reads at today's cadence."""
        beat = getattr(self, "orders_beat", None) or (lambda: None)
        if not self.reads_cfg.events:
            while True:
                beat()
                await asyncio.sleep(30)
        if self.order_feed is None:
            from trades.personal_config import collector_resting
            self.order_feed = account_reads.OrderUpdateFeed(   # T-3520: no stream while the collector rests
                self.cfg.signal_engine_base, self.reads_cfg,
                rested=lambda: collector_resting(datetime.now(timezone.utc), self.cfg, reader="trades.order_updates"))

        async def beats() -> None:
            while True:
                beat()
                await asyncio.sleep(5)
        task = asyncio.create_task(beats())
        try:
            await self.order_feed.run(self.note_order_updates, on_down=self._account_wake.set)
        finally:
            task.cancel()

    async def local_pass(self, now: datetime) -> int:
        """A pass without an account read (mode events, positions not due): every open position is checked on its
        fresh live tick with a fresh underlying quote, levels and plan-exit times, exactly what the REST pass does
        per position, minus the Kite read. A position without a fresh tick is skipped here; the schedule reads
        positions on the next pass for it (prices_need_rest)."""
        self.initialize()
        checked = 0
        async with self._lock:
            stored = await asyncio.to_thread(self._stored_open)   # T-3485: reads + hydration off the event loop
            async with self._client() as client:
                for pos in stored.values():
                    tick = self.live_tick(pos.get("instrument_token"), now)
                    if tick is None:
                        continue
                    self._set_price(pos, tick)
                    await self._ensure_levels(client, pos, now)
                    if pos.get("kind") == "OPTION":
                        pos["underlying_quote"] = await self._underlying(client, pos.get("underlying"), now)
                    if self._quote_ok(tick.at, now):
                        await self._check(client, pos, now)
                        await asyncio.to_thread(self._time_check, pos, now)
                    else:
                        await asyncio.to_thread(self._save_one, pos, now)
                    checked += 1
            self.state["account_reads"] = self.reads.state()
        await self.deliver_pending()
        return checked

    async def _wait_next(self) -> None:
        """Mode poll: today's sleep. Mode events: the same pass length, cut short by an order update (the read then
        starts at once, never sooner than POLL_FLOOR_SECONDS after the last positions read)."""
        import time as _time
        period = max(self.cfg.poll_seconds, POLL_FLOOR_SECONDS)
        if not self.reads_cfg.events:
            await asyncio.sleep(period)
            return
        await account_reads.sleep_or_wake(self._account_wake, period)
        last = self._last_positions_read
        if last is not None:
            gap = POLL_FLOOR_SECONDS - (_time.monotonic() - last)
            if gap > 0:
                await asyncio.sleep(gap)

    async def session_pass(self, now: datetime, requested: bool = False) -> dict:
        """One in-session pass: the reads the schedule says are due (all of them in mode poll), else a local pass."""
        reads = self.reads.due(self.stream_healthy(), self.reads_cfg.events and self.prices_need_rest(now),
                               requested)
        if reads:
            result = await self.sync_once(now, price_alerts=True, reads=reads)
        else:
            await self.local_pass(now)
            result = dict(self.state)
        self.state["account_reads"] = {**self.reads.state(), "stream": None if self.order_feed is None
                                       else self.order_feed.state()}
        return result

    def _offhours_wait(self, now: datetime, failures: int | None = None, refused: int | None = None) -> float:
        """Seconds between off-hours reads: offhours_seconds; while the market is quiet each failed read in a row
        doubles it (at most OFFHOURS_BACKOFF_MAX times), so a logged-out night is not a Kite call every 15 min.
        T-3600: while the broker refuses the connection (it is starting) the next try is
        account_reads.peer_starting_wait (seconds, bounded), never later than the normal wait."""
        n = self._offhours_failures if failures is None else failures
        if n <= 0 or quiet_since(now, self.cfg) is None:
            wait = float(self.cfg.offhours_seconds)
        else:
            wait = float(self.cfg.offhours_seconds) * min(2 ** (n - 1), OFFHOURS_BACKOFF_MAX)
        r = self._refused_failures if refused is None else refused
        return min(wait, account_reads.peer_starting_wait(r)) if r > 0 else wait

    def offhours_due(self, now: datetime, requested: bool = False) -> tuple[bool, str]:
        """Time-awareness audit G5 #12: whether an off-hours account read (positions, GTTs, fills) is due, and why.

        Before: every offhours_seconds (900 s) all night, weekend and holiday: ~12 account calls an hour, ~290 per
        weekend day, and a logged-out night retried every 15 min. Now (shared.session's quiet rule):
        * a request (Kite login, "read now") or the first read of this process: due;
        * once a read SUCCEEDED at or after the positions became final (``positions_final_at``: CM post-close end +
          settle), nothing can change until the next pre-open: no read. The last positions stay, their price labelled
          "market closed" (live_ticks.position_price);
        * otherwise (F&O close to final, before the pre-open, an unverified day): every offhours_seconds, backed off
          after failures while the market is quiet (``_offhours_wait``)."""
        if requested:
            return True, "read requested"
        last = _parse(self.state.get("last_sync_at"))
        if last is None:
            return True, "first read of this process"
        final = positions_final_at(now, self.cfg)
        ok = _parse(self.state.get("last_ok_sync_at"))
        if final is not None and ok is not None and ok >= final:
            return False, "market closed: positions read after the close; next read at the pre-open"
        wait = self._offhours_wait(now)
        if (now - last).total_seconds() >= wait:
            return True, f"off-hours read (every {wait:g} s)"
        if self._refused_failures:
            return False, f"waiting {wait:g} s: {account_reads.PEER_STARTING_REASON}"
        return False, f"waiting {wait:g} s between off-hours reads ({self._offhours_failures} failed in a row)"

    async def offhours_pass(self, now: datetime, requested: bool = False) -> bool:
        """One worker pass outside the session: the account read when ``offhours_due``, else only the outbox. True when
        it read."""
        due, why = self.offhours_due(now, requested)
        self.state["offhours"] = why
        if not due:
            await self.deliver_pending()
            return False
        result = await self.sync_once(now, price_alerts=False)
        ok = result.get("last_sync_status") == "OK"
        self._offhours_failures = 0 if ok else self._offhours_failures + 1
        self._refused_failures = self._refused_failures + 1 if not ok and self._last_read_refused else 0
        return True

    async def worker(self) -> None:
        while True:
            self.beat()
            try:
                now = datetime.now(timezone.utc)
                is_open, reason = market_open(now, self.cfg)
                self.state["market"] = reason
                requested, self._sync_requested = self._sync_requested, False   # T-914: a "read now" request
                if is_open:
                    await self.session_pass(now, requested)
                    await self.record_day_best(now)   # T-993: the day's best point, each in-session pass
                    self.pullback.tick(now)           # owner 7 Nov: the pullback read, on its own task, never waits
                else:
                    await self.offhours_pass(now, requested)
                await self.match_ideas(now)   # T-2512: new legs at once, past legs once (the backfill)
                await asyncio.to_thread(self.record_awareness, now)   # T-3775: the plan each new leg showed
                await asyncio.to_thread(self.record_day_scores, now)  # T-3769: the stored post-market review, after the close
                self.report(None)
            except Exception as exc:
                log.warning("personal_trades_worker_failed error=%s", type(exc).__name__,
                            extra={"error_class": type(exc).__name__})
                self.report(exc)
            await self._wait_next()
