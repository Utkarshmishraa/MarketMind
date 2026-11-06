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
"""
from __future__ import annotations

import gc
import os
import threading
import time
from typing import Callable

SLOW_FULL_MS = 100    # the slow-collection bound loop_watchdog.GcPauses already counts (technical, no trading value)
# T-2930 / T-2760 (live 6 Nov, 3 h of session: 48 of the 49 loop stalls over 500 ms held a collection over 100 ms; 12 full
# collections a minute, 1,009 of 2,168 over 100 ms; 186 young collections a second at the default threshold of 700). Desk
# reads over budget showed every step slow at once, not one step. Most of what a read allocates dies by reference count
# within the read, so a larger young threshold stops most of it being walked and promoted, and full collections, which
# run after a fixed count of younger ones, drop with it. Cycles wait a little longer. Technical bound, no trading value.
GEN0_THRESHOLD = 10_000
MAX_FREEZES = 24      # freezes between two thaws (technical bound on what a frozen cycle can keep until reclaimed)


def enabled() -> bool:
    return os.getenv("IDEAS_GC_FREEZE", "true").strip().lower() not in {"0", "false", "no", "off"}


class FreezeAfterSlowFull:
    """A ``GcPauses`` listener: after a full collection of at least ``slow_ms``, ``freeze()`` the surviving heap; after
    ``max_freezes`` of them, ``unfreeze()`` instead, so the next full collection walks and reclaims everything once."""

    def __init__(self, slow_ms: int = SLOW_FULL_MS, max_freezes: int = MAX_FREEZES,
                 freeze: Callable[[], None] = gc.freeze, frozen: Callable[[], int] = gc.get_freeze_count,
                 unfreeze: Callable[[], None] = gc.unfreeze) -> None:
        self.slow_ms, self.max_freezes = slow_ms, max_freezes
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

    def snapshot(self) -> dict:
        with self._lock:
            return {"on": True, "freezes": self.freezes, "max_freezes": self.max_freezes, "thaws": self.thaws,
                    "last_thaw_at": self.last_thaw_at,
                    "frozen_objects": self._frozen(), "slow_full_ms": self.slow_ms,
                    "last_full_ms": self.last_full_ms, "last_freeze_at": self.last_freeze_at}


POLICY: FreezeAfterSlowFull | None = None


def install(pauses, policy: FreezeAfterSlowFull | None = None) -> FreezeAfterSlowFull | None:
    """Attach the policy to the process's collection timer once (service start); None when switched off."""
    global POLICY
    if not enabled():
        return None
    gc.set_threshold(GEN0_THRESHOLD, *gc.get_threshold()[1:])
    policy = policy or POLICY or FreezeAfterSlowFull()
    if policy not in pauses.listeners:
        pauses.listeners.append(policy)
    POLICY = policy
    return policy


def snapshot() -> dict:
    return POLICY.snapshot() if POLICY is not None else {"on": False}
