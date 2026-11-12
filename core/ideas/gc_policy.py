"""T-2677: a full garbage collection never walks the long-lived heap again once it has proved slow.

Live 2-4 Nov 2026 the ideas loop stopped for 0.3-0.85 s every 30-90 s in session; 3 Nov's stall events carried
garbage-collection pauses of 346 and 605 ms inside them (loop_watchdog.GcPauses). A full (generation-2) collection holds
the GIL for its whole walk, so the loop and every thread stop with it. Replayed on the 4 Nov after-close copy (the real
app, the day's bar cache restored as a restart in session does): 569k objects are tracked by the collector and 431k of
them (76 %) are the bar cache's ``Bar`` rows, which live until the day ends and can never be garbage of a cycle (plain
values). Each full collection walked them all again (max 155 ms on the idle replay machine; the live process holds
more and shares its CPU).

``FreezeAfterSlowFull``: right after a full collection that took at least ``slow_ms``, every object still tracked has
just survived that collection (it is reachable, and the younger generations are empty), so it is moved to the
collector's permanent generation (``gc.freeze``) and later full collections only walk what is newer. Replay, same
copy and read mix (x10 rate, 7 min): after the warm-up the full collections took 14-41 ms (mean 22) instead of
109-156 ms (mean 140); they run more often (each is cheap), loop wake-ups over 100 ms 8 -> 3. Reference counting still frees a frozen object the
moment its last reference goes (a replaced bar series, an old build); the only cost is that a frozen object that later
becomes part of an unreachable reference cycle is not reclaimed while frozen, so the freezes are counted
(``/api/ideas/status`` event_loop.gc.freeze) and bounded by ``max_freezes``.

T-3007 (live 6 Nov 10:14:53 IST: the 24th freeze; the fast pass went from 3.5 s to 87-98 s and stayed there, full
collections 12 -> 64 a minute, every one over 100 ms, up to 771 ms, the loop thread ~100 % busy, history calls unchanged;
freezes ran about 8 an hour, so the old "capped per process" bound was reached mid-session and nothing undid it until the
night restart). At the bound the policy now THAWS (``gc.unfreeze``): the next full collection walks the whole heap once,
reclaims any frozen cycle (which also removes the reason for the bound) and, being slow, freezes the survivors again. One
long full collection per ``max_freezes`` freezes instead of every full collection for the rest of the day. Technical
bounds, no trading value. Switch: IDEAS_GC_FREEZE (default on; 0/false/no turns it off). Decision support only.

T-3065: the freeze RATE is the early sign of T-3007 (about 8 freezes an hour before the fast pass broke; a healthy day
freezes rarely because the full collections after a freeze are cheap). ``check_rate`` (called by the loop watchdog's
lag monitor) counts the freezes of the last hour and, at ``MAX_FREEZES // 3`` or more (8: the rate seen live 6 Nov),
logs ONE ``gc_freeze_rate_high`` warning per incident through shared.observability's IncidentLog and one
``gc_freeze_rate_high_recovered`` line when the rate falls back; ``/api/ideas/status`` event_loop.gc.freeze carries
``freezes_last_hour`` and ``rate_alert``. Observer only: it never changes the policy.
"""
from __future__ import annotations

import gc
import logging
import os
import threading
import time
from collections import deque
from typing import Callable

from shared.observability.incidents import IncidentLog

_log = logging.getLogger(__name__)

SLOW_FULL_MS = 100    # the slow-collection bound loop_watchdog.GcPauses already counts (technical, no trading value)
MAX_FREEZES = 24      # freezes between two thaws (technical bound on what a frozen cycle can keep until reclaimed)
# T-3061 (from T-2930 / T-3007, live 6 Nov: 186 young collections a second at CPython's default 700, 12 full a minute; 48 of
# 49 loop stalls over 500 ms held a collection over 100 ms). 4ae842812 set 10,000 unmeasured and was reverted. Now one
# setting (settings registry ops.ideas_gc_gen0_threshold, env IDEAS_GC_GEN0_THRESHOLD), UNCALIBRATED: measured 12 Nov on
# a synthetic bench only (150k long-lived tracked objects with this freeze policy, Desk-style reads of 3,000 short-lived
# rows, 1 % in cycles; 3 runs each): 700 -> 5,000 cut wall time 4.7-5.5 s -> 1.7-1.9 s, read p95 14-18 ms -> 1.5-2.3 ms,
# full collections 238 -> 22, longest full the same (15-24 ms: it is bound by the heap, not the threshold); 10,000 gained
# nothing more and doubled the longest middle collection (1-3 -> 4-6 ms). Not the real-app T-2677 replay. Outside
# GEN0_MIN..GEN0_MAX, or unreadable, the setting falls back to CPython's own 700 (exactly the behaviour before).
GEN0_DEFAULT = 5000
GEN0_MIN = 700
GEN0_MAX = 50_000
CPYTHON_GEN0 = 700


def gen0_threshold() -> int:
    """The young-generation threshold this process uses (IDEAS_GC_GEN0_THRESHOLD; CPython's 700 when out of range)."""
    try:
        value = int(os.getenv("IDEAS_GC_GEN0_THRESHOLD", str(GEN0_DEFAULT)).strip())
    except ValueError:
        return CPYTHON_GEN0
    return value if GEN0_MIN <= value <= GEN0_MAX else CPYTHON_GEN0


