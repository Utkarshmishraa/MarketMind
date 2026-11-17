"""The My strategies reads of the live options lane (moved out of live.py, T-3861): the rows my_strategies.scan judges at
a close, the bars they need, the pass's state on the service and one plain warning when setups reach the lane late.

T-3861 (live 17 Nov 2026, the same pattern as T-3465 / T-3617 on 11-13 Nov): 46 stock setups were MISSED, seen 17-18 min
after the 09:45 and 10:00 candles, in alphabetical bursts (10:02 360ONE..BANDHANBNK, 10:03 BANKBARODA..GODFRYPHLP, 10:17
ABCAPITAL..ZYDUSLIFE) while the index setups of 10:00 arrived in 11 s; from 10:30 every stock was on time. Root cause:
the old reader warmed each symbol's closed sessions (21 days of 15-minute bars, one non-urgent read per symbol) and read
today's 1-minute bars under ONE shared 4 s deadline, and only inside the 4 minutes after a setup's candle closed. About 20
warm reads fit in one close, the 1-minute reads found the deadline already spent while any symbol was cold, so the ~225
stocks became judgeable a slice of the alphabet per close over three candle windows, and a candle a symbol could not be
judged on in its own window was first judged in the next one, 15 min late. Now:

* The warm-up runs on its own task at every close from the lane's first close (and after a restart), never in the lane's
  own close and never only in the due minutes: non-urgent reads (the limiter puts every urgent read first) until the
  next 1-minute close on the session's grid (pacing.next_bar_close), so one warm-up never overlaps the next; ~225
  symbols at the measured ~5 warm reads per second are warm within the first minute. A recorded-day replay awaits it
  in place, so a replay stays deterministic.
* A due close reads only the newest 1-minute bars of warm symbols, with its own ``live.BARS_S`` budget (unchanged).
* A symbol whose earlier sessions are not in yet is not judged (its indicators would answer no data and that candle
  would be lost silently); it is counted as loading and judged once warm, on its own closed candles. If that candle is
  old by then, the lane's own rule (runner: first seen too long after its candle) records MISSED, never a late alert.
* A setup that reaches the lane later than the lane's ``hard_delay_s`` (ideas.yaml option_lane, the same bound every
  lane decision is judged on) is said in ONE warning per close with its cause; the service state says in words what
  the last scan judged, or that no scan has run yet.
Timing comes from the session owner only (my_strategies.latest_close / due on shared.session's grid)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas import clock as clk
from ideas.clock import IST
from ideas.ideas import my_strategies, ports
from ideas.ideas.index_targets import index_targets
from ideas.ideas.option_lane.fire import listed_roots
from ideas.ideas.pacing import next_bar_close

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
# T-3861 target, measured 17 Nov 2026: the index setups of the 10:00 candle reached the lane 11 s after it closed; a stock
# setup is judged in the first lane close after its candle (close + the worker's settle) the same way. Above the lane's
# hard_delay_s it is said as late (one warning per close).


def _close_of(signal: dict) -> datetime | None:
    bar = signal.get("trigger_bar") or {}
    try:
        return datetime.fromisoformat(str(bar["ts_open"])) + timedelta(minutes=int(str(bar["tf"]).rstrip("m")))
    except (KeyError, TypeError, ValueError):
        return None


def _hhmm(at: datetime) -> str:
    return f"{at.astimezone(IST):%H:%M}"


def _span(seconds: float) -> str:
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def hard_seconds(params: dict | None) -> float | None:
    """The lane's own late bound (ideas.yaml option_lane.hard_delay_s); None when it cannot be read (no warning)."""
    from ideas.ideas.option_lane import check
    try:
        return float(check.settings(params)["hard_delay_s"])
    except Exception:  # noqa: BLE001 - the lane itself fails closed on a broken block; here only the warning is left out
        return None


