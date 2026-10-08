"""Live idea scanning: official universe, cached daily bars, ranking and intraday idea generation.

Intraday passes re-run the same deterministic simulation used by historical replay over the
session's closed bars so far; stable IDs make repeated passes idempotent.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import time
import logging
from collections import defaultdict
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import httpx

from orchestrator.candles import fetch_zerodha_batch_quotes, fetch_zerodha_candles
from orchestrator.ideas import backtest_gate, ban_gate
from orchestrator.ideas.barcache import BarCache
from orchestrator.ideas.equity import daily_contexts
from orchestrator.ideas.evidence import compute_outcome, entry_event
from orchestrator.ideas.lifecycle import Idea, IdeaEvent
from orchestrator.ideas.options import Contract, option_bias
from orchestrator.ideas.messages import render_index_levels
from orchestrator.ideas.params import load_params
from orchestrator.ideas.policy import (STAGED_FAMILIES, apply_notification_budget, apply_staged_budget,
                                       silence_duplicate_options)
from orchestrator.ideas.scan import rank_universe
from orchestrator.ideas.staged import (choose_staged_contract, find_breakout_at, find_watch, first_stage,  # noqa: F401
                                       index_levels, simulate_staged)
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.simulate import session_close_at, simulate_equity, simulate_options
from orchestrator.ideas.store import ABSENT_REASON, WITHDRAWN, IdeaStore, rekey_idea, successor_id

UNIVERSE_SOURCE = "https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
LIVE_SESSIONS = {"OPENING", "ACTIVE", "LATE_SESSION", "CLOSING"}
CREDENTIAL_RETRY_S = float(__import__("os").environ.get("IDEAS_CREDENTIAL_RETRY_SECONDS") or 60)   # R-095: was 300; a login at 08:50 is noticed within a minute


_log = logging.getLogger(__name__)
STAGED_SIDES = {"STAGED_BREAKOUT": "CE", "STAGED_BREAKDOWN": "PE"}   # staged family -> option side (T-361)
ARMED_STATUSES = {"APPROACHING", "WATCH", "PENDING", "ACTIVE"}   # an idea that can still produce an event
IDEA_ENTRY_EVENTS = {"IDEA", "ACTIVATED", "NEW_IDEA"}


class RateLimiter:
    """The one authority on Kite history request spacing: every request, from any task, waits here, so concurrency
    in the passes can only overlap round trips, never exceed ``per_second``. Non-urgent callers (the slow pass) yield
    to urgent ones (the fast pass), so a slow sweep cannot delay an entry trigger."""

    def __init__(self, per_second: float) -> None:
        self.interval, self.next_at, self.lock = 1 / per_second, 0.0, asyncio.Lock()
        self.urgent = 0
        self.granted = 0

    async def wait(self, urgent: bool = True) -> None:
        if urgent:
            self.urgent += 1
        else:
            while self.urgent:
                await asyncio.sleep(self.interval / 2)
        try:
            async with self.lock:
                now = time.monotonic()
                if now < self.next_at:
                    await asyncio.sleep(self.next_at - now)
                    now = time.monotonic()
                # spacing counts from the actual grant: a stalled event loop can never cause a catch-up burst
                self.next_at = now + self.interval
                self.granted += 1
        finally:
            if urgent:
                self.urgent -= 1


@dataclass(frozen=True)
class PassTuning:
    """Timing knobs of the live passes (environment variables, documented defaults; none changes a level, target,
    stop or threshold). The history rate itself stays IDEAS_KITE_HISTORY_RPS (default 2.0/s, the Kite-safe value)."""
    concurrency: int = 4              # overlapping history requests (the limiter still spaces every one of them)
    fast_budget_s: float = 75.0       # a fast pass stops starting new symbols after this long
    slow_budget_s: float = 150.0
    cycle_sleep_s: float = 15.0       # pause between fast passes
    slow_interval_s: float = 300.0    # equity 15m / intraday option 5m families
    latency_target_s: float = 90.0    # entry trigger recorded within this long after its bar closed
    hot_atr: float = 0.25             # a symbol this near (or beyond) the previous-day level gets 1-minute bars each pass
    cold_refresh_s: float = 900.0     # a cold symbol is still re-checked at least this often (safety net)
    quote_screen: bool = True         # one batch quote per fast pass decides which symbols are hot

    @classmethod
    def from_env(cls, environ=None) -> "PassTuning":
        import os
        env = environ if environ is not None else os.environ

        def number(name: str, default: float, minimum: float) -> float:
            try:
                return max(minimum, float(env.get(name, default)))
            except (TypeError, ValueError):
                return default
        return cls(concurrency=int(number("IDEAS_FETCH_CONCURRENCY", cls.concurrency, 1)),
                   fast_budget_s=number("IDEAS_FAST_BUDGET_SECONDS", cls.fast_budget_s, 5),
                   slow_budget_s=number("IDEAS_SLOW_BUDGET_SECONDS", cls.slow_budget_s, 10),
                   cycle_sleep_s=number("IDEAS_CYCLE_SLEEP_SECONDS", cls.cycle_sleep_s, 1),
                   slow_interval_s=number("IDEAS_SLOW_INTERVAL_SECONDS", cls.slow_interval_s, 30),
                   latency_target_s=number("IDEAS_LATENCY_TARGET_SECONDS", cls.latency_target_s, 10),
                   hot_atr=number("IDEAS_HOT_ATR", cls.hot_atr, 0.1),
                   cold_refresh_s=number("IDEAS_COLD_REFRESH_SECONDS", cls.cold_refresh_s, 60),
                   quote_screen=str(env.get("IDEAS_QUOTE_SCREEN", "true")).lower() in {"1", "true", "yes"})


def idea_from_stored(data: dict) -> Idea:
    """A stored idea (``IdeaStore.ideas`` dict) as an engine ``Idea``, so the notification budget and duplicate
    silencing see the whole day, not only the symbols this pass re-simulated."""
    names = {f.name for f in fields(Idea)}
    skip = {"events", "silent_events", "opened_session", "entry_at"}
    events = [IdeaEvent(e["event_id"], data["idea_id"], e["type"], datetime.fromisoformat(e["at"]), e["price"],
                        e.get("detail") or {}) for e in data.get("events") or []]
    return Idea(**{k: v for k, v in data.items() if k in names and k not in skip},
                opened_session=date.fromisoformat(data["opened_session"]),
                entry_at=datetime.fromisoformat(data["entry_at"]), events=events,
                silent_events=set(data.get("silent_events") or []))


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))], 1)


def parse_members(text: str) -> dict[str, dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    members = {r["Symbol"].strip(): {"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(),
                                     "industry": r["Industry"].strip(), "company": r["Company Name"].strip()}
               for r in rows if r.get("Symbol")}
    if len(members) < 500:
        raise ValueError("Official NIFTY Total Market list looks incomplete")
    return members


def to_bars(candles) -> list[Bar]:
    return [Bar(c.open_time.astimezone(IST), c.open, c.high, c.low, c.close, c.volume) for c in candles if c.is_closed]


class IdeasService:
    def __init__(self, settings, manager, watch_market, store: IdeaStore, session_engine=None,
                 ban_list=None) -> None:
        from orchestrator.session import MarketSessionEngine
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
        self.cache = BarCache()
        self.cache_day: date | None = None
        self.save_lock = asyncio.Lock()          # policy + save of one pass at a time (fetches overlap freely)
        self.lock = asyncio.Lock()
        self.members_cache: tuple[float, dict] | None = None
        self._prev: dict[tuple[str, date], object] = {}
        self._slow_seen: dict[str, float] = {}
        self._staged_seen: dict[str, float] = {}
        self._started_at = time.monotonic()
        self.clock = lambda: datetime.now(timezone.utc)   # injectable for tests
        self._latencies: list[dict] = []         # entry-event latencies of the current session
        self._latency_day: date | None = None
        self.state = {"state": "IDLE", "phase": None, "done": 0, "total": 0, "error": None,
                      "started_at": None, "finished_at": None, "last_intraday_pass": None,
                      "timeliness": {"target_seconds": self.tuning.latency_target_s, "events": 0}}

    def params(self) -> dict:
        return load_params()

    def last_completed_session(self, now: datetime | None = None) -> date:
        now_ist = (now or datetime.now(timezone.utc)).astimezone(IST)
        day = now_ist.date()
        # T-360: today is complete once its official close is known (schedule: 15:30 pre-CAS, 15:35 CAS era)
        if self.sessions.is_market_open_today(day) and now_ist >= session_close_at(day):
            return day
        day -= timedelta(days=1)
        for _ in range(15):
            if self.sessions.is_market_open_today(day) or not self.sessions.calendar_verified(day):
                if day.weekday() < 5:
                    return day
            day -= timedelta(days=1)
        return day

    async def members(self) -> dict[str, dict]:
        if self.members_cache and time.monotonic() - self.members_cache[0] < 86400:
            return self.members_cache[1]
        try:
            response = await self.manager.client.get(UNIVERSE_SOURCE, timeout=15, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*", "Referer": "https://niftyindices.com/"})
            response.raise_for_status()
            members = parse_members(response.text)
        except (httpx.HTTPError, ValueError, KeyError):
            cached = self.store.latest_scan()
            if cached and cached.get("members"):
                return cached["members"]
            raise
        self.members_cache = (time.monotonic(), members)
        return members

    async def catalogue(self) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        rows = await self.watch_market.catalogue()
        tokens = {r["symbol"]: r["instrument_token"] for r in rows if r["exchange"] == "NSE" and r["segment"] == "NSE"}
        contracts: dict[str, list[Contract]] = defaultdict(list)
        for r in rows:
            if r["exchange"] == "NFO":
                contracts[r["underlying"]].append(Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                                           date.fromisoformat(r["expiry"]), r["strike"],
                                                           r["option_type"], r["lot_size"]))
        return tokens, contracts

    async def _history(self, token: int, interval: str, start: datetime, end: datetime,
                       urgent: bool = True) -> list[Bar]:
        key, access = self.manager.zerodha_credentials()
        await self.limiter.wait(urgent)
        candles = await fetch_zerodha_candles(client=self.manager.client, api_base=self.settings.zerodha_api_base_url,
                                              api_key=key, access_token=access, instrument_token=token,
                                              interval=interval, from_dt=start, to_dt=end)
        return to_bars(candles)

    async def _bars(self, token: int, interval: str, start: datetime, now: datetime, urgent: bool = True) -> list[Bar]:
        """Closed bars from ``start`` to ``now``: from the cache, asking Kite only for bars that can have closed since
        the last cached one (nothing at all when none can have). ADR-10: a pass no longer re-downloads a session."""
        window = self.cache.fetch_window(token, interval, start, now)
        if window is not None:
            fresh = await self._history(token, interval, window[0], window[1], urgent)
            self.cache.merge(token, interval, start, fresh, replace=window[0] == start)
        return self.cache.bars(token, interval, start)

    async def _prefetch(self, requests: list[tuple[int, str, datetime]], now: datetime, urgent: bool,
                        deadline: float | None = None) -> list[bool]:
        """Fetch many (token, interval, start) series with bounded concurrency. Returns per request whether its bars
        are now in the cache; a failed or not-attempted (deadline) request is False and the pass skips that symbol.
        The shared limiter spaces every request, so this only overlaps round-trip time. A rejected Kite token aborts."""
        done = [False] * len(requests)
        gate = asyncio.Semaphore(self.tuning.concurrency)
        fatal: list[BaseException] = []

        async def one(index: int) -> None:
            token, interval, start = requests[index]
            async with gate:
                if deadline is not None and time.monotonic() > deadline:
                    return
                try:
                    await self._bars(token, interval, start, now, urgent)
                    done[index] = True
                except PermissionError as exc:
                    fatal.append(exc)
                except Exception as exc:   # one bad symbol never stops the pass
                    _log.warning("idea_history_failed token=%s interval=%s error=%s", token, interval,
                                 type(exc).__name__)

        await asyncio.gather(*(one(i) for i in range(len(requests))))
        if fatal:
            raise fatal[0]
        return done

    async def refresh_daily(self, symbols: list[str], tokens: dict[str, int], target: date) -> None:
        self.state.update(phase="DAILY_BARS", done=0, total=len(symbols))
        end = session_close_at(target)          # T-360: schedule-driven (official close known)
        for symbol in symbols:
            last = self.store.last_daily_session(symbol)
            if not last or last < target:
                start_day = last + timedelta(days=1) if last else target - timedelta(days=450)
                start = datetime.combine(start_day, datetime.strptime("09:15", "%H:%M").time(), IST)
                bars = await self._history(tokens[symbol], "day", start, end)
                self.store.upsert_daily_bars(symbol, [b for b in bars if b.session <= target])
            self.state["done"] += 1

    async def scan(self) -> dict:
        async with self.lock:
            self.state.update(state="RUNNING", error=None, started_at=datetime.now(timezone.utc).isoformat())
            try:
                params = self.params()
                members = await self.members()
                tokens, contracts = await self.catalogue()
                target = self.last_completed_session()
                symbols = sorted(s for s in members if s in tokens)
                await self.refresh_daily(symbols + ["NIFTY_50"], {**tokens, "NIFTY_50": 256265}, target)
                self.state.update(phase="RANKING")
                contexts = {}
                for symbol in symbols:
                    bars = self.store.daily_bars(symbol)
                    if bars and bars[-1].session == target:
                        contexts[symbol] = daily_contexts(symbol, bars)[-1]
                ranked = await asyncio.to_thread(rank_universe, contexts, members, params,
                                                 lambda s: contracts.get(s, []))
                scan = {"scan_id": uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(),
                        "as_of": target.isoformat(), "mode": "LIVE", "config_version": params["config_version"],
                        "algorithm_version": params["algorithm_version"],
                        "universe": {"name": "NIFTY TOTAL MARKET", "source": UNIVERSE_SOURCE, "members": len(members),
                                     "with_current_bars": len(contexts), "missing_tokens": len(members) - len(symbols)},
                        "members": members, **ranked}
                self.store.save_scan(scan)
                self.state.update(state="IDLE", phase=None, finished_at=datetime.now(timezone.utc).isoformat())
                return scan
            except Exception as exc:
                self.state.update(state="FAILED", phase=None, error=f"{type(exc).__name__}: {exc}"[:300],
                                  finished_at=datetime.now(timezone.utc).isoformat())
                raise

    # ── live passes (T-252 / WS-C) ───────────────────────────────────────────────────────────────────────────
    # Why a pass took ~14 minutes (06-trade-analysis 3.7, 03-performance F17): every pass downloaded 15m / 5m / 1m
    # history again for ~235 symbols plus option series, one request at a time through a 2/s limiter (a Kite round
    # trip of 0.5-1 s each, so ~0.9 s per request), then slept 300 s. Now: bars are cached and fetched incrementally;
    # a one-request quote screen decides which symbols can have triggered; armed ideas and near-trigger symbols go
    # first; round trips overlap (the limiter still spaces every request); the slow families run in their own task.

    def _reset_day(self, today: date) -> None:
        if self.cache_day != today:
            self.cache.clear()
            self._prev.clear()
            self._slow_seen.clear()
            self._staged_seen.clear()
            self._started_at = time.monotonic()
            self.cache_day = today

    def _live(self, now: datetime) -> bool:
        return self.sessions.current_session(now).value in LIVE_SESSIONS

    def _ban_today(self, today: date) -> dict | None:
        """Today's F&O ban status (ideas/ban_gate.py: unloaded = unknown, never "not banned"); shown in state."""
        ban = ban_gate.status(self.ban_list, today)
        if ban is not None:
            unknown = None if ban["loaded"] else ban_gate.unknown_reason(ban["date"])
            if unknown and (self.state.get("ban_list") or {}).get("unknown") != unknown:
                _log.warning("idea_ban_list_unknown date=%s: no new stock-option ideas until it is loaded", ban["date"])
            self.state["ban_list"] = {"date": ban["date"], "loaded": ban["loaded"], "unknown": unknown}
        return ban

    def _prev_context(self, symbol: str, today: date):
        key = (symbol, today)
        if key not in self._prev:
            daily = self.store.daily_bars("NIFTY_50" if symbol == "NIFTY 50" else symbol)
            # T-369: only contexts with a warmed-up ATR (14 sessions) can size anything; earlier ones are unusable
            prev = [c for c in daily_contexts(symbol, daily) if c.session < today and c.atr is not None] if daily else []
            self._prev[key] = prev[-1] if prev else None
        return self._prev[key]

    async def _commit(self, fresh_slow: list[Idea], fresh_staged: list[Idea], now: datetime, params: dict,
                      sectors: dict[str, str], bars_for) -> int:
        """Budget, duplicate silencing and save for one pass. The budget and the duplicate rule are decided over the
        whole day (stored ideas this pass did not re-simulate join as read-only context), exactly as when every pass
        re-simulated everything, so a partial pass cannot hand out a slot twice. Only the fresh ideas are saved."""
        fresh = fresh_slow + fresh_staged
        if not fresh:
            return 0
        async with self.save_lock:
            today = now.astimezone(IST).date()
            stored = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "full")
            # T-361 (H-002): a withdrawn staged idea takes no budget slot and never silences the genuine setup; a fresh
            # derivation of a withdrawn id is budgeted under the successor id it is saved with.
            withdrawn = {i["idea_id"] for i in stored if i.get("status") == WITHDRAWN}
            if withdrawn:
                for position, idea in enumerate(fresh_staged):
                    for _ in range(8):
                        if idea.idea_id not in withdrawn:
                            break
                        idea = rekey_idea(idea, successor_id(idea.idea_id))
                    fresh_staged[position] = idea
                fresh = fresh_slow + fresh_staged
            fresh_ids = {i.idea_id for i in fresh}
            ghosts = []
            for item in stored:
                if item["idea_id"] in fresh_ids or not item.get("events") or item.get("status") == WITHDRAWN:
                    continue
                try:
                    ghosts.append(idea_from_stored(item))
                except (KeyError, TypeError, ValueError):
                    continue
            ghost_slow = [g for g in ghosts if g.family not in STAGED_FAMILIES]
            ghost_staged = [g for g in ghosts if g.family in STAGED_FAMILIES]
            held_events = {e.event_id for g in ghosts for e in g.events if "backtest_hold" in e.detail}
            held_ideas = {g.idea_id for g in ghosts if any("backtest_hold" in e.detail for e in g.events)}
            universe_slow, universe_staged = ghost_slow + fresh_slow, ghost_staged + fresh_staged
            if not backtest_gate.enforce_mode():
                # off / shadow (the committed config): exactly the Batch 2 path; save_ideas stores shadow verdicts.
                apply_notification_budget(universe_slow, params)
                apply_staged_budget(universe_staged, params, sectors)
                silence_duplicate_options(universe_slow + universe_staged)
                screen = None
            else:
                # T-225 Batch 3 enforce: gate -> budget (held ideas take no slot) -> duplicate silencing -> save.
                screen = await asyncio.to_thread(self.store.backtest_screen, fresh_slow)
                apply_notification_budget(universe_slow, params, set(screen.held_ideas) | held_ideas)
                staged_screen = await asyncio.to_thread(self.store.backtest_screen, fresh_staged)
                apply_staged_budget(universe_staged, params, sectors, set(staged_screen.holds) | held_events)
                screen = screen.merge(staged_screen)
                silence_duplicate_options(universe_slow + universe_staged, set(screen.held_ideas) | held_ideas)
            detected = self.clock()
            # T-225: saving also reads the backtest gate cache (file + SQLite I/O); keep it off the event loop.
            # T-365 (K-003): a live pass observes today only; past-session ideas it re-simulates are context, never
            # new live records (they belong to the replay store) and past-dated events are never routed as alerts.
            created = len(await asyncio.to_thread(self.store.save_ideas, fresh, None, screen, detected,
                                                  live_session=today))
            self._note_latency(self.store.last_save, detected)
            await asyncio.to_thread(self._record_outcomes, fresh, bars_for)
        return created

    def _note_latency(self, report: dict, detected: datetime) -> None:
        today = detected.astimezone(IST).date()
        if self._latency_day != today:
            self._latencies, self._latency_day = [], today
        self._latencies += [x for x in report.get("latencies", []) if x["type"] in IDEA_ENTRY_EVENTS]
        seconds = [x["seconds"] for x in self._latencies]
        target = self.tuning.latency_target_s
        view = self.state.setdefault("timeliness", {})
        view.update(target_seconds=target, events=len(seconds), p50_seconds=percentile(seconds, 0.5),
                    p90_seconds=percentile(seconds, 0.9), max_seconds=max(seconds) if seconds else None,
                    within_target_pct=round(100 * sum(s <= target for s in seconds) / len(seconds), 1)
                    if seconds else None, last=self._latencies[-1] if self._latencies else None,
                    history_conflicts=view.get("history_conflicts", 0) + len(report.get("conflicts", [])),
                    frozen_terminal=view.get("frozen_terminal", 0) + report.get("terminal", 0))

    def _outcome_bars(self, idea_payload_: dict):
        contract = idea_payload_.get("contract") or {}
        token = contract.get("instrument_token")
        if token is None:
            return [], 1
        for interval, minutes in (("1m", 1), ("5m", 5)):
            bars = self.cache.bars(token, interval, datetime.min.replace(tzinfo=IST))
            if bars:
                return bars, minutes
        return [], 1

    def _record_outcomes(self, fresh: list[Idea], bars_for=None) -> None:
        """Outcome and entry-evidence rows for the ideas this pass touched, computed from what is STORED (a frozen or
        conflicting idea is measured as recorded, never as re-simulated)."""
        ids = sorted({i.idea_id for i in fresh if any(e.type in ("ACTIVATED", "NEW_IDEA") for e in i.events)})
        if not ids:
            return
        stored = self.store.ideas(limit=len(ids), idea_ids=ids, events="full")
        rows = []
        for idea in stored:
            events = [e for e in idea["events"]]
            entry = entry_event(events)
            if entry is None:
                continue
            bars, minutes = (bars_for or self._outcome_bars)(idea)
            outcome = compute_outcome(idea, events, bars, minutes)
            if outcome is None:
                continue
            evidence = (entry.get("detail") or {}).get("evidence") or {}
            detected, bar_time = entry.get("detected_at"), entry.get("bar_time") or entry["at"]
            latency = None
            if detected:
                latency = round((datetime.fromisoformat(detected) - datetime.fromisoformat(bar_time)).total_seconds(), 1)
            rows.append({**outcome, "session": idea.get("opened_session"), "family": idea.get("family"),
                         "symbol": idea.get("symbol"), "tradingsymbol": (idea.get("contract") or {}).get("tradingsymbol"),
                         "entry_detected_at": detected, "entry_latency_s": latency,
                         "risk_per_lot": evidence.get("risk_per_lot"), "reward_risk_t1": evidence.get("reward_risk_t1"),
                         "underlying_price": evidence.get("underlying_price"), "regime": evidence.get("regime"),
                         "gates": {"risk_gate_at_entry": evidence.get("risk_gate_at_entry"),
                                   "backtest_gate": (entry.get("detail") or {}).get("backtest_gate")}})
        self.store.record_outcomes(rows)

    async def intraday_pass(self, now: datetime | None = None) -> int:
        """Both families in one call (tests, manual runs): the slow (equity 15m, intraday option 5m) pass, then the
        fast (staged option) pass. The worker runs them as two independent loops. Returns new inbox items."""
        now = now or self.clock()
        created = await self.slow_pass(now)
        return created + await self.fast_pass(now)

    async def slow_pass(self, now: datetime | None = None) -> int:
        """Equity ideas (15m bars of watchlist / active symbols) and intraday option ideas (5m bars of F&O symbols
        with a daily bias). Same simulation as before, on cached incremental bars, in priority order within a
        time budget; symbols not reached this time go first next time."""
        now = now or self.clock()
        if not self._live(now):
            return 0
        scan = self.store.latest_scan()
        if not scan:
            return 0
        began = time.monotonic()
        deadline = began + self.tuning.slow_budget_s
        params = self.params()
        tokens, contracts = await self.catalogue()
        today = now.astimezone(IST).date()
        self._reset_day(today)
        start = datetime.combine(today - timedelta(days=21), datetime.strptime("09:15", "%H:%M").time(), IST)
        five_start = datetime.combine(today - timedelta(days=7), datetime.strptime("09:15", "%H:%M").time(), IST)
        active_ideas = await asyncio.to_thread(self.store.ideas, "ACTIVE", 5000, None, False, 0, "none")
        active = {i["symbol"] for i in active_ideas}
        active_options = {i["symbol"] for i in active_ideas if i["kind"] == "OPTION"}
        seen = self._slow_seen
        by_age = lambda s: (0 if s in active else 1, seen.get(s, 0.0), s)  # noqa: E731
        watch = sorted((set(scan.get("watchlist") or []) | active) & set(tokens), key=by_age)
        done = await self._prefetch([(tokens[s], "15m", start) for s in watch], now, False, deadline)
        collected: list[Idea] = []
        for symbol, ok in zip(watch, done):
            if not ok:
                continue
            seen[symbol] = time.monotonic()
            intraday = self.cache.bars(tokens[symbol], "15m", start)
            sessions = sorted({b.session for b in intraday})[-15:]
            collected += simulate_equity(symbol, self.store.daily_bars(symbol), intraday, 15, sessions, params)
        ban = self._ban_today(today)
        indices = ban_gate.index_underlyings()
        candidates = []
        for symbol in contracts:
            daily = self.store.daily_bars(symbol)
            if symbol not in tokens or not daily:
                continue
            if symbol not in active_options and ban_gate.new_entry_block(ban, symbol, indices):
                continue  # F&O ban, or ban list not loaded (fail closed): no new stock-option ideas; active ones are monitored
            if symbol not in active_options and option_bias(daily_contexts(symbol, daily)[-1]) is None:
                continue
            candidates.append((symbol, daily))
        candidates.sort(key=lambda item: (0 if item[0] in active_options else 1, seen.get(item[0] + ":opt", 0.0),
                                          item[0]))
        done = await self._prefetch([(tokens[s], "5m", five_start) for s, _ in candidates], now, False, deadline)
        for (symbol, daily), ok in zip(candidates, done):
            if not ok:
                continue
            seen[symbol + ":opt"] = time.monotonic()
            five = self.cache.bars(tokens[symbol], "5m", five_start)
            sessions = sorted({b.session for b in five})[-5:]
            by_symbol = {c.tradingsymbol: c for c in contracts[symbol]}
            ideas: list[Idea] = []
            for _ in range(3):
                notes = []
                option_bars = {}
                for c in contracts[symbol]:
                    held = self.cache.bars(c.instrument_token, "5m", five_start)
                    if held:
                        option_bars[c.instrument_token] = held
                ideas = simulate_options(symbol, daily, five, sessions, contracts[symbol], option_bars, params, notes)
                missing = {by_symbol[n.detail].instrument_token for n in notes
                           if n.code == "OPTION_HISTORY_MISSING" and n.detail in by_symbol} - set(option_bars)
                if not missing:
                    break
                await self._prefetch([(token, "5m", five_start) for token in sorted(missing)], now, False, deadline)
                if not any(self.cache.bars(token, "5m", five_start) for token in missing):
                    break   # nothing came back (failed or deadline): do not loop on the same gap
            collected += ideas
        sectors = {s: m.get("industry", s) for s, m in (scan.get("members") or {}).items()}
        created = await self._commit(collected, [], now, params, sectors, None)
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            last_slow_pass_seconds=round(time.monotonic() - began, 1), slow_symbols=len(watch) + len(candidates))
        return created

    async def fast_pass(self, now: datetime | None = None) -> int:
        """Staged option ideas (watchlist -> idea -> activation -> targets / stop) on today's closed 1-minute bars.
        This is the entry-trigger path: armed ideas first, then symbols the quote screen shows near / beyond the
        previous-day level, within ``fast_budget_s``; bars are incremental."""
        now = now or self.clock()
        if not self._live(now):
            return 0
        scan = self.store.latest_scan()
        if not scan:
            return 0
        began = time.monotonic()
        params = self.params()
        tokens, contracts = await self.catalogue()
        self._reset_day(now.astimezone(IST).date())
        fresh = await self.staged_pass(now, tokens, contracts, scan)
        sectors = {s: m.get("industry", s) for s, m in (scan.get("members") or {}).items()}
        created = await self._commit([], fresh, now, params, sectors, None)
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            last_fast_pass_seconds=round(time.monotonic() - began, 1), requests_granted=self.limiter.granted,
            cache=self.cache.stats())
        return created

    async def _hot_symbols(self, today: date, targets: list[tuple[str, int, str]]) -> dict[str, float | None]:
        """{symbol: distance in ATR to the nearest trigger level (0 = beyond it)}; None when unknown. One batch
        quote for the whole universe. An unavailable quote makes every symbol hot (the old behaviour, within budget)."""
        distances: dict[str, float | None] = {}
        prices = None
        if self.tuning.quote_screen:
            key, access = self.manager.zerodha_credentials()
            try:
                rows = await fetch_zerodha_batch_quotes(self.manager.client, self.settings.zerodha_api_base_url, key,
                                                        access, [f"NSE:{s}" for s, _, _ in targets])
                prices = {r["symbol"]: r["last_price"] for r in rows if r.get("last_price")} or None
            except Exception as exc:
                _log.warning("idea_quote_screen_failed error=%s", type(exc).__name__)
        for symbol, _, _ in targets:
            prev = self._prev_context(symbol, today)
            price = (prices or {}).get(symbol)
            if prev is None or price is None or prev.atr is None or prev.atr <= 0:
                distances[symbol] = None
                continue
            to_high, to_low = (prev.high - price) / prev.atr, (price - prev.low) / prev.atr
            distances[symbol] = max(0.0, min(to_high, to_low))
        return distances

    async def staged_pass(self, now: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                          scan: dict) -> list:
        """Liquide-style staged alerts on today's closed 1-minute bars (same engine as replay_lab/staged_replay).
        Returns the freshly simulated staged ideas; budgets are applied by ``_commit`` over the whole day."""
        params = self.params()
        today = now.astimezone(IST).date()
        session_start = datetime.combine(today, datetime.strptime("09:15", "%H:%M").time(), IST)
        members = scan.get("members") or {}
        ban = self._ban_today(today)
        indices = ban_gate.index_underlyings()
        # NIFTY 50 (index) is never in the F&O ban list — only individual stocks are. A stock is left out when banned
        # or when today's list is not loaded (ban status unknown: fail closed, ideas/ban_gate.py).
        targets = [("NIFTY 50", 256265, "NIFTY")] + [(s, tokens[s], s) for s in sorted(contracts)
                                                       if s in tokens and s in members
                                                       and not ban_gate.new_entry_block(ban, s, indices)]
        ideas_today = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
        armed = {("NIFTY 50" if i["symbol"] == "NIFTY" else i["symbol"]) for i in ideas_today
                 if i["status"] in ARMED_STATUSES}
        distance = await self._hot_symbols(today, targets)
        screened = any(d is not None for d in distance.values())
        clock = time.monotonic()
        stale = self.tuning.cold_refresh_s
        order = []
        for target in targets:
            symbol = target[0]
            near = distance.get(symbol)
            hot = (symbol == "NIFTY 50" or symbol in armed or not screened or near is None
                   or near <= self.tuning.hot_atr or clock - self._staged_seen.get(symbol, self._started_at) > stale)
            if hot:
                rank = (0 if symbol == "NIFTY 50" else 1 if symbol in armed else 2,
                        near if near is not None else 99.0, symbol)
                order.append((rank, target))
        order.sort(key=lambda item: item[0])
        deadline = clock + self.tuning.fast_budget_s
        ideas: list[Idea] = []
        gone: list[str] = []
        processed = skipped = 0
        chunk = max(2, self.tuning.concurrency * 3)
        for start in range(0, len(order), chunk):
            if time.monotonic() > deadline:
                skipped = len(order) - start
                break
            batch = [t for _, t in order[start:start + chunk]]
            ready = await self._prefetch([(token, "1m", session_start) for _, token, _ in batch], now, True, deadline)
            plans = []
            for (symbol, token, root), ok in zip(batch, ready):
                if not ok:
                    skipped += 1
                    continue
                prev = self._prev_context(symbol, today)
                bars = self.cache.bars(token, "1m", session_start)
                if prev is None or not bars:
                    continue
                self._staged_seen[symbol] = time.monotonic()
                picks = []
                if symbol == "NIFTY 50":
                    await self._post_index_plan(prev, bars, today, params, contracts.get(root, []))
                for side in ("CE", "PE"):
                    # T-361: the same causal, closed-bucket first stage as simulate_staged (never a forming bucket)
                    setup, signal = first_stage(symbol, prev, bars, side, params["staged"], now)
                    spot = setup.spot_at_watch if setup else signal[1] if signal else None
                    if spot is None:
                        continue
                    pick = choose_staged_contract(contracts.get(root, []), spot, side, today, prev.atr,
                                                  params["staged"], symbol == "NIFTY 50")
                    if pick:
                        picks.append(pick)
                plans.append((symbol, root, prev, bars, picks))
            await self._prefetch([(p.instrument_token, "1m", session_start) for _, _, _, _, ps in plans for p in ps],
                                 now, True, deadline)
            for symbol, root, prev, bars, _ in plans:
                ideas += simulate_staged(symbol, prev, bars, contracts.get(root, []),
                                         lambda c: self.cache.bars(c.instrument_token, "1m", session_start),
                                         params["staged"], now=now)
                processed += 1
                gone += self._vanished_triggers(symbol, root, prev, bars, params["staged"], now, ideas_today)
        if gone:
            withdrawn = await asyncio.to_thread(self.store.withdraw_ideas, gone, ABSENT_REASON, now)
            view = self.state.setdefault("timeliness", {})
            view["withdrawn_ideas"] = view.get("withdrawn_ideas", 0) + len(withdrawn)
        self.state.setdefault("timeliness", {}).update(
            fast_universe=len(targets), fast_checked=processed, fast_skipped=skipped,
            fast_hot=len(order), fast_screened=screened)
        return ideas

    @staticmethod
    def _vanished_triggers(symbol: str, root: str, prev, bars: list[Bar], params: dict, now: datetime,
                           ideas_today: list[dict]) -> list[str]:
        """T-361 (H-002): stored PENDING / ACTIVE staged ideas of this underlying whose side no longer has any first
        stage (watchlist or immediate entry) on today's closed bars: the bar they were derived from did not close that
        way. Only the trigger is re-checked (not premiums or contracts), so a missing option series never withdraws."""
        out = []
        for item in ideas_today:
            if item.get("symbol") != root or item.get("family") not in STAGED_SIDES \
                    or item.get("status") not in ("PENDING", "ACTIVE"):
                continue
            setup, signal = first_stage(symbol, prev, bars, STAGED_SIDES[item["family"]], params, now)
            if setup is None and signal is None:
                out.append(item["idea_id"])
        return out

    async def _post_index_plan(self, prev, bars: list[Bar], today: date, params: dict,
                               contracts: list[Contract] | None = None) -> None:
        opening = [b for b in bars if b.ts.astimezone(IST).time() < datetime.strptime("09:30", "%H:%M").time()]
        if len(opening) < 15:
            return
        plan = index_levels("NIFTY", prev, opening, params["staged"], contracts, today)
        at = datetime.combine(today, datetime.strptime("09:30", "%H:%M").time(), IST)
        event_id = f"INDEX_PLAN:NIFTY:{today}"
        if backtest_gate.index_plan_policy() is None:   # off / shadow: exactly as before
            self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                    title="INTRADAY LEVELS · NIFTY", message=render_index_levels(plan, at),
                                    payload={**plan, "session": today.isoformat()}, symbol="NIFTY",
                                    event_at=at.isoformat())
            return
        # T-225 Batch 3 enforce, backtest_gate.index_plan: info_only (D4): the plan stays category INDEX_PLAN but is
        # INFO_ONLY (never pending, not approvable). A plan already recorded today (e.g. before a mode switch) is
        # left as it is rather than re-accepted with different content.
        if self.store.inbox.get(event_id) is not None:
            return
        self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                title="INTRADAY LEVELS · NIFTY (information only)",
                                message=render_index_levels(plan, at),
                                payload={**plan, "session": today.isoformat(), "approval": "INFO_ONLY",
                                         "backtest_gate": backtest_gate.index_plan_marker()},
                                symbol="NIFTY", event_at=at.isoformat(), status="INFO_ONLY")

    def _credentials_ready(self) -> bool:
        key, access = self.manager.zerodha_credentials()
        if not key or not access:
            self.state.update(error="Kite credentials unavailable; idea scanning paused")
            return False
        return True

    async def worker(self) -> None:
        """Daily scan after the close (or when stale), the fast loop (staged option entries, a short pause between
        passes instead of 5 minutes) and, as its own task, the slow loop (equity 15m / intraday option 5m families)."""
        slow = asyncio.create_task(self._slow_loop())
        try:
            while True:
                if not self._credentials_ready():
                    await asyncio.sleep(CREDENTIAL_RETRY_S)
                    continue
                try:
                    latest = self.store.latest_scan()
                    if not latest or latest.get("as_of") != self.last_completed_session().isoformat():
                        await self.scan()
                    await self.fast_pass()
                    if self.state.get("state") != "FAILED":
                        self.state["error"] = None
                except Exception as exc:
                    self.state.update(error=f"{type(exc).__name__}: {exc}"[:300])
                    await asyncio.sleep(max(self.tuning.cycle_sleep_s, 30))
                    continue
                await asyncio.sleep(self.tuning.cycle_sleep_s)
        finally:
            slow.cancel()

    async def _slow_loop(self) -> None:
        while True:
            if self._credentials_ready():
                try:
                    await self.slow_pass()
                except Exception as exc:
                    self.state.update(error=f"slow pass: {type(exc).__name__}: {exc}"[:300])
            await asyncio.sleep(self.tuning.slow_interval_s)



