"""Live idea scanning: official universe, cached daily bars, ranking and the live passes.

The slow pass re-runs the same deterministic equity simulation used by historical replay over the session's closed bars
so far (stable IDs make repeated passes idempotent) and walks the open ideas that keep to their own stored levels. The
fast pass keeps the stream leases, the stop watch and the paper trials; option alerts come from the options alert lane.
"""
from __future__ import annotations

import asyncio
import contextvars
import csv
import io
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx

import shared.session
from shared import memory_trim

from shared.contracts.kite_history import close_moved
from shared.contracts.kite_names import index_root
from shared.observability.incidents import IncidentLog
from ideas import bar_source, runtime_switches
from ideas.candles import KiteHistoryError, fetch_zerodha_batch_quotes
from ideas.ideas import backtest_gate, first_sight, liquidity, ports, risk_gate
from ideas.ideas.barcache import BarCache, BarCacheStore
from ideas.ideas.equity import daily_contexts, find_setups
from ideas.ideas.evidence import compute_outcome, entry_event
from ideas.ideas.idea_rows import ENTRY_PENDING_STATUSES, bar_minutes, idea_from_stored
from ideas.ideas.index_targets import NIFTY as NIFTY_TARGET, IndexTarget, index_targets
from ideas.ideas.lifecycle import STAGED_FAMILIES, Idea, IdeaEvent
from ideas.ideas import own_levels
from ideas.ideas.option_lane.live import LiveLane
from ideas.ideas.options import Contract
from ideas.ideas.params import QuoteAgeNotConfigured, load_params, quote_max_age_seconds
from ideas.ideas.picks import OPEN_STATUSES
from ideas.ideas.stream_leases import StreamLeases, lease_targets, scan_stock_targets
from ideas.ideas.stream_leases import enabled as stream_leases_enabled
from ideas.ideas.stream_leases import pick_lease_max
from ideas.ideas.policy import apply_notification_budget
from ideas.ideas.scan import rank_universe
from ideas.ideas.pacing import LimiterDeadline, RateLimiter, next_bar_close, PassTuning
from ideas.ideas.stop_watch import STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE, stop_quote_state
from ideas.ideas.entries import IDEA_ENTRY_EVENTS, label_late_entries, log_late_entries, max_entry_age_s
from ideas.ideas.ranking import equity_shortfall
from ideas.ideas.series import IST, Bar
from ideas.ideas.simulate import contract_payload, session_close_at, simulate_equity
from ideas.ideas.equity import set_instrument_ticks
from ideas.ideas.untracked import UNTRACKED_SWEEP_S, ended_untracked_ideas
from ideas.watch_market import OPTION_EXCHANGES
from ideas.ideas.store import WITHDRAWN, IdeaStore
from ideas import clock as clk
from ideas import stage_timing
from ideas.ideas import pass_record

UNIVERSE_SOURCE = "https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
LIVE_SESSIONS = {"ACTIVE", "LATE_SESSION", "CLOSING"}
CREDENTIAL_RETRY_S = float(__import__("os").environ.get("IDEAS_CREDENTIAL_RETRY_SECONDS") or 60)   # R-095: was 300; a login at 08:50 is noticed within a minute


_log = logging.getLogger(__name__)
EQUITY_COMMIT_CHUNK = 16   # T-568: equity symbols per save in the slow pass (~8 s of history requests at 2/s)
# the stock option families (the options alert lane's list rows) the stop watch follows beside the index ones
INTRADAY_OPTION_FAMILIES = frozenset({"INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"})
FIVE_MINUTE_WINDOW_DAYS = 7    # calendar days of 5-minute bars the card context reads (five_minute_start)
# T-1429: which pass a history read belongs to (set at the start of each pass; the tasks it starts inherit it), so each
# pass reports its own history calls (the engine reader's counters are process-wide)
_PASS_LANE: contextvars.ContextVar[str] = contextvars.ContextVar("ideas_pass_lane", default="other")
# T-2166: when the current task's last history read was sent (its limiter grant, service clock); None = no history read
# (an engine or sandbox answer). Set by _history's slot, read by _bars in the same task (each prefetch read is its own
# task, so concurrent reads never see each other's time)
HISTORY_SENT: contextvars.ContextVar[datetime | None] = contextvars.ContextVar("ideas_history_sent", default=None)
# G7 / time-awareness audit #21: in the closing auction (INDEX close .. F&O close, CAS era 15:15-15:40) F&O still trades,
# but no live pass ran, so ACTIVE ideas got no stop / target / trail / expiry-week FO.close exit until the next session
# (and a past-session event is never routed as a live alert). An EXITS-ONLY pass now runs then: this pass's open idea
# ids (picks.OPEN_STATUSES); _commit saves nothing else, so no new entry is ever made outside LIVE_SESSIONS.
_EXITS_ONLY: contextvars.ContextVar[frozenset | None] = contextvars.ContextVar("ideas_exits_only", default=None)
# T-3013: (today, ids of the stored ideas opened before today that have not ended) for the current slow pass; None = no
# filtering (the fast pass, tests, other callers). _commit drops the past-session derivations no save can change.
_SETTLED_PAST: contextvars.ContextVar[tuple[date, frozenset] | None] = contextvars.ContextVar("ideas_settled_past",
                                                                                              default=None)

def drop_settled_past(fresh: list[Idea], today: date, open_past: frozenset) -> list[Idea]:
    """T-3013 (live 5 Nov: the slow pass 50 s -> 170 s through the session). The slow lanes re-simulate 5 (option) / 15
    (equity) sessions of every symbol each pass, and each 16-symbol chunk (equity) went
    to ``_commit``, which reads ALL of today's stored ideas with their full events, rebuilds them, stamps and labels the
    batch and calls save_ideas, which then skips every past-session idea that is not stored (T-365) or already ended
    (TERMINAL). So the work per pass grew with (symbols with any idea in those sessions) x (ideas stored today), and
    most of it saved nothing. Dropped here: the ideas of a past session in which no idea of the batch is still open in
    the store (``open_past``). A session is kept or dropped WHOLE, because the notification budget groups by
    opened_session and the duplicate rule keys on it (policy.py), so what a kept idea is budgeted against is unchanged;
    today's ideas are always kept. Every dropped idea is one save_ideas would have skipped: the saved result is the same."""
    keep = {i.opened_session for i in fresh if i.opened_session < today and i.idea_id in open_past}
    return [i for i in fresh if i.opened_session >= today or i.opened_session in keep]


def exits_only(fresh: list[Idea], open_ids: frozenset | None) -> list[Idea]:
    """The ideas an exits-only pass may save: those already stored with an open status (their exit events); every
    other derivation (a new watchlist, idea or entry) is dropped. ``open_ids`` None = a normal live pass (unchanged)."""
    return fresh if open_ids is None else [i for i in fresh if i.idea_id in open_ids]
BAR_CACHE_FILE = "ideas-bar-cache.sqlite3"   # T-1429: next to the decisions database (decisions state volume)
STOP_WATCH_REPORT_S = 900.0   # T-1464: an open stop-watch incident is summarised (info) at most this often
# T-1990: an open stop-watch incident ends only after every watched idea stayed fresh this long. Live 26 Oct 10:33-11:05:
# 9 WARN + 8 'recovered' lines in ~30 min, because ONE clean pass closed the incident and the next degraded pass a minute
# or two later opened a new one (stock option quotes cross the 60 s limit and back all session, T-1464). Ops logging
# value, not a trading rule: the view (state.timeliness.stop_watch) still shows every pass's verdicts as they are.
STOP_WATCH_RECOVER_S = 300.0


