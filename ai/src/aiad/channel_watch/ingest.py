"""The way posts arrive: the owner's Chrome extension (tools/channel-extension) POSTs each NEW message of the one channel it
is told to read; the ideas service checks the owner's local token and relays it here. This module decides what the watch does with it:

- the switch (AIAD_CHANNEL_WATCH) is off: nothing is kept ("off");
- the session owner's window (``shared.session``) does not hold ``now``, or the calendar is not available: the post is kept raw
  as a LATE READ (flagged, no trade, no evidence), never processed;
- the post's own time is far from now (the extension saw an old message: scrolled history) or after now: also a late read;
- otherwise the post goes through the whole chain (``Watcher.handle``): parse, trade book, store, evidence.

``Runtime`` also answers the extension's window question (and counts that as its heartbeat, so the card can say "waiting for the
extension" or "reading") and runs the after-day step once the day's recorded bars are final.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime
from typing import Any

from aiad.channel_watch import store
from aiad.channel_watch.contracts import IST, Post
from aiad.channel_watch.readers import Readers
from aiad.channel_watch.watcher import Watcher
from aiad.channel_watch.window import CalendarUnavailable, Clock, end_anchor, start_anchor

log = logging.getLogger(__name__)   # routed through shared logging by the service setup
SWITCH = "AIAD_CHANNEL_WATCH"
STATES = {"OFF": "The channel watch is off.",
          "NO_CALENDAR": "The trading calendar is not available: the watch reads nothing.",
          "OUTSIDE_WINDOW": "The channel watch is off outside market hours: nothing is read.",   # T-4308 item 2
          "WAITING": "Waiting for the Chrome extension: open the channel in web.telegram.org.",
          "WATCHING": "The Chrome extension is reading the channel."}
SEEN_FRESH_SECONDS = 150   # the extension asks for the window every minute; two missed asks and the card says it is waiting


def enabled() -> bool:
    """The switch: AIAD_CHANNEL_WATCH=1 (off by default)."""
    return os.environ.get(SWITCH, "0").strip() == "1"


def tick_seconds() -> float:
    """How often the after-day loop looks at the day (AIAD_CHANNEL_TICK_SECONDS)."""
    try:
        return max(1.0, min(300.0, float(os.environ.get("AIAD_CHANNEL_TICK_SECONDS", "60"))))
    except ValueError:
        return 60.0


def max_post_age_minutes() -> float:
    """How old a message may be and still count as NEW (AIAD_CHANNEL_MAX_POST_AGE_MINUTES); older is history, kept as a late read."""
    try:
        return max(1.0, min(240.0, float(os.environ.get("AIAD_CHANNEL_MAX_POST_AGE_MINUTES", "15"))))
    except ValueError:
        return 15.0


class Runtime:
    """The watch's working parts, built on first use. ``readers``, ``clock``, ``now`` and ``db`` are injectable (tests, replay)."""

    def __init__(self, readers: Readers | None = None, clock: Clock | None = None, now: Any = None, db: Any = None,
                 table: dict[str, Any] | None = None) -> None:
        self._readers, self._clock, self.db, self._table = readers or Readers(), clock, db, table
        self.now = now or (lambda: datetime.now(IST))
        self._watcher: Watcher | None = None
        self._lock = threading.Lock()

    def clock(self) -> Clock:
        """The session owner's clock (raises CalendarUnavailable when shared.session is not on the path)."""
        with self._lock:
            if self._clock is None:
                self._clock = Clock()
            return self._clock

    def watcher(self) -> Watcher:
        """The one watcher (trade book and store)."""
        with self._lock:
            clock = self._clock
        clock = clock or self.clock()
        with self._lock:
            if self._watcher is None:
                self._watcher = Watcher(self._readers, clock, db=self.db, now=self.now, table=self._table)
            return self._watcher

    # ---- the window question -------------------------------------------------------------------------------------------
    def window(self, *, heartbeat: bool = False) -> dict[str, Any]:
        """Whether the extension may read now, with the window's edges. ``heartbeat``: the caller is the extension (noted)."""
        now = self.now()
        out: dict[str, Any] = {"now": now.isoformat(timespec="seconds"), "enabled": enabled(), "in_window": False, "start": None, "end": None,
                               "trading_day": None, "start_anchor": start_anchor(), "end_anchor": end_anchor()}
        if heartbeat:
            conn = store.connect(self.db)
            try:
                store.set_meta(conn, "extension_seen_at", now.isoformat(timespec="seconds"))
            finally:
                conn.close()
        if not enabled():
            return {**out, "state": "OFF", "reason": STATES["OFF"]}
        try:
            clock = self.clock()
        except CalendarUnavailable:
            return {**out, "state": "NO_CALENDAR", "reason": STATES["NO_CALENDAR"]}
        window = clock.window(now.date())
        if window is None:
            return {**out, "trading_day": False, "state": "OUTSIDE_WINDOW", "reason": "Not a verified trading day: nothing is read."}
        out.update(trading_day=True, start=window[0].isoformat(timespec="seconds"), end=window[1].isoformat(timespec="seconds"))
        if not window[0] <= now < window[1]:
            return {**out, "state": "OUTSIDE_WINDOW", "reason": STATES["OUTSIDE_WINDOW"]}
        return {**out, "in_window": True, "state": "WATCHING", "reason": STATES["WATCHING"]}

    def status(self) -> dict[str, Any]:
        """The state in plain words: off, no calendar, outside the window, waiting for the extension, or watching."""
        w = self.window()
        conn = store.connect(self.db)
        try:
            held = store.meta(conn)
        finally:
            conn.close()
        state = w["state"]
        seen = held.get("extension_seen_at")
        if state == "WATCHING":
            fresh = seen and (self.now() - datetime.fromisoformat(seen)).total_seconds() <= SEEN_FRESH_SECONDS
            state = "WATCHING" if fresh else "WAITING"
        return {"state": state, "line": STATES[state] if state != "OUTSIDE_WINDOW" else w["reason"], "enabled": enabled(), "window": w,
                "extension_seen_at": seen, "last_post_at": held.get("last_post_at")}

    # ---- a post ------------------------------------------------------------------------------------------------------
    def ingest(self, raw: dict[str, Any]) -> dict[str, Any]:
        """One message from the extension. Returns what was done with it (accepted, or kept as a late read, or off)."""
        if not enabled():
            return {"accepted": False, "late": False, "state": "OFF", "reason": STATES["OFF"]}
        post = Post.from_dict({"post_id": raw["post_id"], "at": raw["at"], "text": raw.get("text") or "", "reply_to": raw.get("reply_to"),
                               "has_image": bool(raw.get("has_image") or raw.get("image_url"))})
        edited = bool(raw.get("edited"))
        why = self._late_reason(post, check_age=not edited)
        if why:
            conn = store.connect(self.db)
            try:
                store.save_late(conn, post, why)
            finally:
                conn.close()
            return {"accepted": False, "late": True, "state": "LATE_READ", "reason": why, "post_id": post.post_id}
        if edited:   # the channel edited a message we kept: it keeps its own (older) time, so the age rule does not apply
            done = self.watcher().edit(post)
            return {"accepted": done.get("kind") == "edited", "late": False, "state": "OK", **done}
        done = self.watcher().handle(post)
        return {"accepted": done.get("kind") != "duplicate", "late": False, "state": "OK", **done}

    def _late_reason(self, post: Post, check_age: bool = True) -> str | None:
        now = self.now()
        try:
            clock = self.clock()
        except CalendarUnavailable:
            return "late read: the trading calendar is not available"
        window = clock.window(now.date())
        if window is None or not window[0] <= now < window[1]:
            return "late read: received outside the watch window"
        if not check_age:
            return None
        age = (now - post.at).total_seconds() / 60
        if age > max_post_age_minutes():
            return f"late read: the message is {age:.0f} minutes old (history, not a new post)"
        if age < -2:
            return "late read: the message is dated in the future"
        return None

    # ---- after the close ------------------------------------------------------------------------------------------------
    def tick(self) -> None:
        """Once the day's recorded bars are final, the after-day check and the day's report row, once per day."""
        if not enabled():
            return
        try:
            clock = self.clock()
        except CalendarUnavailable:
            return
        day = clock.bars_final(self.now())
        if day is None:
            return
        conn = store.connect(self.db)
        try:
            done = store.meta(conn).get("last_report_day")
        finally:
            conn.close()
        if done != day.isoformat():
            self.watcher().finalize_day(day)


_runtime: Runtime | None = None
_guard = threading.Lock()


def runtime() -> Runtime:
    """The process's one Runtime."""
    global _runtime
    with _guard:
        if _runtime is None:
            _runtime = Runtime()
        return _runtime


def set_runtime(value: Runtime | None) -> None:
    """Tests: replace (or clear) the process's Runtime."""
    global _runtime
    with _guard:
        _runtime = value


class AfterDayLoop:
    """The background loop that runs ``Runtime.tick`` (the only thing that runs by itself)."""

    def __init__(self, rt: Runtime | None = None) -> None:
        self._rt = rt
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        """Start when the switch is on."""
        if not enabled():
            return False
        self._thread = threading.Thread(target=self._loop, name="aiad-channel-afterday", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        """End the loop."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                (self._rt or runtime()).tick()
            except Exception as exc:  # noqa: BLE001 - the loop outlives one bad tick; it is logged
                log.warning("channel_watch_tick_failed error=%s", type(exc).__name__)
            self._stop.wait(tick_seconds())


def start_if_enabled() -> AfterDayLoop | None:
    """Called by ``ai-router serve``: the after-day loop when the switch is on."""
    loop = AfterDayLoop()
    return loop if loop.start() else None

