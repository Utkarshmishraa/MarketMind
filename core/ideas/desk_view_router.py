"""T-3266: GET /api/ideas/desk/view, the Desk's one prepared read (rows: ideas/desk_view.py).

The view is built from the one /monitor build (ideas/ideas/desk_snapshot.py MonitorSnapshot.latest) and kept in memory
with its version:

* built when its data changes: a change hint on the T-586 bus (new idea, idea state, inbox row, alert, position, the
  monitor's own rebuild) while a Desk read this view in the last DESK_LEASE_SECONDS, one build after COALESCE_SECONDS;
  with an open position, again every monitoring poll period (prices move without a hint);
* served from memory: a GET whose monitor build is the one the view was made from returns the kept bytes (an
  If-None-Match of its ETag gets 304); only a newer monitor build makes a new view; a GET never waits for a monitor
  build while one is kept and no write was made since (T-3314: the build runs behind it and is pushed);
* a new version is announced as ``desk_view_changed`` on GET /api/ideas/events, so the Desk re-reads it at once.

A monitor build that fails is served as every part "could not be read" with the reason (and retried on the next read).
Decision support only: nothing here writes, approves or orders anything.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from ideas import desk_view, desk_view_days, idea_detail
from ideas.http_perf import etag_matches, route_at
from shared.observability.step_timing import SERVER_TIMING, StepTimer

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

monotonic = time.monotonic       # tests replace it
KEY = ("live", None)             # the Desk reads every segment of the live monitor
DESK_LEASE_SECONDS = 150.0       # a Desk read within this is "open" (above the stream's 120 s safety re-read)
COALESCE_SECONDS = 0.3           # a burst of change hints becomes one build
QUIET = frozenset({"desk_view_changed"})   # never enter the view
IDEAS_KEPT = 64                  # owner 9 Nov: selected ideas' cases kept (each until its idea or the monitor changes)


class DeskView:
    """The kept Desk view and the one build of it at a time."""

    def __init__(self, latest, bus=None, indices=None, watch=None, detail=None, standing=None) -> None:
        self.latest = latest                 # async (key) -> (monitor result, meta)
        self.detail = detail                 # owner 9 Nov: async (event_id) -> the idea's full record (case-file read)
        self.ideas: dict[str, tuple[tuple, bytes]] = {}   # event_id -> (inputs, body) of the selected ideas' cases
        self.indices = indices or (lambda: None)   # the last index answer the service already read (no read here)
        self.standing = standing             # owner 19 Nov 2026: () -> {family: its paper only view} (ideas/family_standing.views)
        self.watch = watch                   # T-3287: async () -> the Watch band's inputs (desk_view._watch)
        self.bus = bus if bus is not None and hasattr(bus, "add_listener") else None
        self.entry: dict | None = None       # {body, etag, version, inputs, built_at, build_ms}
        self.viewed = -1e18
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = asyncio.Lock()
        self.stats = {"builds": 0, "served": 0, "pushed": 0}
        self._push = self._timer = None
        if self.bus is not None:
            self.bus.add_listener(self.on_change)

    def leased(self) -> bool:
        return monotonic() - self.viewed < DESK_LEASE_SECONDS

    # ---------------------------------------------------------------- push (any thread -> event loop)
    def on_change(self, body: dict) -> None:
        loop = self.loop
        if body.get("type") in QUIET or loop is None or loop.is_closed() or not self.leased():
            return
        try:
            loop.call_soon_threadsafe(self._arm)
        except RuntimeError:   # the loop closed between the check and the call
            pass

    def _arm(self, delay: float = COALESCE_SECONDS) -> None:
        if self._push is None and self.loop is not None:
            self._push = self.loop.call_later(delay, self._fire)

    def _fire(self) -> None:
        """A pushed build: it never waits for a monitor build while holding the lock (T-3281: a change hint made it
        hold the lock for a whole monitor build, 1-5 s in the session, so every Desk GET in that window queued behind
        it); the monitor build it starts announces ``monitor_changed``, which builds the next view here."""
        self._push = None
        if self.leased():
            task = asyncio.ensure_future(self.ensure(wait=False))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())

    def _arm_refresh(self, result: dict | None) -> None:
        """An open position: build again after the monitoring poll period while a Desk is open."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        active = (result or {}).get("active") or []
        live = [r for r in active if isinstance(r, dict) and r.get("quote_state") != "MARKET_CLOSED"]
        if not live or self.loop is None or not self.leased():
            return
        period = float(((result or {}).get("config") or {}).get("poll_seconds") or 15.0)
        self._timer = self.loop.call_later(period, self._fire)

    # ---------------------------------------------------------------- build / serve (event loop)
    async def ensure(self, wait: bool = True) -> dict:
        """The current view: the kept one when it was made from the monitor build a read is served now, else a new one.
        ``wait=False`` (a GET, T-3314): the monitor's kept build is used while one background build replaces it (its
        ``monitor_changed`` hint builds the next view here and ``desk_view_changed`` tells the page); a write since it
        still waits."""
        self.loop = asyncio.get_running_loop()
        async with self.lock:
            try:
                result, meta = await self.latest(KEY, wait=wait)
            except Exception as exc:  # noqa: BLE001 - served as "could not be read", retried on the next read
                detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
                _log.warning("desk_view_monitor_failed reason=%s", detail)
                return await self._store(None, None, str(detail), keep=False,
                                         watch=await self._watch())
            watch = await self._watch()
            inputs = (meta.get("version"), _watch_stamp(watch))
            if self.entry is not None and self.entry["inputs"] == inputs and meta.get("version"):
                return self.entry
            entry = await self._store(result, meta, None, keep=True, inputs=inputs, watch=watch)
            self._arm_refresh(result)
            return entry

    async def _watch(self) -> dict | None:
        """T-3287: the Watch band's inputs; a failed read is that part's reason, never a failed Desk."""
        if self.watch is None:
            return None
        try:
            return await self.watch()
        except Exception as exc:  # noqa: BLE001 - the Watch band says it could not be read
            _log.warning("desk_view_watch_failed error=%s", type(exc).__name__)
            return {"error": f"the watch list could not be read ({type(exc).__name__})"}

    async def _store(self, result, meta, error, keep: bool, inputs=None, watch=None) -> dict:
        started = time.perf_counter()
        # owner 12 Nov 2026: the night's paper priority list (a setup that works on paper: its rows first, labelled)
        from ideas import clock
        from ideas.ideas import priority_list
        priority = await asyncio.to_thread(priority_list.current, clock.today().isoformat())
        standing = await asyncio.to_thread(self._standing)
        body = await asyncio.to_thread(desk_view.build, result, meta, error, watch, priority, standing,
                                       True)
        build_ms = round((time.perf_counter() - started) * 1000, 1)
        built_at = datetime.now(timezone.utc).isoformat()
        raw = json.dumps({**body, "built_at": built_at, "build_ms": build_ms}, separators=(",", ":")).encode()
        entry = {"body": raw, "etag": f'"desk-{body["version"]}"', "version": body["version"],
                 "inputs": inputs if keep else None, "built_at": built_at,
                 "build_ms": build_ms}
        self.stats["builds"] += 1
        old, self.entry = self.entry, entry
        if old is not None and old["version"] != entry["version"]:
            self._publish(entry)
        return entry

    def _standing(self) -> dict | None:
        """The paper only families' views; a failed read is logged and the rows are served as they are (never a failed Desk)."""
        if self.standing is None:
            return None
        try:
            return self.standing()
        except Exception as exc:  # noqa: BLE001
            _log.warning("desk_view_standing_failed error=%s", type(exc).__name__)
            return None

    def _publish(self, entry: dict) -> None:
        if self.bus is None or not hasattr(self.bus, "change"):
            return
        self.stats["pushed"] += 1
        self.bus.change("desk_view_changed", ["desk"], version=entry["version"], built_at=entry["built_at"])

    async def idea(self, event_id: str, steps: StepTimer | None = None) -> bytes:
        """Owner 9 Nov 2026: one selected idea's case cards (ideas/idea_detail.py), built on demand and kept until the
        monitor build, the idea's record or the index levels change. T-2938: ``steps`` names where a slow read waited
        (monitor build, case-file record, watch inputs, cards) as Server-Timing, so the next slow click names its step."""
        steps = steps if steps is not None else StepTimer()
        # T-3461 (in-app timing 13 Nov: 531 ms against 500 ms, in the session): the click waited for the whole monitor
        # build (1-5 s in the session) whenever one was due, although the Desk it was clicked on shows the kept build.
        # Like the Desk view's GET (T-3314) it is served the kept build at once (a write since still waits); only an idea
        # the kept build does not have waits for the newest build before it is answered "no longer in Ideas".
        result, meta = await self.latest(KEY, wait=False)
        row, lane = idea_detail.find(result, event_id)
        if row is None:
            result, meta = await self.latest(KEY)
            row, lane = idea_detail.find(result, event_id)
        steps.lap("monitor")
        if row is None:
            raise HTTPException(404, "This idea is no longer in Ideas")
        full = row
        if self.detail is not None:
            try:
                full = await self.detail(event_id) or row
            except Exception as exc:  # noqa: BLE001 - the list row's facts are served; the card says less, never fails
                _log.warning("desk_idea_detail_failed event=%s error=%s", event_id, type(exc).__name__)
        steps.lap("detail")
        watch = await self._watch() or {}
        steps.lap("watch")
        levels = watch.get("levels") if isinstance(watch.get("levels"), dict) else {}
        indices = self.indices()
        inputs = (meta.get("version"), _stamp_of(indices), json.dumps(levels, sort_keys=True, default=str),
                  hashlib.sha1(json.dumps(full, sort_keys=True, default=str).encode()).hexdigest())
        kept = self.ideas.get(event_id)
        if kept is not None and kept[0] == inputs and meta.get("version"):
            steps.lap("kept")
            return kept[1]
        idea_id = (full.get("payload") or {}).get("idea_id")
        body = await asyncio.to_thread(idea_detail.build, full, lane, alerts=idea_detail.idea_alerts(result, idea_id),
                                       levels=levels, index_now=idea_detail.index_prices(indices))
        raw = json.dumps(body, separators=(",", ":"), default=str).encode()
        self.ideas.pop(event_id, None)
        self.ideas[event_id] = (inputs, raw)
        while len(self.ideas) > IDEAS_KEPT:
            self.ideas.pop(next(iter(self.ideas)))
        steps.lap("cards")
        return raw

    async def serve(self) -> dict:
        self.viewed = monotonic()
        self.stats["served"] += 1
        return await self.ensure(wait=False)


