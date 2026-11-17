"""Today's picks / breakout watch board (R-093; T-324 backend, T-325 selection rule, T-326 tracking).

DECISION SUPPORT ONLY. Nothing here approves a trade, creates an idea, sends an alert or touches a broker. The board
reads the live "approaching" stock setups the idea engine already ranks (same scan as /ideas/top), reuses their
levels_if_triggered unchanged, adds live data from the signal engine's scanner over loopback, scores each setup with a
documented composite (docs/designs/T-324-picks.md), keeps the best `max_picks` frozen between configured re-rank times
and follows each pick from WATCHING to its outcome. Every threshold lives in config/picks.yaml.

This module is PicksService (async orchestration: reads, engine fetch, one evaluation at a time, supervised worker).
The rest of the board, one role per module (17 Nov 2026): picks_config (settings and schedule times), picks_scoring
(what one setup is worth), picks_rows (the day's board as a state machine and its public view), picks_store
(persistence).
"""
from __future__ import annotations

import asyncio
import logging

import os
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote

import yaml

from ideas.ideas import ban_gate
from shared.session import IST
from ideas import clock as clk
from ideas.ideas.picks_config import PicksConfigError, load_config, session_end_on, session_open_on
from ideas.ideas.picks_rows import _iso, build_view, key_row_missing, step
from ideas.ideas.picks_scoring import ack_from_inbox, backtest_evidence, build_source, index_context, side_sign, trigger_level
from ideas.ideas.picks_store import PicksStore

_log = logging.getLogger(__name__)

ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"


# --------------------------------------------------------------------------------------------- the service
Fetch = Callable[[str], Awaitable[tuple[int, Any] | None]]


def _live_from(row: dict) -> dict:
    return {k: row.get(k) for k in ("ltp", "change_pct", "rel_volume", "tags", "tick_age_s", "instrument_token")}


def _quiet_hit(evaluated: datetime | None, now: datetime) -> bool:
    """G6 #4 (time-awareness audit, owner 24 Oct 2026): while the market is quiet (shared.session.quiet_since) a board
    evaluated after the close on the same IST day stays the answer: no price, scan or tick can change until the next
    pre-open, so no /scanner or /indicators read is made (old: up to 15 /indicators calls every 15 s from 15:15 to
    midnight, ~3,600 engine reads an hour). A new IST day evaluates once (the board's session changes)."""
    if evaluated is None:
        return False
    import shared.session
    since = shared.session.quiet_since(now)
    return since is not None and evaluated >= since and evaluated.astimezone(IST).date() == now.astimezone(IST).date()