def stop_watch_incidents() -> IncidentLog:
    """T-1464 / T-1834: the stop watch's one incident (one WARN, one more when quotes go missing inside it, an info
    summary at most every STOP_WATCH_REPORT_S, one recovery line), through the shared shared.observability IncidentLog."""
    return IncidentLog(_log, "idea_stop_watch_degraded", summary_every_s=STOP_WATCH_REPORT_S)


def five_minute_start(day: date) -> datetime:
    """Start of the 7-day 5-minute series the card context reads for ``day`` (one cached series): that day's CM_CAS open from the session schedule (shared.session.fetch_start, T-492)."""
    return shared.session.fetch_start(day - timedelta(days=FIVE_MINUTE_WINDOW_DAYS))


def _index_spots(params: dict) -> dict[str, IndexTarget]:
    """Root name -> index target. An index card is named by its F&O root ("NIFTY"); its bars live under the target's spot
    name and token ("NIFTY 50"), which the instrument catalogue does not hold (T-3148, T-3160)."""
    spots = {NIFTY_TARGET.root: NIFTY_TARGET}
    try:
        spots.update({t.root: t for t in index_targets(params.get("option_levels"))[0]})
    except Exception:  # noqa: BLE001 - instruments.yaml unreadable: NIFTY 50 only
        _log.warning("index_targets_unreadable", exc_info=True)
    return spots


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


    def _symbol_for(self, token: int) -> str:
        return str((getattr(self, "token_names", None) or {}).get(token, "?"))

    async def _history(self, token: int, interval: str, start: datetime, end: datetime,
                       urgent: bool = True, deadline: float | None = None,
                       recheck: Callable[[bool], None] | None = None, close_reread: bool = False) -> list[Bar]:
        """T-1176: the one bar path (ideas.bar_source): the signal engine's completed 1m bars (resampled) when
        the engine holds the token and covers the window, else the market_data history endpoint. Only the history
        read takes a limiter slot; its typed failures (PermissionError, KiteHistoryError) are unchanged.
        T-1389: with a bars port installed (a Test-a-day sandbox run, ideas.ideas.ports) the recorded day answers
        instead, on the clock seam (no bar after the clock; nothing recorded = ports.DataGap, a KiteHistoryError).
        T-2638 ``recheck``: market_data's re-adjust read (``bar_source.insight_history``); a recorded day ignores it.
        T-3186 ``close_reread``: market_data's settled read of the newest day candles; a recorded day ignores it."""
        port = ports.bars()
        if port is not None:
            return to_bars(await port.candles(token, interval, start, end))

        async def slot() -> None:
            await self.limiter.wait(urgent, deadline)
            self.history_calls[_PASS_LANE.get()] += 1
            HISTORY_SENT.set(self.clock())     # T-2166: the read goes out now (read back by _bars, same task)

        # T-1552: an option contract's read carries the switch; an underlying's call is exactly as before
        option = ({"option_contract": True, "option_source": getattr(self, "option_bars", bar_source.KITE_HISTORY)}
                  if token in getattr(self, "_option_tokens", ()) else {})
        candles = await bar_source.read_candles(token, interval, start, end,
                                                history=bar_source.insight_history(self.manager.client, before=slot,
                                                                                  recheck=recheck,
                                                                                  close_reread=close_reread),
                                                engine=self.engine_bars, client=self.manager.client, caller="ideas",
                                                **option)
        return to_bars(candles)

    async def _bars(self, token: int, interval: str, start: datetime, now: datetime, urgent: bool = True,
                    deadline: float | None = None) -> list[Bar]:
        """Closed bars from ``start`` to ``now``: from the cache, asking Kite only for bars that can have closed since
        the last cached one (nothing at all when none can have). ADR-10: a pass no longer re-downloads a session.
        E-008: a failed Kite request raises KiteHistoryError from ``_history`` BEFORE the merge, so the cache keeps its
        bars (an empty "replace" merge would have wiped them) and the caller skips the symbol for this pass."""
        window = self.cache.fetch_window(token, interval, start, now)
        if window is not None:
            HISTORY_SENT.set(None)
            fresh = await self._history(token, interval, window[0], window[1], urgent, deadline)
            self.cache.merge(token, interval, start, fresh, replace=window[0] == start)
            # T-1976: closed bars are asked for once; T-2166: counted from when the read was sent, not the pass start
            self.cache.answered(token, interval, start, window, now, HISTORY_SENT.get())
        return self.cache.bars(token, interval, start)

    async def _warm_earlier_sessions(self, tokens: list[int], today: date, deadline: float | None) -> None:
        """The 5-minute bars of the sessions before ``today`` for ``tokens`` that hold none: final bars, one read per
        series per day through the shared limiter, never per pass. The read ends at the previous session's close (asked
        as of today's midnight), so market-data serves it from its stored days. T-3148: an index underlying has no
        slow-lane series, so its card's trend (EMA 50, 50 bars) stayed no data until mid-afternoon on today's bars alone."""
        start = five_minute_start(today)
        need = [t for t in tokens if (t, today) not in self._earlier_read
                and not any(b.session < today for b in self.cache.bars(t, "5m", start))]
        if need:
            midnight = datetime(today.year, today.month, today.day, tzinfo=IST)
            done = await self._prefetch([(t, "5m", start) for t in need], midnight, False, deadline)
            self._earlier_read.update((t, today) for t, ok in zip(need, done) if ok)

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
                if deadline is not None and clk.monotonic() > deadline:
                    return
                try:
                    await self._bars(token, interval, start, now, urgent, deadline)
                    done[index] = True
                except LimiterDeadline:
                    return          # not reached within the budget: first in line next pass (least recently seen)
                except PermissionError as exc:
                    fatal.append(exc)
                except KiteHistoryError as exc:   # E-008: not "no new bars"; cache kept, symbol skipped this pass
                    _log.warning("idea_history_failed symbol=%s token=%s interval=%s error=%s",
                                 self._symbol_for(token), token, interval, exc)
                except Exception as exc:   # one bad symbol never stops the pass
                    _log.warning("idea_history_failed token=%s interval=%s error=%s", token, interval,
                                 type(exc).__name__)

        await asyncio.gather(*(one(i) for i in range(len(requests))))
        if fatal:
            raise fatal[0]
        return done

    # T-498 (corporate actions): Kite adjusts its historical candles for splits, bonuses, rights, spin-offs and
    # extraordinary dividends, retroactively, so a past date can return different prices later (the Zerodha support
    # citation, retrieved 2026-11-01, is in shared.contracts.kite_history; WHEN Kite applies it is UNVERIFIED; there is
    # no corporate-actions API). Appending only new days would leave our stored pre-event bars unadjusted next to
    # adjusted new ones: a fake jump in every level built on them. So each refresh re-reads the last DAILY_OVERLAP_DAYS
    # of days we already hold; if any overlapping close moved (shared.contracts.kite_history close_moved, the one
    # re-adjust rule) or market_data reports the re-adjustment, the symbol's whole series is refetched and replaced in
    # one transaction.
    # T-2638 (found 1 Nov 2026): the overlap went through market_data's plain read, which serves held completed days
    # without asking Kite, so the check compared the cache with itself. The overlap is now market_data's re-adjust read
    # (``recheck``, T-2636: fresh from Kite) once per symbol and trading session (shared.session.session_of; a weekend,
    # holiday or pre-open morning belongs to the last session; an unverified day = the plain read, nothing recorded).
    DAILY_OVERLAP_DAYS = 10
    DAILY_HISTORY_DAYS = 450

    @staticmethod
    def readjusted(stored: list[Bar], fetched: list[Bar]) -> list[str]:
        """Sessions present in both whose close moved (shared close_moved); [] = consistent."""
        mine = {b.session: b.close for b in stored}
        return [f"{b.session.isoformat()} {mine[b.session]:g}->{b.close:g}" for b in fetched
                if b.session in mine and close_moved(mine[b.session], b.close)]

    @staticmethod
    def close_corrected_only(moved: list[str], last: date) -> bool:
        """T-2053: True when the ONLY overlap session that moved is the newest one we stored. A corporate action makes
        Kite re-adjust every bar before the ex-date, so the whole overlap moves; one moved newest bar is that day's
        close being corrected after we stored it (e.g. a bar stored before the official close was final: 16-23 Oct
        the 15:35 scan stored a provisional close and the next scan refetched ~710 whole series, 1,460 history calls
        in 12 min on 26 Oct). Upserting the overlap fixes that bar; no 450-day refetch."""
        return len(moved) == 1 and moved[0].split(" ", 1)[0] == last.isoformat()

    @staticmethod
    def overlap_readjusted(stored: list[Bar], fetched: list[Bar]) -> bool:
        """T-3186: a bar whose open moved with its close is a re-adjustment (the T-2053 rule, ``candle_readjusted``): the
        evening's day candle is later corrected in close and volume alone."""
        mine = {b.session: b for b in stored}
        return any(close_moved(mine[b.session].close, b.close) and close_moved(mine[b.session].open, b.open)
                   for b in fetched if b.session in mine)

    def closes_reread_due(self, latest: dict | None) -> bool:
        """T-3186: the newest day candles are read once more after the morning login and before the pre-open, because the
        evening's read can hold the pre-auction close. Due while no scan of that session was made from the settled
        instant on (a saved scan is the record, so a restart does not read again)."""
        session = shared.session.day_close_reread_due(self.clock())
        if session is None:
            return False
        if not latest or latest.get("as_of") != session.isoformat():
            return True
        return shared.session.day_close_provisional(session, datetime.fromisoformat(str(latest.get("created_at"))))

    async def _daily_overlap(self, symbol: str, token: int, start: datetime, end: datetime,
                             close_reread: bool = False) -> tuple[list[Bar], bool]:
        """T-2638: (day bars of [start, end], market_data re-adjusted the token). Once per symbol and trading session
        the read is market_data's re-adjust check (fresh from Kite; it drops the token's held days on a moved close);
        otherwise, and on an unverified day (session None, nothing recorded), the plain read. T-3186 ``close_reread``:
        market_data's settled read, which keeps its own once-per-session mark."""
        if close_reread:
            settled_read: list[bool] = []
            bars = await self._history(token, "day", start, end, recheck=settled_read.append, close_reread=True)
            return bars, any(settled_read)
        session = shared.session.session_of(clk.now())
        if session is None or self._daily_rechecked.get(symbol) == session:
            return await self._history(token, "day", start, end), False
        seen: list[bool] = []
        bars = await self._history(token, "day", start, end, recheck=seen.append)
        self._daily_rechecked[symbol] = session   # only after a read that succeeded: a failure re-reads next scan
        return bars, any(seen)

    def _drop_daily_contexts(self, symbol: str) -> None:
        """T-2638: the previous-session contexts held in memory for ``symbol`` were built on the replaced series."""
        for key in [k for k in self._prev if k[0] == symbol]:
            self._prev.pop(key, None)

    async def refresh_daily(self, symbols: list[str], tokens: dict[str, int], target: date,
                            recheck: set[str] | None = None, reread_closes: bool = False) -> None:
        """Daily bars of ``symbols`` through ``target``. ``recheck`` names the symbols whose overlap is read fresh
        once per session (the equities: an index is never re-adjusted); None = every symbol.
        T-3186 ``reread_closes``: the morning pass (``closes_reread_due``). A symbol that already holds ``target`` is read
        again as well, indices too, until the pre-open; the symbols not reached wait for the next evening's overlap read.
        A corrected close replaces that bar alone and drops the contexts built on it, never the series."""
        self.state.update(phase="DAILY_BARS", done=0, total=len(symbols))
        end = session_close_at(target)          # T-360: schedule-driven (official close known)
        readjusted: dict[str, str] = {}
        corrected: dict[str, str] = {}
        not_reached = 0
        for symbol in symbols:
            if reread_closes and shared.session.day_close_reread_due(clk.now()) is None:
                not_reached += 1
                self.state["done"] += 1
                continue
            last = await asyncio.to_thread(self.store.last_daily_session, symbol)   # T-564: off the loop
            if not last or last < target or reread_closes:
                start = shared.session.fetch_start(last - timedelta(days=self.DAILY_OVERLAP_DAYS) if last
                                                   else target - timedelta(days=self.DAILY_HISTORY_DAYS))
                dropped = False
                try:
                    if last and (recheck is None or symbol in recheck or reread_closes):
                        bars, dropped = await self._daily_overlap(symbol, tokens[symbol], start, end, reread_closes)
                    else:
                        bars = await self._history(tokens[symbol], "day", start, end)
                except KiteHistoryError as exc:   # E-008: keep the stored daily bars; retried on the next scan
                    _log.warning("idea_daily_history_failed symbol=%s error=%s", symbol, exc)
                    bars = []
                bars = [b for b in bars if b.session <= target]
                held = await asyncio.to_thread(self.store.daily_bars, symbol) if last else []
                moved = self.readjusted(held, bars)
                if moved and not dropped and (self.close_corrected_only(moved, last) or (
                        reread_closes and not self.overlap_readjusted(held, bars))):
                    corrected[symbol] = moved[-1]   # the upsert below replaces that bar
                    if reread_closes:
                        self._drop_daily_contexts(symbol)
                elif moved or dropped:
                    try:
                        full = await self._history(tokens[symbol], "day", shared.session.fetch_start(
                            target - timedelta(days=self.DAILY_HISTORY_DAYS)), end)
                    except KiteHistoryError as exc:   # keep the old series; the next scan tries again (overlap still moved)
                        _log.warning("idea_daily_readjust_failed symbol=%s error=%s", symbol, exc)
                        full = []
                    full = [b for b in full if b.session <= target]
                    if full:
                        await asyncio.to_thread(self.store.replace_daily_bars, symbol, full)
                        self._drop_daily_contexts(symbol)
                        readjusted[symbol] = "; ".join(moved[:3]) or "market-data re-adjusted"
                        _log.warning("idea_daily_readjusted symbol=%s sessions=%d first_moved=%s market_data=%s",
                                     symbol, len(full), moved[0] if moved else "-", dropped)
                    self.state["done"] += 1
                    continue
                await asyncio.to_thread(self.store.upsert_daily_bars, symbol, bars)
            self.state["done"] += 1
        self.state["daily_readjusted"] = {"session": target.isoformat(), "symbols": readjusted}
        self.state["daily_close_corrected"] = {"session": target.isoformat(), "count": len(corrected),
                                               "sample": dict(sorted(corrected.items())[:5])}
        if reread_closes:
            self.state["daily_close_reread"] = {"session": target.isoformat(), "at": clk.now().isoformat(),
                                                "read": len(symbols) - not_reached, "not_reached": not_reached,
                                                "corrected": len(corrected)}
        if corrected:
            _log.info("idea_daily_close_corrected symbols=%d session=%s", len(corrected),
                      next(iter(corrected.values())).split(" ", 1)[0])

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

    def _reset_day(self, today: date) -> None:
        if self.cache_day != today:
            self.cache.clear()
            self._prev.clear()
            self._slow_seen.clear()
            self._equity_triggers.clear()
            self.cache_day = today

    async def _day_ready(self, today: date) -> None:
        """``_reset_day`` and, once per trading day, the T-1429 warm start: the bars this day's earlier process merged
        are put back into the cache before any pass asks Kite for anything, so a restart asks only for the bars closed
        since (the same incremental reads a warm process makes). Off in a sandbox run (bars port) and without a store.
        A file that cannot be read starts cold, exactly as before."""
        self._reset_day(today)
        if self.bar_store is None or ports.bars() is not None or self._bars_restored == today:
            return
        async with self._restore_lock:
            if self._bars_restored == today:
                return
            began = clk.monotonic()
            try:
                series = await asyncio.to_thread(self.bar_store.load, today)
            except Exception as exc:   # noqa: BLE001 - a broken file means a cold start, never a failed pass
                _log.warning("idea_bar_cache_restore_failed error=%s", type(exc).__name__)
                series = {}
            count, bars = self.cache.install(series) if self.cache_day == today else (0, 0)
            self._bars_restored = today
            self.state["bar_cache"] = {"restored_series": count, "restored_bars": bars,
                                       "restore_seconds": round(clk.monotonic() - began, 2), "written_bars": 0,
                                       "write_failures": 0}
            if count:
                _log.info("idea_bar_cache_restored series=%d bars=%d seconds=%.2f", count, bars,
                          clk.monotonic() - began)

    async def _persist_bars(self, today: date) -> None:
        """T-1429: write this pass's merges to the day's store (in a worker thread). A failed write is put back in
        front of the queue and retried with the next pass, so the file never skips a merge.
        Code review 23 Oct #5: the fast and slow passes both write; one asyncio lock spans take + write + requeue, so
        batches reach the file in the order they were taken (a later reset can never be overwritten by older bars, and a
        failed batch is back in front before the next one is taken)."""
        if self.bar_store is None or ports.bars() is not None or self.cache_day != today:
            return
        loop = asyncio.get_running_loop()
        held = getattr(self, "_bar_write_lock", None)
        if held is None or held[0] is not loop:   # one lock per event loop (tests run several loops)
            held = self._bar_write_lock = (loop, asyncio.Lock())
        async with held[1]:
            ops = self.cache.take_pending()
            if not ops:
                return
            view = self.state.setdefault("bar_cache", {"written_bars": 0, "write_failures": 0})
            try:
                written = await asyncio.to_thread(self.bar_store.write, today, ops)
                view["written_bars"] = view.get("written_bars", 0) + written
            except Exception as exc:   # noqa: BLE001 - persistence never fails a pass
                if self.cache_day == today:
                    self.cache.requeue(ops)
                view["write_failures"] = view.get("write_failures", 0) + 1
                _log.warning("idea_bar_cache_write_failed error=%s pending_ops=%d", type(exc).__name__, len(ops))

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

    async def _commit(self, fresh: list[Idea], now: datetime, params: dict, bars_for=None) -> int:
        """Budget, duplicate silencing and save for one pass. The budget and the duplicate rule are decided over the
        whole day (stored ideas this pass did not re-simulate join as read-only context), exactly as when every pass
        re-simulated everything, so a partial pass cannot hand out a slot twice. Only the fresh ideas are saved."""
        open_ids = _EXITS_ONLY.get()   # G7 #21: an exits-only pass saves the exits of open ideas only
        fresh = exits_only(fresh, open_ids)
        settled = _SETTLED_PAST.get()   # T-3013: past-session derivations no save can change never reach the save
        if settled is not None and fresh:
            fresh = drop_settled_past(fresh, *settled)
        if not fresh:
            stage_timing.add("commits_skipped", 1)
            return 0
        began = stage_timing.clock()
        try:
            return await self._commit_locked(fresh, now, params, bars_for)
        finally:
            stage_timing.lap("commit_s", began)
            stage_timing.add("commits", 1)

    async def _commit_locked(self, fresh: list[Idea], now: datetime, params: dict, bars_for) -> int:
        async with self.save_lock:
            today = now.astimezone(IST).date()
            stored = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "full")
            fresh_ids = {i.idea_id for i in fresh}
            ghosts = []
            for item in stored:
                if (item["idea_id"] in fresh_ids or not item.get("events") or item.get("status") == WITHDRAWN
                        or item.get("family") in STAGED_FAMILIES):
                    continue
                try:
                    ghosts.append(idea_from_stored(item))
                except (KeyError, TypeError, ValueError):
                    continue
            held_ideas = {g.idea_id for g in ghosts if any("backtest_hold" in e.detail for e in g.events)}
            universe = ghosts + fresh
            # T-564: the risk.yaml read in a thread, never on the loop (T-878: no capital snapshot read any more).
            # An unreadable risk.yaml gives True (fail closed, T-878) unless the last mode read was off / advisory.
            if not await asyncio.to_thread(backtest_gate.enforce_mode):
                # off / advisory (the committed config): exactly the Batch 2 path; save_ideas stores the verdicts.
                apply_notification_budget(universe, params)
                screen = None
            else:
                # T-225 Batch 3 enforce: gate -> budget (held ideas take no slot) -> duplicate silencing -> save.
                screen = await asyncio.to_thread(self.store.backtest_screen, fresh)
                apply_notification_budget(universe, params, set(screen.held_ideas) | held_ideas)
            detected = self.clock()
            # T-1249: a new entry seen after the timeliness target is labelled LATE (shown, never suppressed)
            known = {e.get("event_id") for item in stored for e in (item.get("events") or [])}
            # T-1339: beyond monitoring.max_entry_age_minutes it is MISSED: never approvable, one alert saying how late (T-3110)
            # T-2007: an entry whose live price is already past its entry by more than the one chase limit (risk.yaml
            # entry.max_premium_chase_percent) is LATE too, with the price now against the entry in its reason
            # T-2689: every new entry carries which way NIFTY is going now (slope, side of its average, 5-min swing
            # structure); against it, or unknown, the card states it and is never Ready (T-3110)
            self._stamp_market_now(fresh, known, detected, params)
            # T-2642 (mandate Part 4.1-4.2): every new entry carries its confirmation block (one vote per independent
            # indicator group); a trend that contradicts it keeps it Watch only (desk_action), the rest is information
            await asyncio.to_thread(self._stamp_confirmation, fresh, known, detected, params)
            chase_limit = (risk_gate.load_config()[0].get("entry") or {}).get("max_premium_chase_percent")
            self.last_late = label_late_entries(fresh, known, detected, self.tuning.latency_target_s,
                                                max_entry_age_s(params), self._live_price,
                                                chase_limit if isinstance(chase_limit, (int, float)) else None)
            log_late_entries(self.last_late, self.state.get("timeliness") or {}, _PASS_LANE.get())
            # T-225: saving also reads the backtest gate cache (file + SQLite I/O); keep it off the event loop.
            # T-365 (K-003): a live pass observes today only; past-session ideas it re-simulates are context, never
            # new live records (they belong to the replay store) and past-dated events are never routed as alerts.
            created = len(await asyncio.to_thread(self.store.save_ideas, fresh, None, screen, detected,
                                                  live_session=today))
            self._note_latency(self.store.last_save, detected)
            await asyncio.to_thread(self._record_outcomes, fresh, bars_for)
        return created


    def _stamp_market_now(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2689: stamp ideas/ideas/market_now on this pass's new entry events from the session's NIFTY 50 1-minute
        bars this process already holds (the fast pass reads NIFTY 50 every minute as an index target and as the loss
        filter's market index; no read of its own here, so a pass's Kite requests are unchanged). An unreadable config,
        or no NIFTY bar closed within market_now.max_bar_age_minutes of the entry's bar, makes the entry UNKNOWN: a card
        that says so and is never Ready (fails closed for Ready)."""
        from ideas.ideas import market_now
        try:
            cfg, unreadable = market_now.settings(params), None
        except (KeyError, TypeError, ValueError) as exc:
            cfg, unreadable = None, f"the market-now settings could not be read ({type(exc).__name__})"
        if cfg is None and unreadable is None:
            return
        start = shared.session.fetch_start(detected.astimezone(IST).date())
        bars = self.cache.bars(NIFTY_TARGET.token, "1m", start) if cfg is not None else []
        market_now.stamp(fresh, known, bars, cfg, unreadable)

    def _stamp_confirmation(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2642: stamp ideas/ideas/confirmation on this pass's new entry events from what this process already holds:
        the underlying's 5-minute bars (slow pass) and today's 1-minute bars (fast pass) in the bar cache, the previous
        session's levels already loaded (_prev), the contract's last live quote (liquidity), India VIX's stored daily
        closes (one read per call) and risk.yaml option_quality. No Kite request. An unreadable config/confirmation.yaml
        stamps every new entry as not checked: held (fails closed)."""
        from ideas.ideas import confirmation, direction_arbiter, options, vix_context
        try:
            cfg, why = confirmation.settings(), None
        except (OSError, KeyError, TypeError, ValueError) as exc:
            cfg, why = None, f"config/confirmation.yaml could not be read ({type(exc).__name__})"
        if cfg is None and why is None:
            return
        if not any(e.type in confirmation.ENTRY_EVENTS and e.event_id not in known for i in fresh for e in i.events):
            return
        tokens = dict((getattr(self, "_catalogue_memo", None) or (None, ({}, {})))[1][0])
        # T-3148: an index card is named by its F&O root (idea.symbol "NIFTY"), its bars and levels are held under the
        # target's spot name ("NIFTY 50"): every NIFTY card read no bars. index_root is the one alias owner.
        targets = _index_spots(params)
        spot_names = {root: t.symbol for root, t in targets.items()}
        tokens.update({t.symbol: t.token for t in targets.values()})
        try:
            vix = vix_context.vix_context(self.store.daily_bars(vix_context.DAILY_KEY), detected)
        except Exception as exc:  # noqa: BLE001 - VIX is one reading of the volatility group: no data, never a stop
            vix = {"state": "UNAVAILABLE", "reason": f"India VIX not read ({type(exc).__name__})"}
        limits = (risk_gate.load_config()[0].get("option_quality") or {}) if cfg is not None else {}
        rate = (params.get("options") or {}).get("risk_free_rate")
        try:
            age_limit = quote_max_age_seconds()
        except QuoteAgeNotConfigured:
            age_limit = None
        minutes = f"{cfg['bar_minutes']}m" if cfg is not None else "5m"

        def quote_of(idea: Idea) -> tuple[dict | None, str | None, float | None]:
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            if idea.kind != "OPTION" or not symbol:
                return None, None, None
            entry = liquidity.CACHE.get(liquidity._live_key(symbol))
            raw = entry[1] if entry and isinstance(entry[1], dict) else None
            if raw is None:
                return None, None, None
            try:
                age = (detected - datetime.fromisoformat(str(raw.get("timestamp")).replace("Z", "+00:00"))).total_seconds()
            except (TypeError, ValueError):
                return None, None, None
            if age_limit is None or age > age_limit:
                return None, "stale", max(age, 0.0)
            chain = liquidity.chain_from_contract_quote(raw, str((idea.contract or {}).get("underlying") or idea.symbol))
            return liquidity.build_quote(chain, idea.contract, limits, detected), "fresh", max(age, 0.0)

        def inputs_for(idea: Idea, event: IdeaEvent) -> confirmation.Inputs:
            day = event.at.astimezone(IST).date()
            spot = spot_names.get(index_root(idea.symbol), idea.symbol)
            token = tokens.get(spot)
            history = self.cache.bars(token, minutes, five_minute_start(day)) if token else []
            session = self.cache.bars(token, "1m", shared.session.fetch_start(day)) if token else []
            quote, state, age = quote_of(idea)
            return confirmation.Inputs(
                direction=direction_arbiter.direction(idea.kind, idea.side, idea.contract), at=event.at,
                bars=confirmation.merge_bars(history, session, event.at, cfg["bar_minutes"], cfg["history_bars"]),
                prev=self._prev.get((spot, day)), kind=idea.kind, contract=idea.contract, quote=quote,
                quote_state=state, quote_age_s=age, vix=vix, rate=rate if isinstance(rate, (int, float)) else None,
                sessions_to_expiry=options.sessions_to_expiry)
        confirmation.stamp(fresh, known, cfg, inputs_for, why)


    def _live_price(self, idea: Idea) -> float | None:
        """T-1339: the live price a 'missed' row quotes, read from what this process already holds (no request): an
        option contract's last live quote within the gate's age limit (liquidity), a stock's price from this slow
        pass's quote screen. None = no live quote."""
        if idea.kind == "OPTION":
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            quote = liquidity._last_live(symbol) if symbol else None
            leg = quote.get("leg") if isinstance(quote, dict) else None
            try:
                price = float((leg or {}).get("lastPrice"))
            except (TypeError, ValueError):
                return None
            return price if price > 0 else None
        return self._screen_prices.get(idea.symbol)

    def _note_latency(self, report: dict, detected: datetime) -> None:
        """Entry-event latency of the session (T-267 reference point, checked in code): ``seconds`` = detected_at -
        bar_time, and bar_time (= event.at) is already the trigger bar's CLOSE for every family: equity and
        option ``entry_at`` is ``bar.ts + bar length`` (ideas/simulate.py, the options lane), exits use ``_bar_end``
        (lifecycle.py).
        So ``p50_seconds`` / ``within_target_pct`` are FROM THE CLOSE, the point ``latency_target_s`` is defined from.
        ``*_from_bar_start_seconds`` (+ the bar length) are recorded too, for comparison with readings that took
        bar_time for a bar start."""
        today = detected.astimezone(IST).date()
        if self._latency_day != today:
            self._latencies, self._latency_day = [], today
        for x in report.get("latencies", []):
            if x["type"] in IDEA_ENTRY_EVENTS:
                x.setdefault("bar_minutes", bar_minutes(x.get("family"), x.get("kind")))
                x.setdefault("seconds_from_bar_start", round(x["seconds"] + 60 * x["bar_minutes"], 1))
                self._latencies.append(x)
        seconds = [x["seconds"] for x in self._latencies]
        from_start = [x["seconds_from_bar_start"] for x in self._latencies]
        target = self.tuning.latency_target_s
        view = self.state.setdefault("timeliness", {})
        view.update(reference={"seconds": "detected_at - bar_time; bar_time is the trigger bar's CLOSE",
                               "from_bar_start_seconds": "detected_at - the trigger bar's START (close - bar length)"},
                    p50_from_bar_start_seconds=percentile(from_start, 0.5),
                    p90_from_bar_start_seconds=percentile(from_start, 0.9))
        view.update(target_seconds=target, events=len(seconds), p50_seconds=percentile(seconds, 0.5),
                    p90_seconds=percentile(seconds, 0.9), max_seconds=max(seconds) if seconds else None,
                    within_target_pct=round(100 * sum(s <= target for s in seconds) / len(seconds), 1)
                    if seconds else None, last=self._latencies[-1] if self._latencies else None,
                    history_conflicts=view.get("history_conflicts", 0) + len(report.get("conflicts", [])),
                    frozen_terminal=view.get("frozen_terminal", 0) + report.get("terminal", 0))
        # T-568 (T-523 acceptance): the same reading per kind, so equity (15m) and option entries are told apart
        by_kind: dict[str, list[float]] = defaultdict(list)
        for x in self._latencies:
            by_kind[str(x.get("kind") or "UNKNOWN")].append(x["seconds"])
        view["by_kind"] = {kind: {"events": len(values), "p50_seconds": percentile(values, 0.5),
                                  "p90_seconds": percentile(values, 0.9), "max_seconds": max(values),
                                  "within_target_pct": round(100 * sum(s <= target for s in values) / len(values), 1)}
                           for kind, values in sorted(by_kind.items())}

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
                         "rule_version": entry.get("rule_version"),   # T-828: the entry event's family rule version
                         "gates": {"risk_gate_at_entry": evidence.get("risk_gate_at_entry"),
                                   "backtest_gate": (entry.get("detail") or {}).get("backtest_gate")}})
        self.store.record_outcomes(rows)


    async def slow_pass(self, now: datetime | None = None) -> int:
        """Equity ideas (15m bars of watchlist / active symbols) and intraday option ideas (5m bars of F&O symbols
        with a daily bias). Same simulation as before, on cached incremental bars, in priority order within a
        time budget; symbols not reached this time go first next time."""
        now = now or self.clock()
        mode, open_ids = await self._pass_mode(now)
        if mode is None:
            return 0
        token = _EXITS_ONLY.set(open_ids)   # this pass only (reset below, never left on the caller's context)
        try:
            with stage_timing.scope() as stages:   # T-3013: this pass's stage seconds (pass_record line)
                return await self._slow_pass(now, mode, stages)
        finally:
            _EXITS_ONLY.reset(token)

    async def _slow_pass(self, now: datetime, mode: str, stages: dict | None = None) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        _PASS_LANE.set("slow")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the budget starts
        open_past = await asyncio.to_thread(self.store.open_ids_before, today)   # T-3013 (drop_settled_past)
        settled = _SETTLED_PAST.set((today, open_past))
        try:
            return await self._slow_pass_body(now, mode, scan, today, stages if stages is not None else {})
        finally:
            _SETTLED_PAST.reset(settled)

    async def _slow_pass_body(self, now: datetime, mode: str, scan: dict, today: date, stages: dict) -> int:
        history_before = self.history_calls["slow"]
        began = clk.monotonic()
        mark = stage_timing.clock()
        deadline = began + self.tuning.slow_budget_s
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = self.params()
        self.option_bars = bar_source.option_bars_source(params)   # T-1552
        tokens, _contracts = await self.catalogue()
        start = shared.session.fetch_start(today - timedelta(days=21))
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
                                 "open_past_ideas": len(_SETTLED_PAST.get()[1]), "own_levels_open": own_open})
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
        spots = _index_spots(params)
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
        moved: list[Idea] = []
        for (idea, minutes, token, held, start), good in zip(plans, ok):
            if not good:
                continue
            option = idea.kind == "OPTION"
            contexts = () if option else daily_contexts(
                idea.symbol, daily.get(idea.symbol) or [], lookback=params["equity"]["breakout"]["lookback_sessions"])
            spot = self.cache.bars(held, "5m", start) if option and held is not None else None
            try:
                if own_levels.advance(idea, self.cache.bars(token, interval[minutes], start), minutes, now, params,
                                      contexts, spot):
                    moved.append(idea)
            except (KeyError, TypeError, ValueError) as exc:   # one bad record never stops the pass; nothing is saved
                _log.warning("idea_own_levels_failed idea_id=%s symbol=%s error=%s", idea.idea_id, idea.symbol,
                             type(exc).__name__)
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
        try:
            heap = {**pass_record.heap_gauge(self), **trimmed}
        except Exception as exc:  # noqa: BLE001 - measurement never fails a pass
            heap = {"error": type(exc).__name__}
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
                collected: list[Idea] = []
                for symbol in ready:
                    self._slow_seen[symbol] = clk.monotonic()
                    intraday = self.cache.bars(tokens[symbol], "15m", start)
                    sessions = sorted({b.session for b in intraday})[-15:]
                    mark = stage_timing.clock()
                    collected += simulate_equity(symbol, daily_of[symbol], intraday, 15, sessions, params)
                    stage_timing.lap("simulate_equity_s", mark)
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
        token = _EXITS_ONLY.set(open_ids)   # this pass only (reset below)
        try:
            return await self._fast_pass(now, frozen)
        finally:
            _EXITS_ONLY.reset(token)

    async def _fast_pass(self, now: datetime, frozen: bool) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        _PASS_LANE.set("fast")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the pass clock starts
        history_before = self.history_calls["fast"]
        began = clk.monotonic()
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = self.params()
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
            created = await self._paper_trials(clock(), index_list, contracts, shared.session.fetch_start(today),
                                               began + self.tuning.fast_budget_s, params, _EXITS_ONLY.get())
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

    async def _renew_stream_leases(self, today: date, params: dict) -> None:
        """T-1552 / T-1553: lease the option contracts of open positions and active / waiting option ideas into the
        engine's stream (bars + tick tape). Not in a sandbox run (its bars are recorded), not with the engine's bars
        switched off (ORCHESTRATOR_ENGINE_BARS=false: an engine incident, unit tests); never fails the pass."""
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            # T-1148: every open status (picks.OPEN_STATUSES), so a carried idea past its first target stays leased
            active = [row for status in OPEN_STATUSES
                      for row in await asyncio.to_thread(self.store.ideas, status, 5000, None, False, 0, "none")]
            waiting = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
            links = await asyncio.to_thread(self.store.links, ("ENTERED",))
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_lease_targets_failed error=%s", type(exc).__name__)
            return
        try:   # T-1314 / T-2112: the option cards the Desk shows today (pending and held queue rows), newest first
            from ideas.ideas.monitor import held_floor
            from ideas.inbox import HELD_BACKTEST
            cards = await asyncio.to_thread(self.store.inbox.select, statuses=["PENDING_APPROVAL", HELD_BACKTEST],
                                            categories=["OPTION_IDEA"], oldest_first=False, limit=5000,
                                            not_before=held_floor(today))
        except Exception as exc:  # noqa: BLE001 - the ideas' own leases still go out
            _log.warning("stream_lease_cards_failed error=%s", type(exc).__name__)
            cards = []
        targets = lease_targets(active, waiting, links, ENTRY_PENDING_STATUSES, desk_cards=cards)
        if targets["D"] or targets["C"]:
            await self.stream_leases.renew(self.manager.client, targets)

    def _evening_list(self, today: date) -> set[str]:
        """T-3195: the stream-only stocks the collector took at start, read once a day. A missing or stale list only means more
        names asked for once: the engine answers UNIVERSE and they are not asked for again."""
        memo = getattr(self, "_evening_list_memo", None)
        if memo is None or memo[0] != today:
            from shared.contracts import evening_stream_list
            memo = (today, {n.upper() for n in evening_stream_list.names_for(evening_stream_list.data_dir(), today)[0]})
            self._evening_list_memo = memo
        return memo[1]

    async def _lease_scan_stocks(self, today: date, params: dict, tokens: dict[str, int], contracts: dict, scan: dict) -> None:
        """T-3195: a stock the settled morning scan added goes on the stream today, through a lease (StreamLeases.lease_stocks).
        Same conditions as the option leases; never fails the pass."""
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            on_stream = await asyncio.to_thread(self._evening_list, today)
            wanted = scan_stock_targets(scan.get("watchlist"), tokens, on_stream | {s.upper() for s in contracts})   # F&O: always on
            await self.stream_leases.lease_stocks(self.manager.client, wanted, today)
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_stock_lease_failed error=%s", type(exc).__name__)
        self.engine_bars.leased_stocks = set(self.stream_leases.stock_tokens)


    async def _lease_picks(self, picks: dict[int, str], params: dict) -> None:
        """T-2430: the paper trials' picked contracts go on the stream (StreamLeases.lease_picks) before the pass reads
        their 1-minute bars, only with ideas.option_bars_lease_picks on (default off: no pick lease) and at most
        ideas.option_bars_pick_lease_max held, while ideas.option_bars_source is measure or stream (kite_history:
        nothing leased), with leasing on, a live engine and outside a sandbox run. Never fails the pass."""
        limit = pick_lease_max(params)
        if (not picks or limit <= 0 or getattr(self, "option_bars", bar_source.KITE_HISTORY) == bar_source.KITE_HISTORY
                or not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        await self.stream_leases.lease_picks(self.manager.client, picks, limit)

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

    async def _option_quotes(self, contracts: list[dict]) -> dict:
        """The stop watch's live option quotes of ``contracts`` (T-1990, liquidity.watch_quotes): the engine stream's
        answer for every contract it holds (the ACTIVE ideas' contracts are leased in tier D every pass), a fresh
        complete book or, for a thin contract, its last packet with its own exchange time; only the rest goes through
        the gate's waiting read (REST, taped). Before, every contract went through the waiting read: a thin contract
        without a complete book fresh within 10 s waited on Insight's REST batch, and while that batch was pending or
        backing off the idea read UNAVAILABLE ('no live quote came back', 1-6 ACTIVE ideas a pass live on 30 Oct)
        although the stream held its price. The verdict is unchanged: stop_quote_state still judges the quote's own
        exchange time against the 60 s limit, so an old last packet is STALE (named), never CLEAR."""
        return await liquidity.watch_quotes(contracts)

    async def _stop_watch(self, ideas_today: list[dict], now: datetime) -> frozenset[str]:
        """T-939: the underlyings (idea symbols) whose ACTIVE option idea has a fresh live quote at or through its
        current stop, now or on an earlier pass while it stayed ACTIVE (sticky: a quote seen mid-bar may bounce back
        before the bar closes, but that bar's low is then still through the stop). Never raises. Every verdict
        (CROSSED, CLEAR, STALE, UNAVAILABLE with its reason) is shown in ``state.timeliness.stop_watch``: a missing quote
        is reported, never a silent miss, and a STALE or UNAVAILABLE quote never moves anything (fail closed). The stop
        itself is decided by each idea's own closed bars. The degraded log line names the STALE / UNAVAILABLE ideas."""
        active = [i for i in ideas_today if i.get("status") == "ACTIVE"
                  and i.get("family") in STAGED_FAMILIES | INTRADAY_OPTION_FAMILIES]
        live_ids = {i["idea_id"] for i in active}
        self._stop_crossed = {k: v for k, v in self._stop_crossed.items() if k in live_ids}
        view = {"as_of": now.isoformat(), "enabled": self.tuning.stop_watch, "max_age_s": None, "active": len(active),
                "counts": {s: 0 for s in (STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE)}, "ideas": []}
        self.state.setdefault("timeliness", {})["stop_watch"] = view
        if not active or not self.tuning.stop_watch:
            return frozenset()
        try:
            max_age = quote_max_age_seconds()
        except QuoteAgeNotConfigured:   # T-2500: no limit configured = no stop-watch read (fails closed)
            _log.warning("idea_stop_watch_quote_age_not_configured")
            return frozenset()
        view["max_age_s"] = max_age
        # T-2890: today's F&O continuous open (shared.session, IST via ideas.clock); a quote of before it is STALE
        day = now.astimezone(clk.IST).date()
        sched = shared.session.load()
        opened = sched.at(day, sched.open_time(day, "FO"))
        contracts = [i["contract"] for i in active if isinstance(i.get("contract"), dict)
                     and i["contract"].get("tradingsymbol")]
        try:
            answers = await self._option_quotes(contracts) if contracts else {}
        except Exception as exc:  # noqa: BLE001 - every idea is then UNAVAILABLE, with this reason
            _log.warning("idea_stop_watch_quotes_failed error=%s", type(exc).__name__)
            answers, failed = {}, f"option quote read failed ({type(exc).__name__})"
        else:
            failed = None
        for item in active:
            ts = str((item.get("contract") or {}).get("tradingsymbol") or "").upper()
            answer = answers.get(ts) if ts else None
            if answer is None:
                answer = (None, failed or ("the idea has no contract" if not ts else
                                           "no live quote came back for this contract in this pass"))
            verdict = stop_quote_state(item.get("stop"), answer, now, max_age, opened)
            if verdict["state"] == STOP_CROSSED:
                self._stop_crossed.setdefault(item["idea_id"], verdict["quote_at"])
            view["counts"][verdict["state"]] += 1
            view["ideas"].append({"idea_id": item["idea_id"], "symbol": item.get("symbol"), "tradingsymbol": ts or None,
                                  "stop": item.get("stop"), **verdict,
                                  "crossed_at": self._stop_crossed.get(item["idea_id"])})
        stale_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_STALE))
        unavailable_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_UNAVAILABLE))
        self._report_stop_watch(view, stale_ids, unavailable_ids, now)
        return frozenset(i.get("symbol") for i in active if i["idea_id"] in self._stop_crossed)

    def _report_stop_watch(self, view: dict, stale_ids: tuple, unavailable_ids: tuple, now: datetime) -> None:
        """T-1464 (live 23 Oct 14:08-15:14 IST: 'Idea stop watch degraded' 29 times in 66 min). The old line fired on
        every change of the STALE / UNAVAILABLE id set, and that set changes on nearly every pass: an ACTIVE stock
        option's Kite quote timestamp moves only when the exchange sends a new packet (desk quote tape, 23 Oct
        14:20-15:15: Kite REST quotes arrived p50 28 s / p90 52 s old, a contract's next new timestamp p90 95 s
        later), so ideas cross the 60 s limit and back all day. That is real (fail closed, kept in
        ``state.timeliness.stop_watch``), but one incident, not 29 warnings. Now: ONE warning when the watch becomes
        degraded (counts, the ids, the commonest reasons and what still decides exits), one more only when quotes go
        missing (UNAVAILABLE appears) inside it, an info summary at most every STOP_WATCH_REPORT_S while it lasts, and
        an info line with its length when every watched idea is fresh again. T-1834: the incident state is the shared
        IncidentLog made in __init__ (was an uninitialised getattr copy of it)."""
        incident, at = self._stop_watch_incidents, now.timestamp()
        if not stale_ids and not unavailable_ids:
            # T-1990: recovered only once clean for STOP_WATCH_RECOVER_S (one clean pass between degraded ones is
            # still the same incident); the first clean pass starts that clock
            clean_since = self._stop_watch_clean_since
            if clean_since is None:
                self._stop_watch_clean_since = clean_since = at
            if at - clean_since >= STOP_WATCH_RECOVER_S:
                incident.recovered("", at=at)
            return
        self._stop_watch_clean_since = None
        reasons: dict[str, list[str]] = defaultdict(list)
        for row in view["ideas"]:
            if row["state"] in (STOP_STALE, STOP_UNAVAILABLE):
                reasons[re.sub(r"\d+s old", "Ns old", str(row.get("reason") or "-"))].append(row["idea_id"])
        # T-1990: every degraded idea is named under its cause (the 26 Oct line listed ids with no reason per id)
        top = "; ".join(f"{len(ids)} x {r} ({','.join(sorted(ids))})"
                        for r, ids in sorted(reasons.items(), key=lambda kv: (-len(kv[1]), kv[0])))
        line = (f"active={view['active']} stale={len(stale_ids)} unavailable={len(unavailable_ids)} "
                f"limit_s={view['max_age_s']:.0f} reasons={top} stale_ids={','.join(stale_ids) or '-'} "
                f"unavailable_ids={','.join(unavailable_ids) or '-'}")
        incident.failed("", f"{line} (stops of these ideas are still decided by the closed 1-minute bar rule)",
                        worse=bool(unavailable_ids), at=at)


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


    async def _paper_trials(self, at: datetime, index_list: list, contracts: dict[str, list[Contract]],
                            session_start: datetime, deadline: float, params: dict, open_ids) -> int:
        """T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): the pre-registered forward paper trials on the
        index bars this pass already holds (ideas/ideas/paper_trials.py). Each trade is saved as its own idea of the
        trial's family with notify off (reason paper_trial): shown on the Desk as Being tested on paper, never an
        alert, never Ready to take. An exits-only pass advances the open trial ideas only. Returns ideas saved."""
        from ideas.ideas import paper_trials as pt
        today = at.astimezone(IST).date()
        by_root = {t.root: t for t in index_list}   # the followed indices by option root (NIFTY, BANKNIFTY)
        nifty = by_root.get("NIFTY")
        if nifty is None:
            return 0
        nifty1 = self.cache.bars(nifty.token, "1m", session_start)
        nifty5 = pt.five_minute(nifty1, at)
        state: dict[str, str] = {}
        plans, waiting = [], []
        for trial in pt.TRIALS:
            target = by_root.get(trial.root)
            if target is None:
                state[trial.ticket] = f"{trial.symbol} is not an index followed today"
                continue
            try:
                p = pt.params_of(trial)
            except (OSError, ValueError, KeyError) as exc:
                state[trial.ticket] = f"not run: {exc}"[:200]
                continue
            one = nifty1 if target is nifty else self.cache.bars(target.token, "1m", session_start)
            day = nifty5 if target is nifty else pt.five_minute(one, at)
            closed = [b for b in one if b.ts + timedelta(minutes=1) <= at]

            def first_open(start, rows=closed):
                inside = [b for b in rows if start <= b.ts < start + pt.STEP]
                return float(min(inside, key=lambda b: b.ts).open) if inside else None
            history = None
            if trial.kind == "supertrend":
                five_start = five_minute_start(today)
                await self._warm_earlier_sessions([target.token], today, deadline)
                grouped: dict[date, list[Bar]] = {}
                for b in self.cache.bars(target.token, "5m", five_start):
                    if b.session < today:
                        grouped.setdefault(b.session, []).append(b)
                history = [sorted(v, key=lambda b: b.ts) for _, v in sorted(grouped.items())]
            prev = self._prev_context(target.symbol, today)
            pl, why = pt.plan(trial, p, params, day, first_open, contracts.get(trial.root, []), at, nifty=nifty5,
                              prev_low=getattr(prev, "low", None), history=history)
            if pl is None:
                state[trial.ticket] = why
                if why == pt.WAITING_ENTRY and open_ids is None and (c := pt.waiting_contract(
                        trial, p, params, day, contracts.get(trial.root, []), nifty=nifty5,
                        prev_low=getattr(prev, "low", None), history=history)) is not None:
                    waiting.append(c)
                continue
            plans.append((pl, p, day))
        planned = {pl.contract.instrument_token: pl.contract.tradingsymbol for pl, _, _ in plans}
        # T-2430 / T-2981: on the stream from the signal on, when ideas.option_bars_lease_picks is on
        if planned or waiting:
            await self._lease_picks({**planned, **{c.instrument_token: c.tradingsymbol for c in waiting}}, params)
        if planned:
            await self._prefetch([(token, "1m", session_start) for token in planned], at, False, deadline)
        ideas, quoted = [], list(waiting)
        for pl, p, day in plans:
            idea, why = pt.idea_of(pl, p, params, day, self.cache.bars(pl.contract.instrument_token, "1m", session_start),
                                   contract_payload)
            state[pl.trial.ticket] = why or ("open" if idea.status == "ACTIVE" else "closed")
            if idea is None or idea.status == "ACTIVE":
                quoted.append(pl.contract)
            if idea is not None and (open_ids is None or idea.idea_id in open_ids):
                ideas.append(idea)
        self.state["paper_trials"] = {"at": at.isoformat(), "trials": state,
                                      "quotes": await self._tape_trial_quotes(quoted)}
        # saved only when a trial idea changed since the last pass (a new event or status): no whole-day commit a minute
        seen = self.state.setdefault("paper_trials_saved", {})
        changed = [i for i in ideas if seen.get(i.idea_id) != (len(i.events), i.status)]
        if not changed:
            return 0
        saved = await self._commit(changed, at, params)
        seen.update({i.idea_id: (len(i.events), i.status) for i in changed})
        return saved

    def start_option_lane(self, at: datetime) -> asyncio.Future | None:
        """T-3266 (owner 8 Nov 2026): the options alert lane for the close before ``at``, its own task beside the fast
        pass, one at a time (ideas/ideas/option_lane/live.py)."""
        return self.option_lane.start(at)


    async def _tape_trial_quotes(self, contracts: list[Contract]) -> dict[str, str]:
        """T-2981 (owner decision 6 Nov 2026 05:40 IST): a trial idea has no inbox card, so no card quote prices its
        paper entry; only the recorded tape can (paper_ledger.entry_fill TAPE), and the stream's ticks alone never reach
        that tape. The waiting read (stream first, else one REST batch; live quotes only, nothing while the market is
        quiet) tapes what it got, so the fill is a recorded price only when a real quote existed then, otherwise it
        stays FALLBACK = MODELLED. Evidence only: nothing reads this answer to decide anything. -> {tradingsymbol:
        "recorded" or the reason} for the pass state. Never raises."""
        if not contracts:
            return {}
        answers = await liquidity.prefetch_contract_quotes([contract_payload(c) for c in contracts]) or {}
        out = {}
        for c in contracts:
            quote, why = answers.get(c.tradingsymbol.upper()) or (None, "no quote was returned")
            out[c.tradingsymbol] = "recorded" if quote else str(why)[:120]
        return out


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
                    self.start_option_lane(started)   # T-3266: the options alert lane, its own task per close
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