def apply_threshold(set_threshold: Callable[..., None] = gc.set_threshold,
                    get_threshold: Callable[[], tuple] = gc.get_threshold) -> int:
    """Set the young threshold once at service start; the older generations keep their thresholds."""
    value = gen0_threshold()
    set_threshold(value, *get_threshold()[1:])
    return value


def enabled() -> bool:
    return os.getenv("IDEAS_GC_FREEZE", "true").strip().lower() not in {"0", "false", "no", "off"}


class FreezeAfterSlowFull:
    """A ``GcPauses`` listener: after a full collection of at least ``slow_ms``, ``freeze()`` the surviving heap; after
    ``max_freezes`` of them, ``unfreeze()`` instead, so the next full collection walks and reclaims everything once."""

    def __init__(self, slow_ms: int = SLOW_FULL_MS, max_freezes: int = MAX_FREEZES,
                 freeze: Callable[[], None] = gc.freeze, frozen: Callable[[], int] = gc.get_freeze_count,
                 unfreeze: Callable[[], None] = gc.unfreeze, clock: Callable[[], float] = time.monotonic,
                 rate_alert_per_hour: int | None = None, rate_window_s: float = 3600.0) -> None:
        self.slow_ms, self.max_freezes = slow_ms, max_freezes
        self._clock, self.rate_window_s = clock, rate_window_s
        self.rate_alert_per_hour = rate_alert_per_hour or max(1, max_freezes // 3)
        self._recent: deque[float] = deque(maxlen=self.rate_alert_per_hour * 4)   # monotonic times of the newest freezes
        self.rate_alert = False
        self._incidents = IncidentLog(_log, "gc_freeze_rate_high", monotonic=clock)
        self._freeze, self._frozen, self._unfreeze = freeze, frozen, unfreeze
        self._lock = threading.Lock()
        self.freezes = 0   # since the last thaw
        self.thaws = 0
        self.last_thaw_at: float | None = None
        self.last_full_ms: int | None = None
        self.last_freeze_at: float | None = None

    def __call__(self, generation: int, ms: int) -> None:
        if generation != 2 or ms < self.slow_ms:
            return
        with self._lock:
            if self.freezes >= self.max_freezes:
                self._unfreeze()   # like the freeze: inside the stop callback, the collection is over
                self.freezes = 0
                self.thaws += 1
                self.last_thaw_at = time.time()
                return
            self._freeze()   # inside the collector's stop callback: survivors only, nothing young is left
            self.freezes += 1
            self.last_full_ms, self.last_freeze_at = ms, time.time()
            self._recent.append(self._clock())

    def _last_hour(self, now: float) -> int:
        while self._recent and now - self._recent[0] > self.rate_window_s:
            self._recent.popleft()
        return len(self._recent)

    def check_rate(self) -> bool:
        """T-3065: True while the freezes of the last hour are at the alert rate; logs once when that starts and once
        when it ends (never from inside the collector's callback: the lag monitor calls this)."""
        now = self._clock()
        with self._lock:
            count = self._last_hour(now)
            high, was = count >= self.rate_alert_per_hour, self.rate_alert
            self.rate_alert = high
        if high and not was:
            self._incidents.failed("", f"{count}_freezes_in_{int(self.rate_window_s // 60)}_min", at=now,
                                   alert_at=self.rate_alert_per_hour, thaws=self.thaws)
        elif was and not high:
            self._incidents.recovered("", at=now)
        return high

    def snapshot(self) -> dict:
        with self._lock:
            return {"on": True, "freezes": self.freezes, "max_freezes": self.max_freezes, "thaws": self.thaws,
                    "last_thaw_at": self.last_thaw_at,
                    "frozen_objects": self._frozen(), "slow_full_ms": self.slow_ms,
                    "last_full_ms": self.last_full_ms, "last_freeze_at": self.last_freeze_at,
                    "freezes_last_hour": self._last_hour(self._clock()),
                    "rate_alert_per_hour": self.rate_alert_per_hour, "rate_alert": self.rate_alert}


POLICY: FreezeAfterSlowFull | None = None
GEN0: int | None = None   # the young threshold install() set (shown in the status snapshot)


def install(pauses, policy: FreezeAfterSlowFull | None = None) -> FreezeAfterSlowFull | None:
    """Attach the policy to the process's collection timer once (service start); None when switched off."""
    global POLICY, GEN0
    GEN0 = apply_threshold()   # T-3061: independent of the freeze switch
    if not enabled():
        return None
    policy = policy or POLICY or FreezeAfterSlowFull()
    if policy not in pauses.listeners:
        pauses.listeners.append(policy)
    POLICY = policy
    return policy


def check_rate() -> bool:
    """T-3065: the installed policy's freeze-rate alert (False when the freeze is switched off)."""
    return POLICY.check_rate() if POLICY is not None else False


def snapshot() -> dict:
    return POLICY.snapshot() if POLICY is not None else {"on": False}
