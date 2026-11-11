"""The Charts page's ONE prepared read (owner 8 Nov 2026, Charts rebuild): GET /zerodha/chart/view.

One answer per chart view: the chart's candles with their indicators and levels, the underlying's candles of an option
or future (the pair's top pane), the ideas priced on this chart (their entry, stop, targets and underlying stop), the
option chain's OI figures when asked, and on the owner's private route (/zerodha/chart/view/mine) his recorded fills of
the contract. The browser no longer chains list -> candles -> journal -> OI reads.

Each part is prepared once per key and kept in memory: a repeat read inside its freshness answers from memory; an older
part is refreshed, and the candle part's refresh reads only the missing tail (chart_history_service.get_candles keeps
the candle store and the tail-only top-up, T-3264's first-read rule included). Two reads of one key at once share one
build. A failed part says so with its reason (status UNAVAILABLE / NOT_CAPTURED_YET + reason), never an empty list that
looks like "nothing there"; only a failed main chart fails the whole answer (its own status, as candles/history).

Read-only market data and stored fills; no orders, no credentials in the payload. Every read is injectable so tests use
fakes (never Kite, never a network call).
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable

import httpx

from shared.contracts.market_data_client import base_url as market_data_url   # T-2643: the one market-data URL rule
from shared.observability.step_timing import StepTimer

# how long a prepared part answers from memory before it is refreshed (seconds). The page reads a chart just after each
# whole minute (a bar closes), so 5 s keeps a closed bar at most 5 s late and lets a page, its other tab and the probe
# share one build. A part's own clock, never a market-hours rule: a refresh off-market reads the same stored rows.
FRESH_SECONDS = {"chart": 5.0, "journal": 5.0, "alerts": 15.0, "oi": 30.0}
# owner 10 Nov 2026 (Slow pages: Charts view p95 505-539 ms, p50 78 ms): a part older than its fresh window was rebuilt
# while the read waited (a market-data history read, the ideas list), so every read after a quiet spell paid a whole
# build. Now, up to SERVE_STALE_SECONDS, the held part is served at once and ONE background build replaces it (the next
# read, a page's poll a few seconds later, gets it); only an older or missing part is built while the read waits.
# A candle part is served stale only inside the bar it was built in (BAR_SECONDS of its interval, on the IST grid), so a
# bar that closed since is never served late: that read builds while it waits, as before.
SERVE_STALE_SECONDS = 120.0
BAR_SECONDS = {"minute": 60, "3minute": 180, "5minute": 300, "10minute": 600, "15minute": 900, "30minute": 1800,
               "60minute": 3600, "day": 86400}
def same_bar(key: tuple, built_wall: float, now_wall: float) -> bool:
    """A chart part (key ("chart", symbol, exchange, interval, range)) built in the bar ``now`` is in (the IST day's bar
    grid, IST from shared.session); any other part has no bar and may be served stale."""
    if not key or key[0] != "chart":
        return True
    from datetime import datetime
    import shared.session
    size = BAR_SECONDS.get(str(key[3]) if len(key) > 3 else "", 60)
    then, now = (datetime.fromtimestamp(t, shared.session.IST) for t in (built_wall, now_wall))
    slot = lambda d: (d.date(), (d.hour * 3600 + d.minute * 60 + d.second) // size)   # noqa: E731
    return slot(then) == slot(now)
def seconds_to_bar_close(key: tuple, now_wall: float) -> float | None:
    """Seconds from ``now_wall`` to the close of the bar it is in (same_bar's IST grid); None for a part with no bar or a
    day chart (its bar closes at midnight: nothing to prebuild)."""
    if not key or key[0] != "chart":
        return None
    interval = str(key[3]) if len(key) > 3 else ""
    size = BAR_SECONDS.get(interval)
    if size is None or interval == "day":
        return None
    from datetime import datetime
    import shared.session
    now = datetime.fromtimestamp(now_wall, shared.session.IST)
    into = now.hour * 3600 + now.minute * 60 + now.second + now.microsecond / 1e6
    return size - (into % size)


# T-3298 (in-app timing 11 Nov 10:44: /zerodha/chart/view 532 ms; 24 h p95 537 ms, browser 1.3 s, p50 86 ms): a part
# built in an earlier bar is never served (a closed bar is never late), so the first read after EVERY bar close waited for
# a whole build (a history read through market-data, the day's tail from Kite). Now, while prices can move
# (shared.session.quiet_since is None), a chart part read in the last PREBUILD_READ_WITHIN_S is built again
# BAR_SETTLE_S after its bar closes, ahead of the reads, so the page's read just after the close finds the new bar's part.
# Technical windows, no trading value.
BAR_SETTLE_S = 2.0
PREBUILD_READ_WITHIN_S = 300.0


def _prices_move() -> bool:
    from datetime import datetime
    import shared.session
    try:
        return shared.session.quiet_since(datetime.now(shared.session.IST)) is None
    except Exception:  # noqa: BLE001 - the calendar cannot say: treat as a session (fail closed: keep parts current)
        return True


WARMUP_BARS, WARMUP_DAYS = 60, 7   # T-1106: fewer bars than this on a 1D chart -> the 7 days before are added
MAX_ENTRIES = 48         # prepared parts kept (each chart key ~ 1 view); least recently used dropped first
FETCH_TIMEOUT_S = 3.0
IDEAS_PATH = "/api/ideas/list?mode=live&limit=400&session=latest&carry=true"   # the ideas service's kept-body key (T-3068)
OI_PATH = "/api/oi/analytics/{symbol}"

AVAILABLE, UNAVAILABLE = "AVAILABLE", "UNAVAILABLE"


class _Store:
    """Prepared parts in memory: key -> (built monotonic time, value), plus one in-flight build per key."""

    def __init__(self) -> None:
        self.parts: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        self.building: dict[tuple, asyncio.Future] = {}
        self.behind: dict[tuple, asyncio.Task] = {}   # at most one background rebuild per key
        self.walls: dict[tuple, float] = {}            # wall time of each part's build (the bar rule)
        self.wall: Callable[[], float] = time.time
        self.read_at: dict[tuple, float] = {}          # T-3298: when each chart part was last read (the prebuild lease)
        self.timers: dict[tuple, asyncio.TimerHandle] = {}   # T-3298: one bar-close prebuild per chart part
        self.prices_move: Callable[[], bool] = _prices_move

    def clear(self) -> None:
        for timer in self.timers.values():
            timer.cancel()
        self.timers.clear()
        self.read_at.clear()
        self.parts.clear()
        self.building.clear()
        self.behind.clear()
        self.walls.clear()

    def _arm_prebuild(self, key: tuple, build: Callable[[], Awaitable[Any]], clock: Callable[[], float]) -> None:
        """T-3298: build ``key`` again BAR_SETTLE_S after its bar closes, while it is read and prices can move."""
        wait = seconds_to_bar_close(key, self.wall())
        if wait is None or not self.prices_move():
            return
        old = self.timers.pop(key, None)
        if old is not None:
            old.cancel()

        def fire() -> None:
            self.timers.pop(key, None)
            if key not in self.parts or clock() - self.read_at.get(key, -1e18) >= PREBUILD_READ_WITHIN_S:
                return   # dropped, or nobody reads it any more: the chain of prebuilds ends here
            if key in self.building or key in self.behind:
                return
            task = asyncio.ensure_future(self._build(key, build, clock, self.parts.get(key)))
            self.behind[key] = task   # the one background build of this part (a stale read joins none of its own)
            task.add_done_callback(lambda t, k=key: (self.behind.pop(k, None), t.cancelled() or t.exception()))
        self.timers[key] = asyncio.get_running_loop().call_later(wait + BAR_SETTLE_S, fire)

    async def get(self, key: tuple, fresh_s: float, build: Callable[[], Awaitable[Any]], clock: Callable[[], float]) -> tuple[Any, str]:
        if key and key[0] == "chart":
            self.read_at[key] = clock()
        held = self.parts.get(key)
        if held and clock() - held[0] < fresh_s:
            self.parts.move_to_end(key)
            return held[1], "memory"
        if held and clock() - held[0] < SERVE_STALE_SECONDS and same_bar(key, self.walls.get(key, 0.0), self.wall()):
            self.parts.move_to_end(key)
            if key not in self.behind and key not in self.building:
                task = asyncio.ensure_future(self._build(key, build, clock, held))
                self.behind[key] = task
                task.add_done_callback(lambda t, k=key: (self.behind.pop(k, None), t.cancelled() or t.exception()))
            return held[1], "stale"
        return await self._build(key, build, clock, held)

    async def _build(self, key: tuple, build: Callable[[], Awaitable[Any]], clock: Callable[[], float],
                      held) -> tuple[Any, str]:
        running = self.building.get(key)
        if running is not None:
            return await asyncio.shield(running), "shared"
        future = asyncio.get_running_loop().create_future()
        self.building[key] = future
        try:
            value = await build()
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()   # retrieved: a failed build with no waiter is not an "unretrieved" warning
            raise
        else:
            future.set_result(value)
            self.parts[key] = (clock(), value)
            self.walls[key] = self.wall()
            self.parts.move_to_end(key)
            while len(self.parts) > MAX_ENTRIES:
                dropped, _ = self.parts.popitem(last=False)
                self.read_at.pop(dropped, None)
                timer = self.timers.pop(dropped, None)
                if timer is not None:
                    timer.cancel()
            self._arm_prebuild(key, build, clock)
            return value, "extended" if held else "built"
        finally:
            self.building.pop(key, None)


STORE = _Store()


def _upper(value: Any) -> str:
    return str(value or "").strip().upper()


def _base(name: str, default: str) -> str:
    return (os.getenv(name) or default).strip().rstrip("/")


async def _fetch_json(url: str) -> Any:
    async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_S) as client:
        response = await client.get(url)
    if response.status_code != 200:
        raise RuntimeError(f"answered HTTP {response.status_code}")
    return response.json()


def _reason(exc: BaseException) -> str:
    text = str(exc).strip()
    return text or type(exc).__name__


def ideas_on(items: Any, symbols: set[str]) -> list[dict]:
    """The ideas priced on this chart: their symbol or underlying is one of `symbols`, or their contract is."""
    out = []
    for idea in items if isinstance(items, list) else []:
        if not isinstance(idea, dict):
            continue
        names = {_upper(idea.get("symbol")), _upper(idea.get("underlying")),
                 _upper((idea.get("contract") or {}).get("tradingsymbol") if isinstance(idea.get("contract"), dict) else "")}
        if names & symbols:
            out.append(idea)
    return out


def journal_part(stored: dict, symbol: str) -> dict:
    """The trade journal's fills of `symbol` with its status. A journal that could not be read names why (never an
    empty "no trades"): NOT_CAPTURED_YET (no capture since the broker started), UNAVAILABLE (the capture failed)."""
    status = str(stored.get("status") or UNAVAILABLE)
    items = [f for f in stored.get("items") or [] if isinstance(f, dict) and _upper(f.get("symbol")) == symbol]
    reason = ""
    if status == "NOT_CAPTURED_YET":
        reason = "no fills captured from Kite since the broker started"
    elif status != AVAILABLE:
        reason = f"the fills capture failed ({stored.get('error_class') or 'unknown error'})"
    last = stored.get("last_capture") or {}
    if status == AVAILABLE and last.get("status") not in (None, AVAILABLE, "OK"):
        reason = f"the last capture failed ({last.get('error_class') or last.get('status')}); fills as last stored"
    return {"status": status, "reason": reason, "captured_at": stored.get("captured_at"), "items": items}


async def chart_view(symbol: str, interval: str, range_key: str = "1D", *, exchange: str = "", underlying: str = "",
                     underlying_exchange: str = "", mine: bool = False, oi: str = "",
                     history: Callable[..., Awaitable[dict]] | None = None, journal: Callable[[], dict] | None = None,
                     fetch_json: Callable[[str], Awaitable[Any]] | None = None, clock: Callable[[], float] = time.monotonic,
                     steps: StepTimer | None = None, store: _Store = STORE) -> dict[str, Any]:
    """The prepared chart view. `underlying`: the pair's top pane (an option's or future's underlying); `mine`: add the
    owner's fills of `symbol` (private route only); `oi`: an index whose option-chain figures to add."""
    if history is None:
        from src.services.chart_history_service import chart_history as history
    if journal is None:
        from src.services.trade_journal import stored as journal
    fetch_json = fetch_json or _fetch_json
    steps = steps if steps is not None else StepTimer()
    sym, under, oi_sym = _upper(symbol), _upper(underlying), _upper(oi)
    served: dict[str, str] = {}

    async def part(name: str, key: tuple, build: Callable[[], Awaitable[Any]], kind: str = ""):
        start = time.perf_counter()   # `name`: the step and served word; `kind`: the store's part (both panes share "chart")
        try:
            value, how = await store.get((kind or name, *key), FRESH_SECONDS[kind or name], build, clock)
            served[name] = how
            return value
        finally:
            steps.steps[name] = round((time.perf_counter() - start) * 1000, 1)

    async def prepared(s: str, ex: str) -> dict:
        body = dict(await history(s, interval, range_key, exchange=ex))
        body.pop("indicators", None)   # the page draws its indicators from the closed candles (one rule for both panes)
        rows = body.get("candles") or []
        body["range_start"] = rows[0]["time"] if rows else None
        # T-1106 (owner, live-checked 22 Oct): a one-day intraday chart right after the open carries the sessions before
        # it, so EMA 20 is drawn without a drag. Read here, in the same build: the page made it a second, chained read.
        if range_key == "1D" and interval != "day" and rows and len(rows) < WARMUP_BARS:
            try:
                older = await history(s, interval, "MAX", exchange=ex, before=int(rows[0]["time"]), days=WARMUP_DAYS)
            except Exception:
                older = None   # the selected day stays drawn; the earlier sessions are history for the indicators only
            early = [c for c in (older or {}).get("candles") or [] if c["time"] < rows[0]["time"]]
            body["candles"] = early + rows
            body["count"] = len(body["candles"])
        return body

    def candles(s: str, ex: str):
        return part("chart" if s == sym else "underlying", (s, ex, interval, range_key), lambda: prepared(s, ex), "chart")

    async def underlying_part():
        if not under or under == sym:
            return None
        try:
            return {"status": AVAILABLE, "reason": "", **(await candles(under, _upper(underlying_exchange)))}
        except Exception as exc:   # the top pane says why; the main chart still draws
            return {"status": UNAVAILABLE, "reason": _reason(exc), "candles": []}

    async def alerts_part():
        async def build():
            body = await fetch_json(_base("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:8001") + IDEAS_PATH)
            items = body if isinstance(body, list) else (body or {}).get("ideas") or (body or {}).get("items") or []
            return {"status": AVAILABLE, "reason": "", "items": items}
        try:
            body = await part("alerts", (), build)
        except Exception as exc:
            return {"status": UNAVAILABLE, "reason": f"the ideas service {_reason(exc)}", "items": []}
        return {**body, "items": ideas_on(body["items"], {s for s in (sym, under) if s})}

    async def journal_part_read():
        if not mine:
            return None
        async def build():
            return await asyncio.to_thread(journal)
        try:
            return journal_part(await part("journal", (), build), sym)
        except Exception as exc:
            return {"status": UNAVAILABLE, "reason": f"the trade journal could not be read ({_reason(exc)})", "items": []}

    async def oi_part():
        if not oi_sym:
            return None
        async def build():
            return await fetch_json(market_data_url() + OI_PATH.format(symbol=oi_sym))
        try:
            return {"status": AVAILABLE, "reason": "", "symbol": oi_sym, "body": await part("oi", (oi_sym,), build)}
        except Exception as exc:
            return {"status": UNAVAILABLE, "reason": f"the option chain {_reason(exc)}", "symbol": oi_sym, "body": None}

    main, top, alerts, fills, chain = await asyncio.gather(candles(sym, _upper(exchange)), underlying_part(), alerts_part(),
                                                          journal_part_read(), oi_part(), return_exceptions=True)
    if isinstance(main, BaseException):
        raise main
    steps.lap("view")
    return {"symbol": sym, "exchange": _upper(exchange), "interval": interval, "range": range_key,
            "chart": main, "underlying": top, "alerts": alerts, "journal": fills, "oi": chain, "served": served,
            "disclaimer": "Research only. Candles come from Zerodha Kite; lines are display aids, not signals."}