class PicksService:
    def __init__(self, live, ideas_service=None, *, picks_path: Path | None = None, risk_path: Path | None = None,
                 ideas_path: Path | None = None, engine_url: str | None = None,
                 now: Callable[[], datetime] | None = None, fetch: Fetch | None = None) -> None:
        self.live, self.ideas_service = live, ideas_service
        self.store = PicksStore(live)
        self.paths = (picks_path, risk_path, ideas_path)
        self.engine_url = engine_url
        self.clock = now or clk.now
        self.fetch = fetch or self._http_fetch
        self.lock = asyncio.Lock()
        self.state: dict | None = None
        self.cached: dict | None = None
        self.cached_at: float = 0.0
        self.projected: dict | None = None   # T-948: a read's evaluation (saved nowhere), cached like the worker's
        self.projected_at: float = 0.0
        self.cached_now: datetime | None = None      # G6 #4: clock time the cached / projected board was evaluated
        self.projected_now: datetime | None = None
        self.ready = False
        self.backtest_lookup = None   # tests inject; default = shared.contracts.backtest_lookup.backtest_for

    def initialize(self) -> None:
        """T-948: create the picks tables at Orchestrator startup (api.py lifespan), never on a GET."""
        self.store.initialize()
        self.ready = True

    # -- engine access (loopback GET, same endpoints as signal_router's scanner / indicators proxies)
    def _base(self) -> str:
        from ideas.loopback_url import require_loopback   # loopback engine only (SSRF guard, parsed host)
        return require_loopback(self.engine_url or os.environ.get(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    async def _http_fetch(self, path: str):
        import httpx
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(self._timeout) as client:
                reply = await client.get(f"{self._base()}{path}")
                return reply.status_code, reply.json()
        try:
            return await within(call(), self._timeout)
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            return None

    _timeout = 3.0

    # -- reads that touch SQLite (run in a thread)
    def _read_sources(self, cfg: dict, today) -> tuple[dict, dict, dict, list[str]]:
        notes: list[str] = []
        scan = self.live.latest_scan()
        sources: dict[tuple, dict] = {}
        excluded: dict[tuple, str] = {}
        if not scan:
            notes.append("No daily scan stored yet: no candidates.")
            return sources, excluded, {}, notes
        notes.append(f"Candidates come from the daily scan of {scan.get('as_of')} (top setups per side, same source as /ideas/top).")
        # F&O ban: stock derivatives only (ideas/ban_gate.py). A list not loaded for today is unknown: F&O stocks are
        # left out with the approval gate's wording (fail closed), never treated as "not banned".
        # On a day the VERIFIED calendar says is not a trading day no new position can be taken, and NSE publishes no
        # list for it, so the gate is not applicable. An unreadable / unverified calendar (None) counts as a trading
        # day: the gate applies (fail closed).
        trading, _note = ban_gate.trading_day(today)
        ban = ban_gate.status(getattr(self.ideas_service, "ban_list", None), today) if trading is not False else None
        if trading is False:
            notes.append(f"F&O ban list: not applicable on {today.isoformat()} (not a trading day per the verified "
                         f"market calendar; no new position can be taken).")
        indices = ban_gate.index_underlyings()
        if ban is not None and not ban["loaded"]:
            notes.append(ban_gate.unknown_reason(ban["date"]) + ": F&O stocks are left out until it is loaded.")
        elif ban is not None and ban.get("basis") == ban_gate.BASIS_PREVIOUS_DAY:
            # user 9 Oct 2026: today's list missing -> the previous trading day's list is used, and said so
            notes.append(f"F&O ban: using the {ban['label']}.")
        from ideas.ideas import cash_short
        sell_ok = cash_short.sell_offered()
        if not sell_ok and scan.get("sell"):   # T-871: the Equity section (picks included) is BUY only
            notes.append("Stock SELL setups are not picked: the Equity section is BUY only (no naked short selling).")
        for side, rows in (("BUY", scan.get("buy") or []), ("SELL", (scan.get("sell") or []) if sell_ok else [])):
            for scan_row in rows:
                symbol = scan_row.get("symbol")
                if not symbol:
                    continue
                block = ban_gate.new_entry_block(ban, symbol, indices) if scan_row.get("fno") else None
                if block:
                    excluded[(symbol, side)] = "F&O ban list" if symbol.upper() in ban["symbols"] else block
                    continue
                src = build_source(scan_row, side, scan_row.get("company"), self.live.daily_bars(symbol), cfg)
                if src is None:
                    excluded[(symbol, side)] = "levels incomplete"
                    continue
                src["backtest"] = backtest_evidence(symbol, src["family"], side, src["fno"], cfg.get("gate_mode"), self.backtest_lookup)
                sources[(symbol, side)] = src
        return sources, excluded, scan, notes

    def _link_ideas(self, state: dict) -> None:
        """Link idea_id for triggered picks from the idea the existing pipeline created (never create one here)."""
        wanted = [r for r in state["rows"].values() if r["triggered_at"] and not r["idea_id"]]
        if wanted:
            for idea in self.live.ideas(limit=500, session=state["session"], events="none"):
                if idea.get("kind") == "OPTION":
                    continue
                for r in wanted:
                    if not r["idea_id"] and idea.get("symbol") == r["symbol"] and idea.get("side") == r["side"]:
                        r["idea_id"] = idea.get("idea_id")
        for r in state["rows"].values():   # R-094: read-only ack from the idea's inbox rows (decided by the person)
            if not r["idea_id"]:
                continue
            try:
                idea = self.live.idea(r["idea_id"], events="compact") or {}
                ids = [e["event_id"] for e in idea.get("events") or [] if e.get("event_id")]
                rows = list(self.live.inbox.get_many(ids).values()) if ids else []
                r["ack"] = ack_from_inbox(rows)
            except Exception:
                _log.warning("picks_ack_read_failed", exc_info=True)

    def _persist(self, state: dict, now: datetime) -> None:
        self._link_ideas(state)
        self.store.save(state, now)

    def _disabled(self, exc: Exception) -> dict:
        return {"as_of": _iso(self.clock()), "session_open": False, "mode": "LIVE", "rules": {}, "counts": {},
                "engine": "UNREACHABLE", "picks": [], "more": [], "events": [],
                "notes": [f"picks.yaml / risk.yaml / ideas.yaml unreadable: {exc}. The board is disabled (fail closed)."]}

    async def view(self) -> dict:
        """T-948: the GET path (/picks, /premarket-plan). Never writes: the worker's latest board while fresh, else the
        same evaluation run on a copy of the board state and saved nowhere (the worker stores the board)."""
        loop = asyncio.get_running_loop()
        try:
            cfg = load_config(*self.paths)
        except PicksConfigError as exc:
            return self._disabled(exc)
        def fresh() -> dict | None:
            now = self.clock()
            for body, at, evaluated in ((self.cached, self.cached_at, self.cached_now),
                                        (self.projected, self.projected_at, self.projected_now)):
                if body and (loop.time() - at < cfg["evaluate_seconds"] or _quiet_hit(evaluated, now)):
                    return body
            return None
        body = fresh()
        if body is not None:
            return body
        # T-2097 (live 29 Oct in session: picks p95 2.4 s): the worker sleeps evaluate_seconds AFTER its evaluation, so
        # its board turns stale exactly when its next evaluation starts, and a read during that evaluation waited for
        # the lock (the worker's whole evaluation) and then ran a second full evaluation of its own: twice the engine
        # reads, twice the wait. An evaluation already running (the worker's, or another read's) now answers it: the
        # read waits for it and serves the board it stores, as fresh as an evaluation of its own would be.
        if self.lock.locked():
            async with self.lock:
                pass
            body = fresh()
            if body is not None:
                return body
        return await self.evaluate(force=True, persist=False)

    # -- one evaluation
    async def evaluate(self, force: bool = False, persist: bool = True) -> dict:
        """One board evaluation. ``persist`` (the worker and direct callers) saves the board; ``persist=False`` (view(),
        T-948) evaluates a copy of the state and writes nothing."""
        import copy
        loop = asyncio.get_running_loop()
        async with self.lock:
            try:
                cfg = load_config(*self.paths)
            except PicksConfigError as exc:
                return self._disabled(exc)
            now = self.clock()
            if not force and self.cached and (loop.time() - self.cached_at < cfg["evaluate_seconds"]
                                              or _quiet_hit(self.cached_now, now)):
                return self.cached
            self._timeout = cfg["engine_timeout"]
            local = now.astimezone(IST)
            session = local.date().isoformat()
            if persist:
                if not self.ready:
                    await asyncio.to_thread(self.store.initialize)
                    self.ready = True
                if self.state is None or self.state["session"] != session:
                    self.state = await asyncio.to_thread(self.store.load, session)
                state = self.state
            elif self.state is not None and self.state["session"] == session:
                state = copy.deepcopy(self.state)   # a read never changes the worker's state
            else:
                state = await asyncio.to_thread(self.store.load, session)
            # T-1641: the one trading-day answer (shared.session): a weekday holiday is not a session, a served
            # special session (Muhurat Sun 8 Nov 2026) is; UNKNOWN / pending days are not (fail closed)
            from ideas.session import MarketSessionEngine
            weekday = bool(MarketSessionEngine().is_market_open_today(local.date()))
            end = session_end_on(cfg, local.date())
            after_end = local.time() >= end
            notes: list[str] = []
            from shared import collector_state
            # T-3520: while the collector rests for the night it is not asked (the board says so, nothing changes)
            rests = collector_state.resting(now, reader="ideas.picks")
            scanner_reply = None if rests else await self.fetch("/scanner")
            scanner = scanner_reply[1] if scanner_reply and scanner_reply[0] == 200 and isinstance(scanner_reply[1], dict) else None
            engine = "RESTING" if rests else "UNREACHABLE" if scanner is None else ("STALE" if scanner.get("stale") else "OK")
            session_open = bool(scanner.get("session_open")) if scanner and engine == "OK" else (
                weekday and (session_open_on(local.date()) or dtime.max) <= local.time() < end)
            sources: dict = {}
            excluded: dict = {}
            if weekday and not (after_end and state["formed_at"] is None):
                sources, excluded, _scan, notes = await asyncio.to_thread(self._read_sources, cfg, local.date())
            elif not weekday:
                notes.append("No session today (weekend or exchange holiday): no board is formed.")
            else:
                notes.append("Session ended before a board was formed today.")
            live: dict[str, dict] = {}
            symbols = {s for s, _ in sources} | {r["symbol"] for r in state["rows"].values()}
            if engine in ("OK", "STALE") and scanner:
                for row in (scanner.get("rising") or []) + (scanner.get("falling") or []):
                    if row.get("symbol") in symbols:
                        live[row["symbol"]] = _live_from(row)
            if engine in ("OK", "STALE") and scanner:
                # The scanner is a whole-engine readiness view. A websocket gap can make that view stale while
                # candidate instruments are already ticking again. Refresh those candidates individually so the
                # board recovers without waiting for every symbol/gap to clear. Per-symbol tick age remains the
                # gate for using a price (refresh_row fails closed when age is missing or too old).
                await self._lookups(cfg, state, sources, symbols, live, refresh=engine == "STALE")
            if engine == "STALE":
                notes.append("data collector scanner is stale; current candidate prices are checked per symbol. "
                             "Missing or aged quotes remain unavailable and cannot trigger a pick.")
            elif engine == "UNREACHABLE":
                notes.append("data collector is unreachable: live price, relative volume, tags and tick age are unavailable; "
                             "picks use the daily-scan fields only and no state changes from live prices.")
                live = {}
            elif engine == "RESTING":
                notes.append("data collector resting until the morning start: picks use the daily-scan fields only and "
                             "no state changes from live prices.")
                live = {}
            index = index_context(scanner, cfg) if engine == "OK" else None
            # an unusable live price makes a candidate "extended"/"invalid" before it is ever listed
            for key, src in list(sources.items()):
                lv = live.get(key[0]) or {}
                px = lv.get("ltp")
                if px is not None and key_row_missing(state, key):
                    s = side_sign(key[1])
                    if s * (px - src["levels"]["stop"]) <= 0:
                        excluded[key] = "INVALID: price already beyond the stop"
                        del sources[key]
                    elif src.get("atr") and s * (px - trigger_level(src["levels"]["entry"], key[1], cfg["buffer_pct"])) / src["atr"] > cfg["max_gap_atr"]:
                        excluded[key] = "INVALID: price already extended beyond the trigger"
                        del sources[key]
            if weekday:
                step(state, sources, {k: v for k, v in excluded.items()}, live, index, now, cfg)
            blocked = sum(1 for r in state["rows"].values() if "RR_BELOW_MIN" in r["blocked_by"] and r["listed"] != "GONE")
            if blocked:
                notes.append(f"{blocked} setup(s) are below the minimum reward:risk {cfg['min_rr']:g} on the {cfg['rr_basis']} basis "
                             "(levels reused from the idea engine unchanged): shown, never picked.")
            gone = [f"{s} ({r})" for (s, _), r in excluded.items()]
            if gone:
                notes.append("Left out: " + ", ".join(gone[:10]))
            if persist:
                await asyncio.to_thread(self._persist, state, now)
            else:
                await asyncio.to_thread(self._link_ideas, state)   # read-only links; saved by the worker's pass
            view = build_view(state, cfg, now=now, session_open=session_open, engine=engine, notes=notes)
            if persist:
                self.cached, self.cached_at, self.cached_now = view, loop.time(), now
            else:
                self.projected, self.projected_at, self.projected_now = view, loop.time(), now
            return view

    async def _lookups(self, cfg: dict, state: dict, sources: dict, symbols: set, live: dict, *, refresh: bool = False) -> None:
        """/indicators for rows missing from the scanner's top lists (ltp, tags) and for closed-bar confirmation."""
        budget = cfg["lookups_max"]
        levels = {}
        for r in state["rows"].values():
            levels[r["symbol"]] = (r["side"], r["levels"]["entry"], r["phase"] == "PRE")
        for (symbol, side), src in sources.items():
            levels.setdefault(symbol, (side, src["levels"]["entry"], True))
        wanted: list[str] = []
        for symbol in sorted(symbols):
            if budget <= 0:
                break
            side, entry, pre = levels.get(symbol, ("BUY", None, False))
            have = live.get(symbol)
            ltp = have.get("ltp") if have else None
            beyond = ltp is not None and entry is not None and side_sign(side) * (ltp - entry) >= 0
            if have is not None and not refresh and not (cfg["confirm_on_close"] and pre and beyond):
                continue
            wanted.append(symbol)
            budget -= 1
        # T-2097: the lookups (at most indicator_lookups_max) run together instead of one after another, so an
        # evaluation waits for the slowest engine answer, not their sum. Which symbols are asked and how each answer
        # lands are unchanged: a symbol's decision reads only its own live row, and the answers apply in symbol order.
        replies = await asyncio.gather(*(self.fetch(f"/indicators/{quote(symbol, safe='')}") for symbol in wanted))
        for symbol, reply in zip(wanted, replies):
            if not reply or reply[0] != 200 or not isinstance(reply[1], dict):
                continue
            price = reply[1].get("price") or {}
            fields = {"ltp": price.get("ltp"), "change_pct": price.get("change_pct"), "rel_volume": None,
                      "tags": price.get("tags") or [], "tick_age_s": price.get("tick_age_s"),
                      "instrument_token": reply[1].get("instrument_token")}
            if refresh:
                live[symbol] = fields
            else:
                live.setdefault(symbol, fields)
            live[symbol]["closed5"] = ((reply[1].get("tf") or {}).get("5m") or {}).get("close")

    async def worker(self, sleep=None) -> None:
        """Supervised loop: evaluate on the configured interval, only around the trading day (reads also evaluate).
        ``sleep`` (T-261) lets the supervisor beat while the loop waits; default ``asyncio.sleep``."""
        sleep = sleep or clk.sleep
        while True:
            interval = 15.0
            try:
                view = await self.evaluate()
                interval = float((view.get("rules") or {}).get("evaluate_seconds") or 0) or self._interval()
            except Exception:   # supervisor logs and restarts on a raise; a bad cycle should not end the worker
                _log.warning("picks_evaluate_failed", exc_info=True)
            await sleep(interval)

    def _interval(self) -> float:
        try:
            return load_config(*self.paths)["evaluate_seconds"]
        except PicksConfigError:
            return 30.0
