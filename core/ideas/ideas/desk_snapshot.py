"""T-1380: the one writer of the Desk / monitor view (GET /api/ideas/monitor).

Owner 22 Oct 2026: every open screen made the Orchestrator rebuild /monitor (read the stores, annotate every card, wait
for quotes: ~3 s per build, every ~10 s per screen). Now ONE component per process builds the view once per change and
keeps it in memory with its version; every GET is served from it in milliseconds, and screens learn about a new build
from the existing event stream (``monitor_changed`` on GET /api/ideas/events) instead of rebuilding by polling.
It replaces the router's T-262 single-flight window and T-570 ETag window (one component, no second engine).

What triggers a build (per (mode, segment); every view of it is rendered from the same build):
* a GET finds no current snapshot (first read, after a write through the ideas router, after a change hint);
* a change hint on the T-586 bus (new idea / idea state, inbox row, alert, position, quote freshness) while a screen
  read this key in the last VIEWER_LEASE_SECONDS: one build after PUSH_COALESCE_SECONDS, then ``monitor_changed``;
* with an open position (prices move without a hint), a price refresh shortly before the price window ends while viewed.
No screen open: no build at all.

When a snapshot is current (else the GET joins the one build in flight, or starts it, and waits for it; it never sees a
body from before a write or a change it could know about):
* same write generation as the router (no approve / link / scan write since) and no write in progress;
* with a change bus: no change hint since the build started, and younger than the idle window (no open position:
  MONITOR_IDLE_REVALIDATE_SECONDS, the T-570 bound for clock-driven checks) or the price window (an open position: the
  configured monitoring.poll_seconds unless overridden), both far under monitoring.quote_stale_seconds;
* without a bus (tests, replay): younger than MONITOR_REUSE_SECONDS (the T-262 window).

T-2252 (perf probe 29-30 Oct: the global alerts poll ``view=alerts`` 0.6-3.7 s off-market while the snapshot is served
in 7-18 ms): off-market every first read after the idle window waited for a full build (stores, card annotation, quote
and Tracker reads) although no price, scan or tick can change. Off-market (shared.session.quiet_since, on the monitor
clock) a snapshot whose build STARTED inside the current quiet spell and that only aged (same write generation, no
write in progress, no change hint since) is served at once, with its true ``built_at`` / ``age_seconds``, while one
background build replaces it (announced as ``monitor_changed`` when its version differs). A write or a change hint still
makes the read wait; in the session, without a bus, or when the calendar cannot say (None), nothing changes.
T-3589 (owner log 14 Nov, a Saturday: 'Desk refresh took 3.5-5.8 s' all day while a jobs batch loaded the PC): that
background build ran after every 30 s idle window although the list cannot change off-market, so a screen kept the
build running on a timer. A kept build younger than QUIET_REBUILD_SECONDS is now served with no build at all.

T-3114: a hidden tab's safety read (``hidden``: the tab that owns sound, about once a minute) is served the kept snapshot at
once while one background build replaces it, as an off-market read is, in the session too and after a change hint: it never
waits for a build, and the build's ``monitor_changed`` wakes the tab when the body differs. It is no screen, so it renews no
viewer lease (no push or price-refresh builds follow it). Its first read, with nothing kept, still waits.

T-3314 (slow list 11 Nov: GET /api/ideas/desk/view p95 8.0 s, p50 15 ms): with no open position a build is current for
the 30 s idle window only, so the Desk's page opens and its 120 s safety re-reads, in the session, waited for a full
build (stores, card annotation, quotes) although the Desk page re-reads its view at once on ``desk_view_changed``. The Desk
view's GET (``latest(key, wait=False)``) is served the kept build while one background build replaces it; the new build's
``monitor_changed`` makes a new Desk view, announced to the page. A write since the kept build (approve, link, scan) still
makes it wait, as does a first read with nothing kept.

T-3280 / T-3300 (perf capture 9-11 Nov: GET /monitor and ?view=alerts 0.6-2.0 s in session): a screen's read of a build
that only AGED past the 30 s idle window (no open position, no write, no change hint since) waited for a full build. It is
served the kept build while one background build replaces it; that build's ``monitor_changed`` makes the screen re-read
(useGlobalAlerts re-reads on it). A new alert never waits longer: it always comes with a change hint (alert_raised, an
inbox or idea change), and a read after a hint still waits for the build, as before; so does a read with an open position
past its price window, a write since the build, or nothing kept.

Honest data: a served body carries ``snapshot: {built_at, age_seconds, build_seconds, version}`` (also as headers), and
every quote age is computed at SERVE time: each open position's quote_age_seconds grows by the whole seconds since the
build, and a FRESH quote that passed monitoring.quote_stale_seconds is served STALE. Decision support only: nothing here
writes, approves or places anything; it only decides when the existing read model is rebuilt.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from ideas import stage_timing

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

monotonic = time.monotonic           # tests and benchmarks replace it
QUIET_HINTS = frozenset({"alert_acked", "monitor_changed", "desk_view_changed"})   # never enter the monitor body
VIEWER_LEASE_SECONDS = 45.0          # a key read within this is "on a screen" (3 desk polls at monitoring.poll_seconds)
PUSH_COALESCE_SECONDS = 0.25         # a burst of change hints becomes one build
REFRESH_LEAD_SECONDS = 1.0           # a price refresh starts this much (plus the last build time) before the window ends
# T-3589: off-market a kept build of this quiet spell is served with NO background build until it is this old (technical
# bound, no trading value): only clock-driven checks (alert expiry, lapses) can change it, and they show at most this late
QUIET_REBUILD_SECONDS = 900.0


def aged_active(rows: Any, elapsed: int, stale_limit: Any, states: dict | None = None) -> Any:
    """Open-position rows with their quote ages as of now: ``elapsed`` whole seconds after the build. A FRESH quote that
    passed ``stale_limit`` (monitoring.quote_stale_seconds) is STALE; MARKET_CLOSED stays as it is. ``states`` maps a row
    key to the full row's quote_state (the compact alerts rows carry no state). New dicts; the snapshot is unchanged."""
    if not isinstance(rows, list) or elapsed <= 0:
        return rows
    out = []
    for row in rows:
        age = row.get("quote_age_seconds") if isinstance(row, dict) else None
        if not isinstance(age, (int, float)) or isinstance(age, bool):
            out.append(row)
            continue
        row = {**row, "quote_age_seconds": round(age + elapsed, 1)}
        price = row.get("price")
        if isinstance(price, dict) and isinstance(price.get("age_seconds"), (int, float)):   # T-1327: its age counts up too
            row["price"] = {**price, "age_seconds": round(price["age_seconds"] + elapsed, 1)}
        state = row.get("quote_state") or (states or {}).get(str(row.get("key") or row.get("position_id")))
        if state == "FRESH" and isinstance(stale_limit, (int, float)) and row["quote_age_seconds"] > stale_limit:
            row["quote_stale"] = True
            if "quote_state" in row:
                row["quote_state"] = "STALE"
        out.append(row)
    return out