def _stamp_of(indices) -> str | None:
    """When the index answer was received (a new answer makes a new view)."""
    return ((indices or {}).get("orchestrator") or {}).get("received_at") if isinstance(indices, dict) else None


def _watch_stamp(watch) -> str | None:
    """The Watch band's inputs as one short stamp (a new list answer or new levels make a new view)."""
    if not isinstance(watch, dict):
        return None
    live = watch.get("live") if isinstance(watch.get("live"), dict) else {}
    kept = {**watch, "live": {k: v for k, v in live.items() if k != "as_of"}}   # the answer's own clock is not a change
    return hashlib.sha1(json.dumps(kept, sort_keys=True, default=str).encode()).hexdigest()[:12]


def watch_roots() -> tuple[str, ...]:
    """The index roots on the Watch band: the options lane's own list (config/ideas.yaml option_lane.index_roots), so every
    index the lane fires on shows the level it fires at (owner 13 Nov 2026: SENSEX, FINNIFTY and the other indices too).
    An unreadable list raises (the Watch band then says it could not be read; never a guessed list)."""
    from ideas.ideas.option_lane import check
    from shared.contracts.ideas_params import load_params
    return check.settings(load_params())["index_roots"]


async def watch_inputs(live_read, store, now: datetime, scanner=None) -> dict:
    """T-3287: the Watch band's inputs: the index levels of the session in hand (else the next one) as the options lane
    reads them, and the watchlist-live answer (``live_read``: the premarket router's shared read, one answer for every tab).
    Owner 12 Nov 2026: ``scanner`` = the Next up scanner's view (IdeasService.next_up.view, in memory), the Desk's line."""
    from ideas.ideas.option_lane.live import missing_levels, previous_levels
    day, off = watch_day(now)
    roots = watch_roots()
    levels = await asyncio.to_thread(lambda: previous_levels(store, day, roots))
    return {"levels": levels, "levels_missing": missing_levels(levels, roots),   # T-3494: said, never silently dropped
            "session": day.isoformat(), "off_session": off, "special": special_note(now, day),
            "live": await live_read() if live_read is not None else None,
            "scanner": scanner() if scanner is not None else None,
            "clock": silence_clock(now),   # T-3773: the silence card's time line (shared.session)
            "experimental": await asyncio.to_thread(experimental_inputs, store)}