class MineReads:
    """One per LiveLane: the scan's memory (``seen``), the warm series and the background warm-up."""

    def __init__(self, service) -> None:
        self.service = service
        self.seen: dict = {}                 # (family, symbol) -> last candle close judged today
        self.warm: dict = {}                 # (day, token) -> service clock when its closed sessions were in
        self.warm_task: asyncio.Future | None = None
        self.since: datetime | None = None   # the first close this reader saw (said until a scan runs)
        self.judged: tuple | None = None     # (newest candle close, setups judged for it so far)

    def _wanted(self, settings, day: date, tokens: dict, contracts: dict) -> list[tuple[str, int, bool]]:
        live = settings.live()
        index_list, _ = index_targets({"index_targets": list(settings.index_roots)})
        roots = listed_roots(contracts, day)   # an underlying with no contract listed today is never scanned
        indexes = {t.root: t.token for t in index_list if t.root in roots}
        wanted = [(root, token, True) for root, token in indexes.items()]
        if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
            listed = None if any(s.watchlist is None for s in live) else frozenset().union(*(s.watchlist for s in live))
            wanted += [(s, tokens[s], False) for s in sorted(roots) if s in tokens and s not in indexes
                       and (listed is None or s.upper() in listed)]
        return wanted

    async def _warm_up(self, cold: list[int], day: date, at: datetime, warm_from: datetime,
                       session_start: datetime) -> None:
        """The closed sessions' 15-minute bars of ``cold`` symbols, then their day's 1-minute bars, non-urgent until the
        next 1-minute close. A symbol is warm once its closed sessions are in; a failed read is tried again then."""
        svc = self.service
        try:
            deadline = clk.monotonic() + max(0.0, (next_bar_close(at, 1) - svc.clock()).total_seconds())
            ok = await svc._prefetch([(token, "15m", warm_from) for token in cold], at, False, deadline)
            got = [token for token, done in zip(cold, ok) if done]
            now = svc.clock()
            for token in got:
                self.warm[(day, token)] = now
            if got:   # the first read of the day's minutes, so a due close reads only its newest minute
                await svc._prefetch([(token, "1m", session_start) for token in got], at, False, deadline)
        except Exception as exc:   # noqa: BLE001 - the next close warms again; the scan judges only warm symbols
            _log.warning("my_strategies_warm_failed error=%s", type(exc).__name__)

    async def _start_warm(self, wanted, day: date, at: datetime, warm_from: datetime, session_start: datetime) -> int:
        """Starts the warm-up of the cold symbols when none is running; the number still cold."""
        if self.warm and next(iter(self.warm))[0] != day:
            self.warm.clear()
        cold = [token for _, token, _ in wanted if (day, token) not in self.warm]
        if cold and (self.warm_task is None or self.warm_task.done()):
            work = self._warm_up(cold, day, at, warm_from, session_start)
            if ports.bars() is not None:   # a recorded-day replay: in place, so every run judges the same rows
                await work
                cold = [token for _, token, _ in wanted if (day, token) not in self.warm]
            else:
                self.warm_task = asyncio.ensure_future(work)
        return len(cold)

    async def signals(self, at: datetime, tokens: dict, contracts: dict, params: dict | None = None) -> list[dict]:
        """The My strategies signals of the candles closed by ``at`` (my_strategies.scan, unchanged): only in the minutes
        after a live setup's candle closed (my_strategies.due); the warm-up runs at every close."""
        svc = self.service
        settings = await asyncio.to_thread(my_strategies.load)   # a config file read: off the event loop
        schedule = getattr(getattr(svc, "sessions", None), "schedule", None)
        day = at.astimezone(IST).date()
        live = settings.live()
        if not live:
            return []
        self.since = self.since or at
        session_start = shared.session.fetch_start(day, schedule=schedule)
        warm_from = shared.session.fetch_start(day - timedelta(days=settings.warm_days), schedule=schedule)
        wanted = self._wanted(settings, day, tokens, contracts)
        cold = await self._start_warm(wanted, day, at, warm_from, session_start)
        if not my_strategies.due(settings, at, schedule):
            if "option_lane_my_strategies" not in svc.state:
                svc.state["option_lane_my_strategies"] = {
                    "at": None, "symbols": len(wanted), "judged": None, "loading": cold,
                    "words": f"Not scanned yet since {_hhmm(self.since)}" + (f"; {cold} symbols loading" if cold else "")}
            return []
        ready = [w for w in wanted if (day, w[1]) in self.warm]
        newest = max((c for c in (my_strategies.latest_close(s.minutes, at, schedule) for s in live) if c is not None),
                     default=None)
        # T-4042 (live 17 Nov 2026, 15:18-15:25: "124 symbols' minute bars not in yet" and the lane's index reads
        # BarsLate): a stock's minutes end at its own segment's continuous close, so it is never behind a later candle
        stocks_end = my_strategies.stock_close(day, schedule)

        def behind(token: int, is_index: bool) -> bool:
            held = svc.cache.bars(token, "1m", session_start)
            due = newest if is_index or newest is None or stocks_end is None else min(newest, stocks_end)
            return due is not None and (not held or held[-1].ts + timedelta(minutes=1) < due)
        from ideas.ideas.option_lane import live as lane_live   # its BARS_S: the one bound of a close's urgent reads
        await svc._prefetch([(token, "1m", session_start) for _, token, is_index in ready if behind(token, is_index)],
                            at, True, clk.monotonic() + lane_live.BARS_S)
        lagging = sum(1 for _, token, is_index in ready if behind(token, is_index))
        nifty_token = next((token for root, token, _ in wanted if root == "NIFTY"), None)
        nifty = svc.cache.bars(nifty_token, "1m", session_start) if nifty_token is not None else None
        index_list, _ = index_targets({"index_targets": list(settings.index_roots)})
        trend = any(s.config["extras"]["day_week_trend"]["enabled"] for s in live)
        day_keys = {t.root: t.daily_key for t in index_list} if trend else {}
        stored = await asyncio.to_thread(svc.store.daily_bars_since, sorted(day_keys.values()),
                                         day - timedelta(days=400)) if day_keys else {}
        rows = []
        for root, token, is_index in ready:
            expiries = [c.expiry for c in contracts.get(root, []) if c.expiry >= day]
            closed_days = [(b.session, float(b.close)) for b in stored.get(day_keys.get(root), [])] if root in day_keys else None
            rows.append(my_strategies.Row(root, is_index, my_strategies.series_of(
                svc.cache.bars(token, "15m", warm_from), svc.cache.bars(token, "1m", session_start), day, schedule),
                min(expiries).isoformat() if expiries else None, token, closed_days))
        if self.seen and next(iter(self.seen.values())).astimezone(IST).date() != day:
            self.seen.clear()
        signals, stats = await asyncio.to_thread(my_strategies.scan, settings, rows, nifty, at, self.seen)
        if newest is not None and stocks_end is not None:
            newest = min(newest, stocks_end)   # the words name the stocks' last candle, never one of the closing auction
        self._say(at, newest, len(wanted), len(wanted) - len(ready), lagging, stats, settings)
        self._late(signals, day, params, {root for root, _, is_index in wanted if is_index})
        return signals

    def _say(self, at: datetime, newest, symbols: int, loading: int, lagging: int, stats: dict, settings) -> None:
        """The service state: this pass's counts and, in words, what has been judged for the newest candle so far."""
        if self.judged is None or self.judged[0] != newest:
            self.judged = (newest, 0)
        self.judged = (newest, self.judged[1] + stats["judged"])
        words = (f"Scanned at {at.astimezone(IST):%H:%M:%S}: {self.judged[1]} setups judged for the "
                 f"{_hhmm(newest)} candle on {symbols - loading} of {symbols} symbols" if newest is not None
                 else f"Scanned at {at.astimezone(IST):%H:%M:%S}: no candle closed yet")
        if loading:
            words += f"; {loading} symbols still loading their earlier sessions"
        if lagging:
            words += f"; {lagging} symbols' minute bars not in yet"
        self.service.state["option_lane_my_strategies"] = {
            "at": at.isoformat(), **stats, "symbols": symbols, "loading": loading, "lagging": lagging,
            "candle": newest.isoformat() if newest is not None else None, "judged_for_candle": self.judged[1],
            "words": words, "problems": list(settings.problems)}

    def _late(self, signals: list[dict], day: date, params: dict | None, index_roots: set) -> None:
        """One warning when setups reach the lane later than its hard_delay_s after their candle, with the cause."""
        bound = hard_seconds(params)
        if bound is None or not signals:
            return
        now = self.service.clock()
        late = [(s, close, (now - close).total_seconds()) for s in signals
                if (close := _close_of(s)) is not None and (now - close).total_seconds() > bound]
        if not late:
            return
        loading = [s for s, close, _ in late if (warm_at := self.warm.get((day, s.get("token")))) is not None
                   and warm_at > close]
        causes = []
        if loading:
            causes.append(f"{len(loading)} were still loading their earlier sessions when the candle closed")
        if len(loading) < len(late):
            causes.append(f"{len(late) - len(loading)} had their minute bars come in late")
        stocks = sum(1 for s, _, _ in late if str(s.get("symbol")) not in index_roots)
        kind = "stock" if stocks == len(late) else ("index" if stocks == 0 else "My strategy")
        _log.warning("%d %s setups arrived %s after their candle: %s", len(late), kind,
                     _span(max(seconds for _, _, seconds in late)), "; ".join(causes))