class _Flight:
    __slots__ = ("task", "started", "changes", "generation", "force")

    def __init__(self, force: bool) -> None:
        self.task: asyncio.Task | None = None
        self.started = False
        self.changes = self.generation = -1
        self.force = force


class MonitorSnapshot:
    """The current /monitor build per key, its renders per view, and the one build in flight per key.

    ``build(key)`` (async) returns the full body; ``render(result, view)`` returns the JSON-able shaped view;
    ``encode(encoded, view)`` returns (bytes, etag); ``writes`` is the router's {"generation", "active"} counter;
    ``windows()`` returns (reuse_s, idle_s, price_s or None); ``bus`` is the T-586 change bus (or None)."""

    def __init__(self, build: Callable[[Any], Awaitable[dict]], render: Callable[[dict, str | None], dict],
                 encode: Callable[[dict, str | None], tuple[bytes, str]], writes: dict,
                 windows: Callable[[], tuple], bus=None, slow_seconds: Callable[[], float] | None = None,
                 wall: Callable[[], datetime] | None = None) -> None:
        self.build, self.render, self.encode, self.writes, self.windows = build, render, encode, writes, windows
        self.wall = wall   # T-2252: the monitor clock (aware datetime) for the off-market rule; None: rule off
        self.slow_seconds = slow_seconds   # the router's MONITOR_SLOW_SECONDS, read per call (tests patch it)
        self.bus = bus if bus is not None and hasattr(bus, "add_listener") else None
        self.entries: dict[Any, dict] = {}
        self.flights: dict[Any, _Flight] = {}
        self.viewed: dict[Any, float] = {}
        self.changes = 0                     # relevant change hints seen (the bus seq also counts our own pushes)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stats = {"builds": 0, "served": 0, "joined": 0, "pushed": 0, "push_builds": 0, "refresh_builds": 0,
                      "quiet_kept": 0, "quiet_skipped": 0, "hidden_kept": 0, "pushed_kept": 0, "aged_kept": 0}
        self._lock = threading.Lock()
        self._push_handle = None
        self._timers: dict[Any, Any] = {}
        if self.bus is not None:
            self.bus.add_listener(self.on_change)

    # ---------------------------------------------------------------- invalidation (any thread)
    def on_change(self, body: dict) -> None:
        """Change-bus listener (writer thread): a hint that can enter the body makes every snapshot old and, while a
        screen is open, schedules one push build on the event loop."""
        if body.get("type") in QUIET_HINTS:
            return
        with self._lock:
            self.changes += 1
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._arm_push)
        except RuntimeError:   # loop closed between the check and the call
            pass

    # ---------------------------------------------------------------- state
    def current(self, key) -> dict | None:
        entry = self.entries.get(key)
        if entry is None or entry["generation"] != self.writes["generation"] or self.writes["active"]:
            return None
        reuse, idle, price = self.windows()
        age = monotonic() - entry["built_mono"]
        if self.bus is None:
            return entry if age < reuse else None
        if entry["changes"] != self.changes:
            return None
        window = idle if entry["idle"] else (price if price is not None else entry["poll_seconds"])
        return entry if age < max(window, reuse) else None

    def quiet_kept(self, key) -> dict | None:
        """T-2252: the kept snapshot an off-market read is served at once (see the module notes), else None."""
        entry = self.entries.get(key)
        if (entry is None or self.bus is None or entry.get("started_wall") is None
                or entry["generation"] != self.writes["generation"] or self.writes["active"]
                or entry["changes"] != self.changes):
            return None
        import shared.session
        since = shared.session.quiet_since(self.wall())
        return entry if since is not None and entry["started_wall"] >= since else None

    def _leased(self, key) -> bool:
        return monotonic() - self.viewed.get(key, -1e18) < VIEWER_LEASE_SECONDS

    def _flight(self, key, force: bool = False) -> asyncio.Task:
        """The build a reader may join: the one in flight when it started after the last change and write (or has not
        started yet), else a new one queued behind it. Builds of one key never overlap."""
        flight = self.flights.get(key)
        if flight is not None and flight.task is not None and not flight.task.done():
            fresh = (not flight.started or (flight.changes == self.changes
                                            and flight.generation == self.writes["generation"]))
            if fresh and (not force or not flight.started or flight.force):
                self.stats["joined"] += 1
                return flight.task
            prev = flight.task
        else:
            prev = None
        flight = _Flight(force)
        flight.task = asyncio.ensure_future(self._run(key, flight, prev))
        flight.task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never "exception not retrieved"
        self.flights[key] = flight
        return flight.task

    async def _run(self, key, flight: _Flight, prev: asyncio.Task | None) -> dict:
        if prev is not None:
            await asyncio.wait([prev])
        flight.started = True
        flight.changes, flight.generation = self.changes, self.writes["generation"]
        clean = self.writes["active"] == 0
        started = monotonic()
        started_wall = self.wall() if self.wall is not None else None
        self.stats["builds"] += 1
        result = await self.build(key)
        done = monotonic()
        stages = dict(stage_timing.current() or {})   # T-3065: this task's build; the read names the step that waited
        config = result.get("config") or {}
        active = result.get("active")
        entry = {"result": result, "built_mono": done, "built_at": datetime.now(timezone.utc).isoformat(),
                 "build_seconds": round(done - started, 3), "stages": stages, "changes": flight.changes, "generation": flight.generation,
                 "started_wall": started_wall,
                 "idle": isinstance(active, list) and not active, "renders": {}, "aged": {},
                 "poll_seconds": float(config.get("poll_seconds") or 15.0),
                 "stale_limit": config.get("quote_stale_seconds"),
                 "states": {str(r.get("key") or r.get("position_id")): r.get("quote_state")
                            for r in active or [] if isinstance(r, dict)}}
        if clean and self.writes["active"] == 0 and self.writes["generation"] == flight.generation:
            old = self.entries.get(key)
            self.entries[key] = entry
            if old is not None and old["result"].get("version") != result.get("version"):
                self._publish(key, entry)
            self._arm_refresh(key, entry)
        return entry

    # ---------------------------------------------------------------- push (event loop)
    def _arm_push(self) -> None:
        if self._push_handle is None and self.loop is not None:
            self._push_handle = self.loop.call_later(PUSH_COALESCE_SECONDS, self._push)

    def _push(self) -> None:
        self._push_handle = None
        if self.writes["active"]:   # the write's own end bumps the generation; build after it
            self._arm_push()
            return
        for key in [k for k in list(self.viewed) if self._leased(k)]:
            if self.current(key) is None:
                self.stats["push_builds"] += 1
                self._flight(key)

    def _arm_refresh(self, key, entry: dict) -> None:
        """An open position: rebuild shortly before the price window ends, while a screen reads this key."""
        old = self._timers.pop(key, None)
        if old is not None:
            old.cancel()
        if entry["idle"] or self.bus is None or self.loop is None or not self._leased(key):
            return
        _, _, price = self.windows()
        window = price if price is not None else entry["poll_seconds"]
        delay = max(1.0, window - entry["build_seconds"] - REFRESH_LEAD_SECONDS)
        try:
            self._timers[key] = self.loop.call_later(delay, self._refresh, key, entry)
        except RuntimeError:
            pass

    def _refresh(self, key, entry: dict) -> None:
        self._timers.pop(key, None)
        if self.entries.get(key) is entry and self._leased(key):
            self.stats["refresh_builds"] += 1
            self._flight(key, force=True)

    def _publish(self, key, entry: dict) -> None:
        if self.bus is None or not hasattr(self.bus, "change"):
            return
        mode, segment = key if isinstance(key, tuple) and len(key) == 2 else ("live", None)
        self.stats["pushed"] += 1
        self.bus.change("monitor_changed", [f"{mode}:{segment or 'all'}"], version=entry["result"].get("version"),
                        built_at=entry["built_at"], segment=segment or "all")

    # ---------------------------------------------------------------- serve (event loop)
    def write_kept(self, key) -> dict | None:
        """T-3314: the kept build when no write was made or is in progress since it (it may only have aged or been
        hinted), else None."""
        entry = self.entries.get(key)
        if entry is None or entry["generation"] != self.writes["generation"] or self.writes["active"]:
            return None
        return entry

    def aged_kept(self, key) -> dict | None:
        """T-3280: the kept build of a screen's read when it only aged past the idle window: no open position (its prices
        keep the price window), no write made or in progress and no change hint since it was built, else None."""
        entry = self.write_kept(key)
        if entry is None or self.bus is None or not entry["idle"] or entry["changes"] != self.changes:
            return None
        return entry

    async def _entry(self, key, hidden: bool, pushed: bool = False) -> tuple[dict, str]:
        """The build a read is served from and how (the rules of ``serve``); a non-hidden read renews the viewer lease.
        ``pushed``: the reader is told of the next build by a push (the Desk view), so it is served the kept build while
        one background build replaces it, unless a write was made since (T-3314)."""
        self.loop = asyncio.get_running_loop()
        if not hidden:
            self.viewed[key] = monotonic()
        entry, how = self.current(key), "unchanged"
        if entry is None:
            entry = self.quiet_kept(key)
            if entry is not None:
                self.stats["quiet_kept"] += 1
                if monotonic() - entry["built_mono"] < QUIET_REBUILD_SECONDS:   # T-3589: no timer build off-market
                    self.stats["quiet_skipped"] += 1
                    return entry, "kept"
            elif hidden and (entry := self.entries.get(key)) is not None:
                self.stats["hidden_kept"] += 1
            elif pushed and (entry := self.write_kept(key)) is not None:
                self.stats["pushed_kept"] += 1
            elif not hidden and (entry := self.aged_kept(key)) is not None:
                self.stats["aged_kept"] += 1
            if entry is not None:
                how = "kept"
                self._flight(key)   # the one background build (joins a fresh one in flight)
            else:
                entry, how = await asyncio.shield(self._flight(key)), "rebuilt"
        return entry, how

    async def latest(self, key, wait: bool = True) -> tuple[dict, dict]:
        """T-3266: the build result a read of ``key`` would be served from (same rules as ``serve``: current, kept or
        rebuilt) and its meta {built_at, age_seconds, version}, for the Desk view (ideas/desk_view.py). The result is
        shared: the caller never changes it. Renews the viewer lease, so change hints keep rebuilding it while the Desk
        is open. T-3314: ``wait=False`` (a Desk GET; its page re-reads on ``desk_view_changed``) is served the kept build
        at once while one background build replaces it, unless a write was made since or nothing is kept."""
        entry, _how = await self._entry(key, False, pushed=not wait)
        elapsed = int(max(0.0, monotonic() - entry["built_mono"]))
        return entry["result"], {"built_at": entry["built_at"], "age_seconds": elapsed,
                                 "version": entry["result"].get("version"), "stale_limit": entry["stale_limit"],
                                 "states": entry["states"]}

    async def serve(self, key, view: str | None, hidden: bool = False) -> tuple[bytes, str, str, dict]:
        """(body, etag, how, meta) for one GET: how is 'unchanged' (the current snapshot), 'kept' (off-market or a hidden
        tab's read, served while one background build replaces it, T-2252, T-3114) or 'rebuilt'."""
        entry, how = await self._entry(key, hidden)
        self.stats["served"] += 1
        render = entry["renders"].get(view)
        if render is None:   # once per build and view, in a worker thread (a 250 KB body never encodes on the loop)
            render = entry["renders"][view] = asyncio.ensure_future(asyncio.to_thread(self._encode, entry, view))
            render.add_done_callback(lambda t: t.cancelled() or t.exception())
        encoded, body, etag = await asyncio.shield(render)
        elapsed = int(max(0.0, monotonic() - entry["built_mono"]))
        if elapsed and isinstance(encoded.get("active"), list) and encoded["active"]:
            aged = entry["aged"].get(view)
            if aged is None or aged[0] != elapsed:
                body, etag = await asyncio.to_thread(self._age, entry, encoded, view, elapsed)
                entry["aged"][view] = (elapsed, body, etag)
            else:
                body, etag = aged[1], aged[2]
        meta = {"built_at": entry["built_at"], "age_seconds": elapsed, "build_seconds": entry["build_seconds"],
                "version": entry["result"].get("version")}
        suffix = json.dumps(meta, separators=(",", ":")).encode()
        if body.endswith(b"}") and body != b"{}":
            body = body[:-1] + b',"snapshot":' + suffix + b"}"
        return body, etag, how, {**meta, "stages": entry["stages"]}   # not in the body: request timing only

    def _encode(self, entry: dict, view: str | None) -> tuple[dict, bytes, str]:
        started = time.perf_counter()
        encoded = self.render(entry["result"], view)
        shaped = time.perf_counter()
        body, etag = self.encode(encoded, view)
        # the render stage left the build line when rendering moved here (once per build and view): a slow render is
        # reported on its own line, same threshold as monitor_build_slow (T-866)
        total = time.perf_counter() - started
        limit = self.slow_seconds() if self.slow_seconds is not None else None
        if limit is not None and total >= limit:
            _log.warning("monitor_render_slow view=%s total_s=%.3f render=%.3f encode=%.3f bytes=%d", view or "all",
                         total, shaped - started, total - (shaped - started), len(body))
        return encoded, body, etag

    def _age(self, entry: dict, encoded: dict, view: str | None, elapsed: int) -> tuple[bytes, str]:
        patched = {**encoded, "active": aged_active(encoded["active"], elapsed, entry["stale_limit"], entry["states"])}
        return self.encode(patched, view)