def idea_segment(idea: dict) -> str:
    """Cash-equity ideas are STOCK; every option idea (stock or index option) is F&O."""
    return "FNO" if idea.get("kind") == "OPTION" else "STOCK"


def top_view(scan: dict | None, live_ideas: list[dict], top_n: int) -> dict:
    """Today's triggered live ideas plus approaching setups; triggered first, then by score.

    `stocks` (Buy / Sell) holds cash-equity ideas and approaching scan setups; `fno` (Calls / Puts) holds
    triggered option ideas. `buy` / `sell` keep the older merged lists for existing consumers.
    """
    if not scan:
        return {"buy": [], "sell": [], "stocks": {"buy": [], "sell": []}, "fno": {"calls": [], "puts": []},
                "as_of": None}
    # T-049: F&O ideas are always long positions (buy CE or buy PE).
    # CE = bullish direction (shown as BUY); PE = bearish direction (shown as SELL).
    # Neither is an option-selling trade. The labels BUY/SELL describe market direction, not position type.
    _LIVE_OR_EXIT = {"ACTIVE", "TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "STOP_HIT", "TIME_EXIT", "CLOSED"}
    triggered: dict[str, list[dict]] = {"BUY": [], "SELL": []}
    for idea in live_ideas:
        # T-031: include ideas from a prior session that have a lifecycle event today
        if idea["opened_session"] != scan["as_of"] and idea["status"] not in _LIVE_OR_EXIT:
            continue
        # T-049: F&O enforcement — only long CE (bullish) or long PE (bearish) ever enter this list
        if idea["kind"] == "OPTION":
            option_type = (idea.get("contract") or {}).get("option_type", "")
            if option_type not in {"CE", "PE"}:
                continue  # not a recognised long option type; skip
        last = idea["events"][-1] if idea.get("events") else None
        side = "BUY" if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "CE" else idea["side"]
        if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "PE":
            side = "SELL"
        status_label = "TRIGGERED" if idea["status"] == "ACTIVE" else (last or {}).get("type")
        triggered[side].append({"symbol": idea["symbol"], "side": side, "family": idea["family"],
                                "status": status_label,
                                "score": idea.get("score"), "entry": idea["entry"], "stop": idea["stop"],
                                "targets": idea["targets"], "contract_to_watch": idea.get("contract"),
                                "horizon": idea["horizon"], "idea_id": idea["idea_id"], "reasons": idea["reasons"],
                                "entry_at": idea["entry_at"], "segment": idea_segment(idea),
                                "long_option": idea["kind"] == "OPTION"})
    out: dict = {"as_of": scan["as_of"], "stocks": {}, "fno": {}}
    for side in ("BUY", "SELL"):
        scanned = [dict(row, segment="STOCK") for row in scan[side.lower()]]
        symbols = {t["symbol"] for t in triggered[side]}
        out[side.lower()] = (triggered[side] + [r for r in scanned if r["symbol"] not in symbols])[:top_n]
        stocks = [t for t in triggered[side] if t["segment"] == "STOCK"]
        held = {t["symbol"] for t in stocks}
        out["stocks"][side.lower()] = (stocks + [r for r in scanned if r["symbol"] not in held])[:top_n]
        out["fno"]["calls" if side == "BUY" else "puts"] = [t for t in triggered[side] if t["segment"] == "FNO"][:top_n]
    return out