def silence_clock(now: datetime) -> dict | None:
    """T-3773: when the market next opens or closes, in words; an unreadable calendar names no time (never a guess)."""
    from ideas import desk_view_silence
    try:
        return desk_view_silence.market_clock(now)
    except Exception as exc:  # noqa: BLE001 - the silence card then names no time
        _log.warning("desk_view_clock_unreadable error=%s", type(exc).__name__)
        return None


def experimental_inputs(store) -> dict:
    """Owner 16 Nov 2026: the experimental hedge and sell ideas (ideas/experimental_ideas.py, the newest run of each)
    and the newest holding review (ideas/holding_review.py), read-only; a failed read is said, never an empty list."""
    from ideas import experimental_ideas, holding_review
    from ideas.paper_ledger import PaperLedger, ledger_path
    try:
        review = holding_review.read(PaperLedger(ledger_path(store.database_path)))
    except Exception as exc:  # noqa: BLE001 - the review rows say it could not be read
        _log.warning("desk_view_holding_review_unreadable error=%s", type(exc).__name__)
        review = None
    return experimental_ideas.read_view(store, review)


SPECIAL_PENDING_NOTE = ("Today's special session has no times confirmed from the exchange circular yet, so the options "
                        "lane does not run today and no index option alert can fire.")


def special_note(now: datetime, day, schedule=None, params: dict | None = None) -> str | None:
    """T-3259 (Muhurat 8 Nov 2026: the Desk read like a quiet day for index options): one plain line for the index rows
    on a special session, from the session owner (shared.session) and the lane's own window (option_lane.fire.window):
    the session's name and the candle closes the lane alerts on (a Muhurat 14:20 open: 14:25 to 15:25), or why it does
    not run (today's special session times not confirmed; a session too short for the window). None on a regular day."""
    import shared.session
    from ideas.ideas.option_lane import check, fire
    from shared.contracts.ideas_params import load_params
    sched = schedule or shared.session.load()
    if sched.day_state(now.astimezone(shared.session.IST).date()) == shared.session.SPECIAL_PENDING:
        return SPECIAL_PENDING_NOTE
    special = sched.special_session(day) if day is not None else None
    if special is None:
        return None
    name = str(getattr(special, "name", "") or "Special session")
    win = fire.window(day, check.settings(params if params is not None else load_params()), sched)
    if win is None:
        return (f"{name} (a special session): too short for the options lane's entry window, so no index option "
                f"alert can fire in it.")
    return (f"{name} (a special session): the options lane runs, and an index option alert can fire on a candle "
            f"closing from {win.start:%H:%M} to {win.end:%H:%M}.")


