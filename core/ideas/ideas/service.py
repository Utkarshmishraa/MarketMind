"""Live idea scanning: official universe, cached daily bars, ranking and the live passes.

The slow pass re-runs the same deterministic equity simulation used by historical replay over the session's closed bars
so far (stable IDs make repeated passes idempotent) and walks the open ideas that keep to their own stored levels. The
fast pass keeps the stream leases, the stop watch and the paper trials; option alerts come from the options alert lane.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx

import shared.session
from shared import memory_trim

from shared.contracts.kite_names import index_root
from ideas import bar_source, runtime_switches
from ideas.candles import fetch_zerodha_batch_quotes
from ideas.ideas import first_sight, ports
from ideas.ideas.bar_reads import PASS_LANE, BarReads
from ideas.ideas.barcache import BarCache, BarCacheStore
from ideas.ideas.daily_refresh import DailyRefresh
from ideas.ideas.equity import daily_contexts, find_setups
from ideas.ideas.idea_commit import EXITS_ONLY, SETTLED_PAST, IdeaCommit
from ideas.ideas.idea_rows import bar_minutes, idea_from_stored
from ideas.ideas.index_targets import index_spots, index_targets
from ideas.ideas.lease_pass import LeasePass
from ideas.ideas.lifecycle import Idea
from ideas.ideas import own_levels
from ideas.ideas.next_up import NextUpScanner
from ideas.ideas.option_lane.live import LiveLane
from shared.contracts.option_contract import Contract
from ideas.ideas.paper_trial_pass import PaperTrialPass
from shared.contracts.ideas_params import load_params
from ideas.ideas.picks_rows import OPEN_STATUSES
from ideas.ideas.stream_leases import StreamLeases
from ideas.ideas.scan import rank_universe
from ideas.ideas.pacing import RateLimiter, next_bar_close, PassTuning
from ideas.ideas.stop_watch import StopWatchPass, stop_watch_incidents
from ideas.ideas.ranking import equity_shortfall
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import simulate_equity
from ideas.ideas.equity import set_instrument_ticks
from ideas.ideas.untracked import UNTRACKED_SWEEP_S, ended_untracked_ideas
from ideas.watch_market import OPTION_EXCHANGES
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_schema import WITHDRAWN
from ideas import clock as clk
from ideas import stage_timing
from ideas.ideas import pass_record

UNIVERSE_SOURCE = "https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
LIVE_SESSIONS = {"ACTIVE", "LATE_SESSION", "CLOSING"}
CREDENTIAL_RETRY_S = float(__import__("os").environ.get("IDEAS_CREDENTIAL_RETRY_SECONDS") or 60)   # R-095: was 300; a login at 08:50 is noticed within a minute


_log = logging.getLogger(__name__)
EQUITY_COMMIT_CHUNK = 16   # T-568: equity symbols per save in the slow pass (~8 s of history requests at 2/s)
BAR_CACHE_FILE = "ideas-bar-cache.sqlite3"   # T-1429: next to the decisions database (decisions state volume)


def _simulate_chunk(inputs: list[tuple[str, list[Bar], list[Bar]]], params: dict) -> list[Idea]:
    """T-4037: one equity chunk's simulation, (symbol, daily bars, 15-minute bars) in order: CPU only, no cache, store or
    loop state, so the slow pass runs it in a worker thread (asyncio.to_thread copies the pass's context: its stage
    timings and lanes)."""
    collected: list[Idea] = []
    for symbol, daily, intraday in inputs:
        sessions = sorted({b.session for b in intraday})[-15:]
        mark = stage_timing.clock()
        collected += simulate_equity(symbol, daily, intraday, 15, sessions, params)
        stage_timing.lap("simulate_equity_s", mark)
    return collected


def _advance_walks(walks: list[tuple[Idea, list[Bar], int, list[Bar] | None]], daily: dict[str, list[Bar]],
                   now: datetime, params: dict) -> list[Idea]:
    """T-1491 / T-4037: each open idea on its own stored levels over the bars given (copied from the cache on the loop),
    in order; the ideas with a new event. CPU only, run in a worker thread. One bad record never stops the walk."""
    moved: list[Idea] = []
    for idea, bars, minutes, spot in walks:
        contexts = () if idea.kind == "OPTION" else daily_contexts(
            idea.symbol, daily.get(idea.symbol) or [], lookback=params["equity"]["breakout"]["lookback_sessions"])
        try:
            if own_levels.advance(idea, bars, minutes, now, params, contexts, spot):
                moved.append(idea)
        except (KeyError, TypeError, ValueError) as exc:   # nothing is saved for it
            _log.warning("idea_own_levels_failed idea_id=%s symbol=%s error=%s", idea.idea_id, idea.symbol,
                         type(exc).__name__)
    return moved


def parse_members(text: str) -> dict[str, dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    members = {r["Symbol"].strip(): {"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(),
                                     "industry": r["Industry"].strip(), "company": r["Company Name"].strip()}
               for r in rows if r.get("Symbol")}
    if len(members) < 500:
        raise ValueError("Official NIFTY Total Market list looks incomplete")
    return members


class IdeasService(BarReads, DailyRefresh, IdeaCommit, StopWatchPass, LeasePass, PaperTrialPass):
    # T-4077: awaited once before the first slow pass (api.py sets the start-up warm's wait); None: no hold
    slow_hold = None

    def __init__(self, settings, manager, watch_market, store: IdeaStore, session_engine=None,
                 ban_list=None, bar_cache_path=None) -> None:
        from ideas.session import MarketSessionEngine
        self.settings, self.manager, self.watch_market, self.store = settings, manager, watch_market, store
        self.sessions = session_engine or MarketSessionEngine()
        self.ban_list = ban_list  # BanListStore | None; None disables the gate (safe default)
        import os
        try:
            rps = max(0.5, float(os.getenv("IDEAS_KITE_HISTORY_RPS", "2.0")))
        except ValueError:
            rps = 2.0
        self.limiter = RateLimiter(rps)
        self.quote_limiter = RateLimiter(1.0)    # Kite quote endpoint: separate budget from history
        self.tuning = PassTuning.from_env()
        # T-1429: the day's closed bars on disk, so a restart starts warm (None = memory only: tests, replay)
        self.bar_store = BarCacheStore(bar_cache_path) if bar_cache_path is not None else None
        # T-3013 / T-2943: one line per pass (stage seconds + heap gauge) next to the decisions database; None = off
        self.pass_log_dir = (Path(bar_cache_path).parent / pass_record.PASS_TIMINGS_DIR
                             if bar_cache_path is not None else None)
        self.cache = BarCache(record=self.bar_store is not None)
        self._bars_restored: date | None = None
        self._restore_lock = asyncio.Lock()
        self.history_calls: dict[str, int] = defaultdict(int)   # T-1429: history (Kite) reads per pass lane
        self.engine_bars = bar_source.default_engine()   # T-1176: underlying bars per ORCHESTRATOR_UNDERLYING_BARS
        self.option_lane = LiveLane(self)   # T-3266: the options alert lane, one task per 1-minute close
        self.next_up = NextUpScanner(self)   # owner 12 Nov 2026: the Desk's Next up shortlist, one task per 5-minute close
        # T-1552 stage 3: where option contracts' intraday bars come from (ideas.option_bars_source, read per pass;
        # default kite_history = the behaviour before stage 3) and the leases that record their stream
        self.option_bars = bar_source.KITE_HISTORY
        self._option_tokens: set[int] = set()
        self._entry_spots: dict = {}   # T-3024: levels._spot_at_entry's settled answers (today's)
        self.stream_leases = StreamLeases()
        self.cache_day: date | None = None
        self.save_lock = asyncio.Lock()          # policy + save of one pass at a time (fetches overlap freely)
        self.lock = asyncio.Lock()
        self.members_cache: tuple[float, dict] | None = None
        self._prev: dict[tuple[str, date], object] = {}
        self._earlier_read: set[tuple[int, date]] = set()   # T-3148: (token, day) whose earlier sessions were read
        self._card_reads_running: dict = {}   # F5: token -> the card-bar read still running in the background
        self._daily_rechecked: dict[str, date] = {}   # T-2638: symbol -> session its overlap was re-read fresh
        self._slow_seen: dict[str, float] = {}
        self._equity_triggers: dict[str, list[tuple[str, float, float]]] = {}   # symbol -> (side, trigger, ATR), today
        self._screen_prices: dict[str, float] = {}   # T-1312: last prices of this slow pass's equity quote screen
        self._stop_crossed: dict[str, str] = {}   # T-939: ACTIVE idea id -> time of the fresh quote that crossed its stop
        # T-1464 / T-1834: one stop-watch incident (one WARN, a summary every STOP_WATCH_REPORT_S, one recovery line)
        self._stop_watch_incidents = stop_watch_incidents()
        self._stop_watch_clean_since: float | None = None   # T-1990: start of the current clean spell (epoch s)
        self.clock = clk.now   # per-instance override for tests; default = the process clock (T-1388)
        self._latencies: list[dict] = []         # entry-event latencies of the current session
        self._latency_day: date | None = None
        self.last_late: list[dict] = []          # T-1249: entries the last save labelled LATE
        self.state = {"state": "IDLE", "phase": None, "done": 0, "total": 0, "error": None,
                      "started_at": None, "finished_at": None, "last_intraday_pass": None,
                      "timeliness": {"target_seconds": self.tuning.latency_target_s, "events": 0},
                      "card_errors": {}, "card_errors_total": 0, "fast_pass_failures": 0}
        # P3: (symbol, stage, error class) already logged today, so a card failing every pass is logged once
        self._card_error_logged: set[tuple[str, str, str]] = set()
        self._card_error_day: date | None = None
        # P4: fast-pass health (worker loop): failures in a row and the time the last pass completed
        self._fast_failures = 0
        self._last_fast_done: datetime | None = None
        self._watch_since: datetime | None = None
        self._sweep_due = 0.0   # T-1886: monotonic time of the next untracked-ideas sweep (worker loop)

    def params(self) -> dict:
        """config/ideas.yaml (load_params). T-1568/T-1719: called on the event loop by every pass and signal; load_params
        parses the YAML once per content (config_cache.parse_yaml, T-1669) and hands each caller its own copy, so
        an edit applies on the next call without a restart. T-2430: the owner's live switches (option_bars_source,
        option_bars_lease_picks; ideas.runtime_switches) are laid over the file's values."""
        return runtime_switches.apply(load_params())

    def last_completed_session(self, now: datetime | None = None) -> date:
        """The newest session whose DAY bar is final. G7 / time-awareness audit #15: today counts only once
        shared.session.bars_final_at(now, day_bars=True) has passed (end of the day's last trading phase, the CM
        post-close 15:50-16:00 in the CAS era, plus the bar settle), not at the official close (15:35): the daily scan
        fired at 15:35 and stored a day bar the post-close session still changed, and refresh_daily then skipped
        today, so ranking and volume used a partial day bar all evening and at the next pre-open. An unverified day
        gives no final time (fail closed: the previous session)."""
        now_ist = (now or clk.now()).astimezone(IST)
        day = now_ist.date()
        schedule = getattr(self.sessions, "schedule", None)
        final = shared.session.bars_final_at(now_ist, schedule, day_bars=True)
        if final is not None and final.astimezone(IST).date() == day and now_ist >= final:
            return day
        day -= timedelta(days=1)
        # T-1641: the previous session from the one schedule reader (a served special session counts; a day the
        # calendar cannot verify counts when it may be a session)
        return shared.session.previous_session(day, schedule=getattr(self.sessions, "schedule", None), inclusive=True)

    async def members(self) -> dict[str, dict]:
        if self.members_cache and clk.monotonic() - self.members_cache[0] < 86400:
            return self.members_cache[1]
        try:
            response = await self.manager.client.get(UNIVERSE_SOURCE, timeout=15, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*", "Referer": "https://niftyindices.com/"})
            response.raise_for_status()
            members = parse_members(response.text)
        except (httpx.HTTPError, ValueError, KeyError):
            cached = await asyncio.to_thread(self.store.latest_scan)   # T-564: SQLite off the event loop
            if cached and cached.get("members"):
                return cached["members"]
            raise
        self.members_cache = (clk.monotonic(), members)
        return members

    async def catalogue(self) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        """Tokens and option contracts of the Kite catalogue. T-1568 (23 Oct: 'ideas/service.py:471 catalogue' blocked
        the decisions loop for 3.2 s): this was rebuilt from all ~90k catalogue rows on the event loop for every signal
        and every pass, although WatchMarket keeps the same row list for an hour. It is now built once per row list,
        in a worker thread, and reused while WatchMarket returns that same list."""
        rows = await self.watch_market.catalogue()
        memo = getattr(self, "_catalogue_memo", None)
        if memo is not None and memo[0] is rows:
            return memo[1]
        built = await asyncio.to_thread(self._build_catalogue, rows)
        self._catalogue_memo = (rows, built)
        return built

    def _build_catalogue(self, rows: list[dict]) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        tokens = {r["symbol"]: r["instrument_token"] for r in rows if r["exchange"] == "NSE" and r["segment"] == "NSE"}
        self.token_names = {r["instrument_token"]: r["symbol"] for r in rows}   # E-008: warnings name the symbol
        # T-876: each stock's own price tick from the same Kite catalogue (no extra request); unknown = 0.05 fallback
        set_instrument_ticks({r["symbol"]: r.get("tick_size") for r in rows
                              if r["exchange"] == "NSE" and r["segment"] == "NSE" and r.get("tick_size")})
        contracts: dict[str, list[Contract]] = defaultdict(list)
        self._option_tokens = {r["instrument_token"] for r in rows if r["exchange"] in OPTION_EXCHANGES}   # T-1552
        for r in rows:
            if r["exchange"] in OPTION_EXCHANGES:   # T-1256: the contract keeps its master exchange (NFO / BFO)
                contracts[r["underlying"]].append(Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                                           date.fromisoformat(r["expiry"]), r["strike"],
                                                           r["option_type"], r["lot_size"], r.get("tick_size"),
                                                           r["exchange"]))
        return tokens, contracts


    async def scan(self, reread_closes: bool = False) -> dict:
        """The daily ranking. T-3186 ``reread_closes``: the morning pass; the F&O names are read first, the pre-open ends it."""
        async with self.lock:
            self.state.update(state="RUNNING", error=None, started_at=clk.now().isoformat())
            try:
                params = self.params()
                members = await self.members()
                tokens, contracts = await self.catalogue()
                target = self.last_completed_session()
                symbols = sorted(s for s in members if s in tokens)
                # T-591: daily bars of every followed index (NIFTY as NIFTY_50, others under their option root)
                index_daily = {t.daily_key: t.token for t in index_targets(params.get("option_levels"))[0]}
                index_daily.setdefault("NIFTY_50", 256265)   # NIFTY daily also feeds the regime / backtest gate
                from ideas.ideas import vix_context
                index_daily.setdefault(vix_context.DAILY_KEY, vix_context.KITE_TOKEN)   # T-495: card VIX context
                order = symbols + list(index_daily)
                if reread_closes:   # the indices and the names ideas act on first: the pre-open may cut the pass short
                    order = list(index_daily) + sorted(symbols, key=lambda s: (not contracts.get(s), s))
                await self.refresh_daily(order, {**tokens, **index_daily}, target, recheck=set(symbols),
                                         reread_closes=reread_closes)
                self.state.update(phase="RANKING")
                contexts = await asyncio.to_thread(self._scan_contexts, symbols, target)   # T-564: off the loop
                ranked = await asyncio.to_thread(rank_universe, contexts, members, params,
                                                 lambda s: contracts.get(s, []))
                scan = {"scan_id": uuid4().hex, "created_at": clk.now().isoformat(),
                        "as_of": target.isoformat(), "mode": "LIVE", "config_version": params["config_version"],
                        # T-3186: a same-evening day close may still be the pre-auction price; said, not hidden
                        "day_close": ("PROVISIONAL" if shared.session.day_close_provisional(target, clk.now())
                                      else "SETTLED"),
                        "algorithm_version": params["algorithm_version"],
                        "universe": {"name": "NIFTY TOTAL MARKET", "source": UNIVERSE_SOURCE, "members": len(members),
                                     "with_current_bars": len(contexts), "missing_tokens": len(members) - len(symbols)},
                        "members": members, **ranked}
                await asyncio.to_thread(self.store.save_scan, scan)
                self.state.update(state="IDLE", phase=None, finished_at=clk.now().isoformat())
                return scan
            except Exception as exc:
                self.state.update(state="FAILED", phase=None, error=f"{type(exc).__name__}: {exc}"[:300],
                                  finished_at=clk.now().isoformat())
                raise

    def _scan_contexts(self, symbols: list[str], target: date) -> dict:
        contexts = {}
        for symbol in symbols:
            bars = self.store.daily_bars(symbol)
            if bars and bars[-1].session == target:
                contexts[symbol] = daily_contexts(symbol, bars)[-1]
        return contexts


    def _daily_many(self, symbols) -> dict[str, list[Bar]]:
        """T-564: {symbol: stored daily bars} in ONE worker-thread call (was one synchronous read per symbol on the
        event loop; with another writer holding the lock each read could freeze the loop for the 30 s busy wait)."""
        return {symbol: self.store.daily_bars(symbol) for symbol in symbols}

    # ── live passes (T-252 / WS-C) ───────────────────────────────────────────────────────────────────────────
    # Why a pass took ~14 minutes (06-trade-analysis 3.7, 03-performance F17): every pass downloaded 15m / 5m / 1m
    # history again for ~235 symbols plus option series, one request at a time through a 2/s limiter (a Kite round
    # trip of 0.5-1 s each, so ~0.9 s per request), then slept 300 s. Now: bars are cached and fetched incrementally;
    # a one-request quote screen decides which symbols can have triggered; armed ideas and near-trigger symbols go
    # first; round trips overlap (the limiter still spaces every request); the slow families run in their own task.


    def _live(self, now: datetime) -> bool:
        return self.sessions.current_session(now).value in LIVE_SESSIONS

    def _exit_window(self, now: datetime) -> bool:
        """G7 #21: exit tracking only, outside LIVE_SESSIONS: the CLOSING_AUCTION phase (F&O still trades) and, after
        the F&O close (schedule FO.close), one slow interval more so the bar ending at the close is read once. A day
        the schedule cannot answer has no CLOSING_AUCTION phase (session engine UNKNOWN): no pass (fail closed)."""
        session = self.sessions.current_session(now).value
        if session == "CLOSING_AUCTION":
            return True
        if session != "POST_MARKET":
            return False
        ist = now.astimezone(IST)
        close = shared.session.resolve_time("FO.close", ist.date(), getattr(self.sessions, "schedule", None))
        if close is None:
            return False
        end = datetime.combine(ist.date(), close, IST) + timedelta(seconds=self.tuning.slow_interval_s)
        return ist < end

    async def _open_idea_ids(self) -> frozenset:
        rows = [row for status in OPEN_STATUSES
                for row in await asyncio.to_thread(self.store.ideas, status, 5000, None, False, 0, "none")]
        return frozenset(r["idea_id"] for r in rows)

    async def _pass_mode(self, now: datetime) -> tuple[str | None, frozenset | None]:
        """('live', None): entries and exits; ('exits', open idea ids): G7 #21, exits of open ideas only; (None, None):
        no pass."""
        if self._live(now):
            return "live", None
        if self._exit_window(now):
            return "exits", await self._open_idea_ids()
        return None, None


    def _load_prev(self, symbol: str, today: date):
        # Require the immediately preceding verified session, not the newest row
        # that happens to exist. Missing history must never reuse older levels.
        if not self.sessions.calendar_verified(today):
            return None
        expected = today - timedelta(days=1)
        for _ in range(20):
            if not self.sessions.calendar_verified(expected):
                return None
            if self.sessions.is_market_open_today(expected):
                break
            expected -= timedelta(days=1)
        else:
            return None
        daily = self.store.daily_bars("NIFTY_50" if symbol == "NIFTY 50" else symbol)
        # T-369: only contexts with a warmed-up ATR (14 sessions) can size anything; earlier ones are unusable
        prev = [c for c in daily_contexts(symbol, daily) if c.session == expected and c.atr is not None] if daily else []
        return prev[-1] if prev else None

    def _prev_context(self, symbol: str, today: date):
        key = (symbol, today)
        if key not in self._prev:
            self._prev[key] = self._load_prev(symbol, today)
        return self._prev[key]

    async def _warm_prev(self, symbols, today: date) -> None:
        """T-564: load the missing previous-session contexts in ONE worker-thread call. 9 Oct 14:04 the watchdog named
        _hot_symbols -> _prev_context -> store.daily_bars: a synchronous read per symbol on the event loop, re-run
        after every restart (the cache is per day, in memory). _prev_context then answers from the cache."""
        missing = [s for s in dict.fromkeys(symbols) if self._prev.get((s, today)) is None]
        if not missing:
            return
        loaded = await asyncio.to_thread(lambda: {s: self._load_prev(s, today) for s in missing})
        for symbol, prev in loaded.items():
            self._prev[(symbol, today)] = prev


    async def slow_pass(self, now: datetime | None = None) -> int:
        """Equity ideas (15m bars of watchlist / active symbols) and intraday option ideas (5m bars of F&O symbols
        with a daily bias). Same simulation as before, on cached incremental bars, in priority order within a
        time budget; symbols not reached this time go first next time."""
        now = now or self.clock()
        mode, open_ids = await self._pass_mode(now)
        if mode is None:
            return 0
        token = EXITS_ONLY.set(open_ids)   # this pass only (reset below, never left on the caller's context)
        try:
            with stage_timing.scope() as stages:   # T-3013: this pass's stage seconds (pass_record line)
                return await self._slow_pass(now, mode, stages)
        finally:
            EXITS_ONLY.reset(token)

    async def _slow_pass(self, now: datetime, mode: str, stages: dict | None = None) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        PASS_LANE.set("slow")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the budget starts
        open_past = await asyncio.to_thread(self.store.open_ids_before, today)   # T-3013 (drop_settled_past)
        settled = SETTLED_PAST.set((today, open_past))
        try:
            return await self._slow_pass_body(now, mode, scan, today, stages if stages is not None else {})
        finally:
            SETTLED_PAST.reset(settled)

    async def _slow_pass_body(self, now: datetime, mode: str, scan: dict, today: date, stages: dict) -> int:
        history_before = self.history_calls["slow"]
        began = clk.monotonic()
        mark = stage_timing.clock()
        deadline = began + self.tuning.slow_budget_s
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = await asyncio.to_thread(self.params)   # two config files read: off the event loop
        self.option_bars = bar_source.option_bars_source(params)   # T-1552
        tokens, _contracts = await self.catalogue()
        start = await asyncio.to_thread(shared.session.fetch_start, today - timedelta(days=21))   # schedule stat: off the loop
        active_ideas = await asyncio.to_thread(self.store.ideas, "ACTIVE", 5000, None, False, 0, "none")
        stage_timing.lap("setup_s", mark)
        # an ACTIVE equity idea needs every bar (its stop / target)
        active_equity = {i["symbol"] for i in active_ideas if i["kind"] != "OPTION"}
        seen = self._slow_seen
        # G7 #21: an exits-only pass visits the symbols of open ideas only (their exits); nothing else can be saved
        watch_set = ((set() if mode == "exits" else set(scan.get("watchlist") or [])) | active_equity) & set(tokens)
        # alert-flow audit 9 Oct 2026: symbols trading at / beyond a setup trigger go right after the active ones (live
        # 8 Oct: equity NEW_IDEA p50 2 h after its bar close, max 5.7 h, because the least recently seen symbol went
        # first in a budget-bound pass). Order only; every symbol is still visited.
        # T-568: ``quiet`` symbols provably cannot open an equity entry on the bar that just closed (no setup, every
        # setup already opened today, or the live price is short of every trigger by more than hot_atr ATR); they
        # are refreshed last (live 9 Oct: 432 watchlist symbols at 2 history requests/s did not fit the 150 s pass).
        mark = stage_timing.clock()
        triggered, quiet = await self._equity_triggered(today, sorted(watch_set - active_equity), params)
        stage_timing.lap("equity_screen_s", mark)
        # at / beyond the trigger first, then the nearest; then the least recently seen
        by_age = lambda s: (0 if s in active_equity else 1 if s in triggered else 2,  # noqa: E731
                            triggered.get(s, 0.0), seen.get(s, 0.0), s)
        watch = sorted(watch_set - quiet, key=by_age)
        background = sorted(watch_set & quiet, key=by_age)
        # T-267 / T-568: equity entries are saved (and stamped) chunk by chunk as their bars arrive, not after the
        # whole equity sweep (live 9 Oct: every entry stamped ~150 s after the pass started, at its budget end)
        mark = stage_timing.clock()
        created = await self._equity_sweep(watch, tokens, start, now, deadline, params)
        stage_timing.lap("equity_urgent_wall_s", mark)
        # T-568: the quiet equity symbols last, within the same budget (still visited; they cannot enter now)
        mark = stage_timing.clock()
        created += await self._equity_sweep(background, tokens, start, now, deadline, params)
        stage_timing.lap("equity_quiet_wall_s", mark)
        mark = stage_timing.clock()
        own_open, own_events = await self._advance_own_levels(now, tokens, params, deadline)   # T-1491
        created += own_events
        stage_timing.lap("own_levels_s", mark)
        # T-3148: last of the pass's reads, so a day's two index series never delay an entry
        await self._warm_earlier_sessions([t.token for t in index_targets(params.get("option_levels"))[0]], today, deadline)
        mark = stage_timing.clock()
        await self._persist_bars(today)
        stage_timing.lap("persist_bars_s", mark)
        history = self.history_calls["slow"] - history_before
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            last_slow_pass_seconds=round(clk.monotonic() - began, 1), slow_symbols=len(watch) + len(background),
            slow_equity_urgent=len(watch), slow_equity_quiet=len(background), slow_equity_triggered=len(triggered),
            slow_history_calls=history, own_levels_open=own_open)
        _log.info("idea_slow_pass seconds=%.1f equity_urgent=%d equity_quiet=%d history_calls=%d",
                  clk.monotonic() - began, len(watch), len(background), history)
        await self._record_pass("slow", now, today, clk.monotonic() - began, stages,
                                {"mode": mode, "equity_urgent": len(watch), "equity_quiet": len(background),
                                 "history_calls": history, "created": created,
                                 "open_past_ideas": len(SETTLED_PAST.get()[1]), "own_levels_open": own_open})
        return created

    async def _advance_own_levels(self, now: datetime, tokens: dict[str, int], params: dict,
                                  deadline: float) -> tuple[int, int]:
        """T-1491: the open ideas that keep to their own stored levels (IdeaStore.own_levels_open, bounded), on the bars
        closed since their last stored event; an idea with a new event is saved. Not through ``_commit``: the budget and
        the duplicate rule decide new entries and would re-decide a stored idea's ``notify``; its stored routing stands.
        A series that cannot be read this pass (failed, or the budget is over) waits for the next pass, never skipping a
        bar. Returns (how many are open, how many alerts the save created). T-3221: every open stock idea of an earlier
        session walks here too (IdeaStore.own_levels_open ``before``), so each ends by its own stop, target or time limit."""
        rows = await asyncio.to_thread(self.store.own_levels_open, before=now.astimezone(IST).date())
        spots = index_spots(params)
        plans: list[tuple[Idea, int, int, int | None, datetime]] = []
        for row in rows:
            try:
                idea = idea_from_stored(row)
                start = shared.session.fetch_start(idea.events[-1].at.astimezone(IST).date())
                # T-3160: an index card is named by its root ("NIFTY"), the catalogue holds no index: no spot series
                target = spots.get(index_root(idea.symbol))
                held = target.token if target else tokens.get(idea.symbol)
                token = held if idea.kind != "OPTION" else int(idea.contract["instrument_token"])
            except (IndexError, KeyError, TypeError, ValueError):
                continue   # an unreadable record or an unknown session: nothing is decided on a guess
            if token is not None:
                plans.append((idea, bar_minutes(idea.family, idea.kind), token, held, start))
        if not plans:
            return len(rows), 0
        interval = {1: "1m", 5: "5m", 15: "15m"}   # an index option idea of the options lane walks 1-minute bars
        requests = [(token, interval[minutes], start) for _, minutes, token, _, start in plans]
        ok = await self._prefetch(requests, now, False, deadline)
        spot_reads = [(held, "5m", start) for idea, _, _, held, start in plans if idea.kind == "OPTION" and held is not None]
        if spot_reads:
            await self._prefetch(spot_reads, now, False, deadline)   # the invalidation exit reads them when present
        daily = await asyncio.to_thread(self._daily_many, sorted({p[0].symbol for p in plans if p[0].kind != "OPTION"}))
        walks = []
        for (idea, minutes, token, held, start), good in zip(plans, ok):   # the loop's cache, copied on the loop
            if good:
                spot = self.cache.bars(held, "5m", start) if idea.kind == "OPTION" and held is not None else None
                walks.append((idea, self.cache.bars(token, interval[minutes], start), minutes, spot))
        # T-4037: the walks (and the daily contexts) are CPU only: a worker thread, never the event loop
        moved = await asyncio.to_thread(_advance_walks, walks, daily, now, params)
        if not moved:
            return len(rows), 0
        async with self.save_lock:
            created = await asyncio.to_thread(self.store.save_ideas, moved, None, None, now,
                                              live_session=now.astimezone(IST).date(),
                                              own_levels=frozenset(i.idea_id for i in moved))
            self._note_latency(self.store.last_save, now)
            await asyncio.to_thread(self._record_outcomes, moved, None)
        return len(rows), len(created)

    async def _record_pass(self, lane: str, now: datetime, today: date, seconds: float, stages: dict,
                           counts: dict) -> None:
        """T-3013 / T-2943: this pass's line in pass-timings/<session>.jsonl (pass_record): wall seconds, the stage
        seconds and counts, and the heap gauge. Measurement only; never fails the pass. T-2943: first the free memory
        glibc holds goes back to the system (shared.memory_trim), and the line says how much that was."""
        trimmed = await asyncio.to_thread(memory_trim.trim)
        if self.pass_log_dir is None:
            return
        heap = {**pass_record.heap_or_marker(self), **trimmed}   # T-3542: a failed gauge is logged and marked
        row = {"at": now.isoformat(), "lane": lane, "seconds": round(seconds, 2),
               "stages": {k: round(v, 3) for k, v in stages.items()}, "counts": counts, "heap": heap}
        await asyncio.to_thread(pass_record.safe_append, self.pass_log_dir, today, row)


    async def _equity_sweep(self, symbols: list[str], tokens: dict[str, int], start: datetime, now: datetime,
                            deadline: float, params: dict) -> int:
        """T-568: 15-minute bars of ``symbols`` (in this order) and their equity simulation, committed every
        ``EQUITY_COMMIT_CHUNK`` symbols so an entry is stamped seconds after its bars arrive. The next chunk's
        requests are already under way while a chunk is simulated and saved; the shared limiter still spaces every
        request, so this changes when entries are saved, never how many requests are made or how fast."""
        if not symbols:
            return 0
        chunks = [symbols[i:i + EQUITY_COMMIT_CHUNK] for i in range(0, len(symbols), EQUITY_COMMIT_CHUNK)]

        def fetch(chunk: list[str]):
            return asyncio.ensure_future(self._prefetch([(tokens[s], "15m", start) for s in chunk], now, False,
                                                        deadline))
        created, pending = 0, fetch(chunks[0])
        try:
            for index, chunk in enumerate(chunks):
                done = await pending
                pending = fetch(chunks[index + 1]) if index + 1 < len(chunks) else None
                ready = [s for s, ok in zip(chunk, done) if ok]
                if not ready:
                    continue
                daily_of = await asyncio.to_thread(self._daily_many, ready)   # T-564
                inputs = []
                for symbol in ready:   # the cache is the loop's: its bars are copied here, on the loop
                    self._slow_seen[symbol] = clk.monotonic()
                    inputs.append((symbol, daily_of[symbol], self.cache.bars(tokens[symbol], "15m", start)))
                # T-4037: the chunk's simulation is CPU only; it runs in a worker thread, so the event loop (the Ideas
                # page's build, every other read) is never held for it. Same function, same inputs, same order.
                collected = await asyncio.to_thread(_simulate_chunk, inputs, params)
                created += await self._commit(collected, now, params)
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
        return created

    async def fast_pass(self, now: datetime | None = None) -> int:
        """The minute pass: the stream leases of open option ideas and positions, the stop watch of ACTIVE option ideas
        (a fresh live quote at or through the stop, shown in ``state.timeliness.stop_watch``), the end of untracked
        trial ideas and the forward paper trials on today's closed 1-minute bars. ``now`` given (tests, manual runs)
        freezes the clock for the whole pass; the worker passes none and the trials then decide on the bars closed by
        the clock. Option alerts come from the options alert lane, its own task per close (ideas/ideas/option_lane)."""
        frozen = now is not None
        now = now or self.clock()
        mode, open_ids = await self._pass_mode(now)
        if mode is None:
            return 0
        token = EXITS_ONLY.set(open_ids)   # this pass only (reset below)
        try:
            return await self._fast_pass(now, frozen)
        finally:
            EXITS_ONLY.reset(token)

    async def _fast_pass(self, now: datetime, frozen: bool) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        PASS_LANE.set("fast")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the pass clock starts
        history_before = self.history_calls["fast"]
        began = clk.monotonic()
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = await asyncio.to_thread(self.params)   # two config files read: off the event loop
        self.option_bars = bar_source.option_bars_source(params)   # T-1552
        tokens, contracts = await self.catalogue()
        await self._renew_stream_leases(today, params)            # T-1552 / T-1553: before the pass reads them
        await self._lease_scan_stocks(today, params, tokens, contracts, scan)   # T-3195: the morning scan's new stocks
        self.state["card_errors"] = {}   # P3: this pass's card failures only
        clock = (lambda: now) if frozen else self.clock
        await self._end_untracked(now)
        ideas_today = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
        await self._stop_watch(ideas_today, clock())
        created = 0
        index_list = [t for t in index_targets(params.get("option_levels"))[0]
                      if t.root == "NIFTY" or contracts.get(t.root)]
        await self._warm_prev([t.symbol for t in index_list], today)   # T-564: the daily-bar reads off the loop
        try:   # T-2960 / T-2965 / T-2782: a failure is the trials' alone
            session_start = await asyncio.to_thread(shared.session.fetch_start, today)   # schedule stat: off the loop
            created = await self._paper_trials(clock(), index_list, contracts, session_start,
                                               began + self.tuning.fast_budget_s, params, EXITS_ONLY.get())
        except Exception as exc:   # noqa: BLE001 - P3: the trials do nothing this pass, the pass carries on
            self._card_failed("PAPER_TRIALS", "paper_trial", exc, today)
        await self._persist_bars(today)
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            fast_history_calls=self.history_calls["fast"] - history_before,
            last_fast_pass_seconds=round(clk.monotonic() - began, 1), requests_granted=self.limiter.granted,
            cache=self.cache.stats(),
            bar_source=self.engine_bars.report() if self.engine_bars is not None else None,   # T-1176
            option_bars_source=self.option_bars, stream_leases=dict(self.stream_leases.counters))   # T-1552
        view = self.state["timeliness"]
        _log.info("idea_fast_pass seconds=%.1f history_calls=%d", view["last_fast_pass_seconds"],
                  view["fast_history_calls"])
        await self._record_pass("fast", now, today, view["last_fast_pass_seconds"], {},
                                {"history_calls": view["fast_history_calls"], "created": created})
        return created


    def _equity_setup_levels(self, symbol: str, today: date) -> list[tuple] | None:
        """(side, trigger, ATR, family) of the equity setups the previous session defined for ``symbol`` (the same
        find_setups on the same prior context simulate_equity uses; cached for the day). [] = no setup, so no equity
        entry is possible today; None (T-568) = could not be decided, which never counts as "no setup"."""
        if symbol not in self._equity_triggers:
            levels: list[tuple] | None = []
            try:
                daily = self.store.daily_bars(symbol)
                prior = [c for c in daily_contexts(symbol, daily) if c.session < today] if daily else []
                if prior:
                    setups = find_setups(prior[-1], self.params())
                    if setups and not prior[-1].atr:
                        levels = None
                    else:
                        levels = [(s.side, s.trigger, prior[-1].atr, s.family) for s in setups]
            except Exception:  # noqa: BLE001 - unknown, never "no setup"
                levels = None
            self._equity_triggers[symbol] = levels
        return self._equity_triggers[symbol]

    async def _equity_triggered(self, today: date, symbols: list[str],
                                params: dict) -> tuple[dict[str, float], set[str]]:
        """({triggered symbol: ATR short of its nearest open trigger, 0 = at / beyond}, quiet) among watchlist
        ``symbols``. Alert-flow audit 9 Oct 2026: ``triggered`` = the live price
        is at / beyond a setup trigger or within ``hot_atr`` ATR of it (one batch quote per slow pass, at most 450
        instruments per request; Kite /quote allows 500, https://kite.trade/docs/connect/v3/market-quotes/ read 10 Oct
        2026). T-568: ``quiet`` = no equity entry can be made on the bar that just closed: no setup today, every
        setup already opened today (one idea per setup and session), or a known price short of every open trigger by
        more than ``hot_atr`` ATR (an entry needs the trigger bar's CLOSE beyond the trigger, ideas/equity.py
        find_trigger, and the quote is read ``bar_settle_s`` after that close). Work order only: no level, trigger or
        threshold changes. A symbol without a quote or with undecidable setups is never quiet; an unavailable quote,
        or the quote screen switched off (IDEAS_QUOTE_SCREEN), gives two empty sets: the old order exactly."""
        self._screen_prices = {}
        if not self.tuning.quote_screen or not symbols:
            return {}, set()
        prices: dict[str, float] = {}
        port = ports.quotes()   # T-1389: a sandbox run's recorded screen; None = the live Kite batch quote
        try:
            key, access = (None, None) if port is not None else self.manager.zerodha_credentials()
            for start in range(0, len(symbols), 450):
                names = [f"NSE:{s}" for s in symbols[start:start + 450]]
                rows = await (port.batch_quotes(names) if port is not None else fetch_zerodha_batch_quotes(
                    self.manager.client, self.settings.zerodha_api_base_url, key, access, names))
                prices.update({r["symbol"]: r["last_price"] for r in rows if r.get("last_price")})
        except Exception as exc:  # noqa: BLE001 - ordering aid only
            _log.warning("idea_equity_quote_screen_failed error=%s", type(exc).__name__)
            return {}, set()
        if not prices:
            return {}, set()
        self._screen_prices = prices   # T-1339: the live price a 'missed' equity row quotes (no new call)
        today_iso = today.isoformat()
        stored = await asyncio.to_thread(self.store.ideas, None, 5000, today_iso, False, 0, "none")
        opened: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for item in stored:
            if item.get("kind") == "EQUITY" and item.get("opened_session") == today_iso and item.get("status") != WITHDRAWN:
                opened[item["symbol"]].add((item.get("side"), item.get("family")))
        # daily indicator work for a few hundred symbols (first pass of the day, then cached): off the event loop
        levels = await asyncio.to_thread(lambda: {s: self._equity_setup_levels(s, today) for s in symbols})
        short = equity_shortfall({s: v for s, v in levels.items() if v and s in prices}, prices, opened)
        triggered = {s: max(0.0, d) for s, d in short.items() if d <= self.tuning.hot_atr}
        quiet = set()
        for symbol, rows in levels.items():
            if rows is None or symbol in triggered:
                continue
            open_rows = [r for r in rows if len(r) < 4 or (r[0], r[3]) not in opened.get(symbol, ())]
            if not open_rows or symbol in short:     # no open setup, or priced and short of every open trigger
                quiet.add(symbol)
        return triggered, quiet


    def alert_latency_view(self, now: datetime | None = None) -> dict:
        """T-2402 (owner 2 Nov 2026: "alerts reach half an hour or an hour later"): bar close -> on the Desk, per group,
        over the idea rows of the trading session ``now`` belongs to (shared.session.session_of: off-market and at
        night the last session's numbers, labelled with ``in_session`` false). Read from the inbox rows themselves, so
        a restart does not reset it (the in-memory timeliness block does). An unverified day: state UNKNOWN, no
        numbers (fails closed). The lead's live check: ``all.p90_seconds`` < target in session."""
        from ideas.inbox import latency_summary
        now = now or self.clock()
        sched = getattr(self.sessions, "schedule", None) or shared.session.load()
        session = shared.session.session_of(now, sched)
        if session is None:
            return {"state": "UNKNOWN", "session": None, "in_session": False,
                    "note": "the trading calendar cannot say which session this is"}
        since = datetime.combine(session, datetime.min.time(), IST).astimezone(timezone.utc).isoformat()
        out = latency_summary(self.store.inbox.latency_rows(since), self.tuning.latency_target_s)
        out.update(state="OK", session=session.isoformat(), in_session=bool(sched.in_continuous(now, "CM_CAS")))
        # finding 9: the Desk figure above leaves out what never reached the Desk as an entry; this one does not
        with self.store.connect() as conn:
            rows = first_sight.first_sight_rows(conn, session.isoformat(), self.store.mode)
        out["first_sight"] = first_sight.first_sight_latency(rows, self.tuning.latency_target_s)
        return out


    async def _end_untracked(self, now: datetime) -> int:
        """Persist ``ended_untracked_ideas`` under the same writer lock as idea commits; terminal rows never re-enter
        a pass."""
        schedule = getattr(self.sessions, "schedule", None)
        async with self.save_lock:
            ended = await asyncio.to_thread(ended_untracked_ideas, self.store, now, schedule, self.params(),
                                            self._outcome_bars)
            if not ended:
                return 0
            today = now.astimezone(IST).date()
            await asyncio.to_thread(lambda: self.store.save_ideas(ended, detected_at=now, live_session=today))
            _log.info("idea_untracked_ended count=%d", len(ended))
            return len(ended)


    def start_option_lane(self, at: datetime) -> asyncio.Future | None:
        """T-3266 (owner 8 Nov 2026): the options alert lane for the close before ``at``, its own task beside the fast
        pass, one at a time (ideas/ideas/option_lane/live.py)."""
        return self.option_lane.start(at)


    def _card_failed(self, symbol: str, stage: str, exc: BaseException, today: date) -> None:
        """P3 (23 Oct 13:27-14:06: one NIFTY INDEX_PLAN ValueError aborted every fast pass for 39 minutes): one card's
        exception is recorded in ``state.card_errors`` (this pass) and counted; it is logged once per symbol, stage and
        error class per day. The card does nothing this pass (nothing saved, withdrawn or approvable: fail closed)."""
        if self._card_error_day != today:
            self._card_error_day, self._card_error_logged = today, set()
        reason = f"{stage}: {type(exc).__name__}: {exc}"[:300]
        errors = self.state.setdefault("card_errors", {})
        errors[symbol] = f"{errors[symbol]}; {reason}"[:600] if symbol in errors else reason
        self.state["card_errors_total"] = self.state.get("card_errors_total", 0) + 1
        key = (symbol, stage, type(exc).__name__)
        if key not in self._card_error_logged:
            self._card_error_logged.add(key)
            _log.warning("idea_card_failed symbol=%s stage=%s error=%s", symbol, stage, reason, exc_info=exc)


    def _credentials_ready(self) -> bool:
        key, access = self.manager.zerodha_credentials()
        if not key or not access:
            self.state.update(error="Kite credentials unavailable; idea scanning paused")
            return False
        return True

    async def worker(self, beat: Callable[[], None] | None = None) -> None:
        """Daily scan after the close (or when stale), the fast loop (leases, stop watch, paper trials) and, as its own task, the
        slow loop (equity 15m families and the ideas on their own stored levels). T-267: each fast pass starts ``bar_settle_s`` after a
        1-minute bar close (it used to sleep a fixed 15 s after a pass of up to 75 s, so a bar closing just after a
        pass started waited ~90 s for the next one); a pass that overran a close starts again at once.

        T-261: ``beat`` is the supervisor heartbeat. The fast loop beats before and after each pass and at least every
        30 s while it waits, so a hung scan or pass stops the beats and /health/ready reports the worker stale. The slow
        loop never beats (it must not mask a hung fast loop)."""
        beat = beat or (lambda: None)

        async def wait(seconds: float) -> None:
            remaining = max(0.0, seconds)
            beat()
            while remaining > 0:
                step = min(30.0, remaining)
                await clk.sleep(step)
                remaining -= step
                beat()

        slow = asyncio.create_task(self._slow_loop())
        self._watch_since = self.clock()   # P4: the stall clock starts with the worker
        try:
            while True:
                beat()
                await self._sweep_untracked()
                if not self._credentials_ready():
                    await wait(CREDENTIAL_RETRY_S)
                    continue
                try:
                    latest = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
                    if self.closes_reread_due(latest):   # T-3186: Kite's corrected closes, before the pre-open
                        await self.scan(reread_closes=True)
                        beat()
                    elif not latest or latest.get("as_of") != self.last_completed_session(self.clock()).isoformat():
                        await self.scan()
                        beat()
                    started = self.clock()
                    self.next_up.start(started)   # (T-4012: the options lane has its own loop, option_lane_worker)   # the Next up shortlist, its own task per 5-minute close
                    await self._run_fast()
                    if self.state.get("state") != "FAILED":
                        self.state["error"] = None
                except Exception as exc:
                    self.state.update(error=f"{type(exc).__name__}: {exc}"[:300])
                    await wait(max(self.tuning.cycle_sleep_s, 30))
                    continue
                # the next pass starts on the first bar close after this one STARTED (+ settle): at once if this
                # pass overran that close, so an overrun never costs a whole minute
                due = next_bar_close(started, 1) + timedelta(seconds=self.tuning.bar_settle_s)
                await wait((due - self.clock()).total_seconds())
        finally:
            slow.cancel()

    async def option_lane_worker(self, beat: Callable[[], None] | None = None) -> None:
        """T-4012 (owner 19 Nov 2026: alert time 113 s at p95 against 10 s): the options lane's OWN loop. It starts
        ``bar_settle_s`` after every 1-minute bar close and nothing else sets its time: before, ``worker`` started it only
        when its loop came round, behind the scan check and the previous fast pass (a pass of up to ``fast_budget_s`` that
        overran a close started the lane for that close late). The lane's pass is its own task (LiveLane.start): a run
        still going is left to finish, as before. The heartbeat beats at least every 30 s while it waits."""
        beat = beat or (lambda: None)
        while True:
            beat()
            due = next_bar_close(self.clock(), 1) + timedelta(seconds=self.tuning.bar_settle_s)
            while (left := (due - self.clock()).total_seconds()) > 0:
                await clk.sleep(min(30.0, left))
                beat()
            if self._credentials_ready():
                self.start_option_lane(self.clock())

    async def _sweep_untracked(self) -> None:
        """T-1886: end untracked ideas at most every UNTRACKED_SWEEP_S, before the credentials check: the sweep needs
        no Kite, and off-market (weekend, holiday, no login) no pass runs that would otherwise end them."""
        if clk.monotonic() < self._sweep_due:
            return
        self._sweep_due = clk.monotonic() + UNTRACKED_SWEEP_S
        try:
            await self._end_untracked(self.clock())
        except Exception as exc:  # noqa: BLE001 - shown in state and logged; the worker loop keeps running
            _log.warning("idea_untracked_sweep_failed %s: %s", type(exc).__name__, exc)
            self.state.update(error=f"untracked sweep: {type(exc).__name__}: {exc}"[:300])

    async def _run_fast(self) -> int:
        """One fast pass with its P4 health bookkeeping: an exception counts one failure in a row (and is re-raised to
        the worker loop as before); a pass that returns resets the count and is the last completed pass."""
        try:
            created = await self.fast_pass()
        except Exception:
            self._fast_failures += 1
            self.state["fast_pass_failures"] = self._fast_failures
            raise
        self._fast_failures = 0
        self.state["fast_pass_failures"] = 0
        self._last_fast_done = self.clock()
        return created

    def fast_pass_degraded(self, now: datetime | None = None) -> dict | None:
        """P4: None when the fast pass is healthy, else why it is DEGRADED (the supervisor's ``ideas_fast_pass``
        check, read by /health/ready, /api/ideas/system/status and the watchdog): ``degraded_after`` failed passes in a
        row, or in session no pass completed for ``stall_s`` (counted from the last completed pass, or from the
        worker start when none has completed yet). Health only; nothing here changes an idea or a gate."""
        now = now or self.clock()
        if self._fast_failures >= self.tuning.degraded_after:
            return {"reason": f"{self._fast_failures} fast passes in a row failed",
                    "consecutive_failures": self._fast_failures, "error": self.state.get("error")}
        since = self._last_fast_done or self._watch_since
        if since is not None and self._live(now):
            idle = (now - since).total_seconds()
            if idle > self.tuning.stall_s:
                return {"reason": f"no fast pass completed for {round(idle)} s in session",
                        "seconds_since_pass": round(idle, 1), "error": self.state.get("error")}
        return None

    async def _slow_loop(self) -> None:
        minutes = max(1, round(self.tuning.slow_interval_s / 60))
        # T-4077 (16-17 Nov restarts: 10-17 s Ideas refreshes while the start-up warm, the first slow pass and the
        # bar-cache restore all ran at once): the first slow pass waits until the start-up warm is over (its own bound,
        # 20 s); the fast pass's restore runs first meanwhile. None (tests, warm off): no hold.
        if self.slow_hold is not None:
            await self.slow_hold()
        while True:
            started = self.clock()
            if self._credentials_ready():
                try:
                    await self.slow_pass()
                except Exception as exc:
                    self.state.update(error=f"slow pass: {type(exc).__name__}: {exc}"[:300])
            # T-267: start on the bar-close grid (default every 5-minute close, which includes the 15-minute ones)
            # instead of 300 s after the pass ended (a 150 s pass + 300 s pause = a 7.5-minute cycle, unaligned).
            # T-568: the next pass is due on the first close after this pass STARTED (+ settle), as in the fast loop:
            # a pass that overran a close starts again at once instead of skipping that close for a whole interval.
            due = next_bar_close(started, minutes) + timedelta(seconds=self.tuning.bar_settle_s)
            await clk.sleep(max(0.0, (due - self.clock()).total_seconds()))