def watch_day(now: datetime):
    """(the session the Watch band is for, off-session?) on the session calendar (shared.session): the session in hand
    while prices can move; off-session (a holiday, weekend, evening or early morning) the NEXT session, whose levels are
    the last session's high and low (owner 10 Nov 2026: the old rule took the last session itself off-session, so a
    holiday showed the levels of the session before it)."""
    import shared.session
    from shared.session import IST
    current = shared.session.session_of(now)
    if current is not None and shared.session.quiet_since(now) is None:
        return current, False
    today = now.astimezone(IST).date()
    day = today if shared.session.session_open_at(today) is not None else shared.session.next_session(today)
    if day == current:   # today's session is over: the next one
        day = shared.session.next_session(day)
    return day, True


def build_router(monitor_snapshot, bus=None, indices=None, watch=None, detail=None, standing=None) -> APIRouter:
    router = APIRouter()
    view = DeskView(monitor_snapshot.latest, bus, indices, watch, detail, standing)
    router.desk_view = view
    days = desk_view_days.DayViews()
    router.desk_days = days

    @router.get("/api/ideas/desk/view")
    async def desk_view_read(request: Request, testRun: str | None = Query(default=None, max_length=80),  # noqa: N803
                             review: str | None = Query(default=None, max_length=10)):
        """The Desk's whole first view, ranked act now / watch / info (ideas/desk_view.py), from memory. T-3293:
        ``testRun`` = a Test a day run's replayed day (SIMULATED), ``review`` = one session's ideas and alerts
        (ideas/desk_view_days.py; the live view's path below is unchanged)."""
        if testRun is not None:
            if not desk_view_days.RUN_ID.match(testRun):
                raise HTTPException(422, "testRun is not a run id")
            if days.replay is None:
                days.replay = desk_view_days.replay_reader(request.app)
            return Response(content=await days.run(testRun), media_type="application/json",
                            headers={"Cache-Control": "no-cache"})
        if review is not None:
            now = datetime.now(timezone.utc)
            try:
                session = desk_view_days.review_session(review, now)
            except desk_view_days.ReviewValueError as exc:
                raise HTTPException(422, str(exc)) from None
            if days.story is None:
                days.story = desk_view_days.story_reader(request.app)
            raw = await days.review(session, desk_view_days.review_session("today", now))
            return Response(content=raw, media_type="application/json", headers={"Cache-Control": "no-cache"})
        started = time.perf_counter()
        entry = await view.serve()
        headers = {"ETag": entry["etag"], "Cache-Control": "no-cache", "X-Desk-View-Built-At": entry["built_at"],
                   "Server-Timing": f"serve;dur={(time.perf_counter() - started) * 1000:.1f}, build;dur={entry['build_ms']}"}
        if etag_matches(request.headers.get("if-none-match"), entry["etag"]):
            return Response(status_code=304, headers=headers)
        return Response(content=entry["body"], media_type="application/json", headers=headers)

    @router.get("/api/ideas/desk/idea/{event_id}")
    async def desk_idea_read(event_id: str):
        """Owner 9 Nov 2026: the selected idea's case cards (decision, levels, exit liquidity, plan, past results, its
        alerts) and the facts the page reads itself for it (size, option strike, chart); read-only."""
        if not event_id or len(event_id) > 120:
            raise HTTPException(422, "event_id is required")
        steps = StepTimer()
        raw = await view.idea(event_id, steps)
        return Response(content=raw, media_type="application/json",
                        headers={"Cache-Control": "no-cache", SERVER_TIMING: steps.header()})

    return router


async def detail_reader(router: APIRouter, event_id: str) -> dict | None:
    """The idea's full record from the ideas router's own case-file read (GET /api/ideas/inbox/{event_id}), in-process."""
    route = route_at(router, "/api/ideas/inbox/{event_id}")
    response = await route.endpoint(event_id=event_id, mode="live", fresh=False)
    body = json.loads(response.body)
    return body.get("item") if isinstance(body, dict) else None
