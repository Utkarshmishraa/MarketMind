"""T-2677: a slow full collection freezes the heap it just walked, so the next full collections skip it.

Replay of the 4 Nov after-close copy (the real app, the day's bar cache restored): 569k objects tracked, 431k of them
the bar cache's Bar rows, and every full collection walked them all again (max 155 ms idle; 346 / 605 ms inside live
stalls on 3 Nov). Old code: nothing acted on a slow full collection (no ideas.gc_policy, no freeze block in /status),
so the second test's later full collections walked every long-lived row again. Counting objects, not timing."""
import gc
import weakref
from dataclasses import dataclass
from datetime import datetime, timezone

from ideas import gc_policy, loop_watchdog


class _Clock:
    def __init__(self, values):
        self.values = list(values)

    def __call__(self):
        return self.values.pop(0)


def test_only_a_slow_full_collection_freezes_and_at_the_bound_it_thaws():
    calls = []
    policy = gc_policy.FreezeAfterSlowFull(slow_ms=100, max_freezes=2, freeze=lambda: calls.append("freeze"),
                                           frozen=lambda: 7, unfreeze=lambda: calls.append("thaw"))
    pauses = loop_watchdog.GcPauses(clock=_Clock([0.0, 0.5, 1.0, 1.0625, 2.0, 2.25, 3.0, 3.375, 4.0, 4.5, 5.0, 5.5]))
    pauses.listeners.append(policy)
    for generation in (1, 2, 2, 2, 2, 2):   # 500 ms young (never), 62 ms full (fast), then four slow full ones
        pauses.callback("start", {"generation": generation})
        pauses.callback("stop", {"generation": generation})
    # T-3007 (live 6 Nov): old code stopped at the bound for the rest of the process: 'freeze', 'freeze' and nothing more,
    # and every later full collection walked the growing heap (fast pass 3.5 s -> 87-98 s)
    assert calls == ["freeze", "freeze", "thaw", "freeze"]
    snap = policy.snapshot()
    assert snap["freezes"] == 1 and snap["thaws"] == 1 and snap["frozen_objects"] == 7 and snap["last_full_ms"] == 500


class _Node:
    pass


def test_a_thaw_reclaims_a_cycle_that_died_while_frozen_and_freezing_resumes():
    pauses = loop_watchdog.GcPauses(slow_ms=0)              # every full collection counts as slow here
    policy = gc_policy.FreezeAfterSlowFull(slow_ms=0, max_freezes=1)
    pauses.listeners.append(policy)
    node = _Node()
    node.me = node                                          # a reference cycle: only a collection can free it
    alive = weakref.ref(node)
    gc.callbacks.append(pauses.callback)
    try:
        gc.collect()                                        # freezes the cycle
        assert policy.freezes == 1 and gc.get_freeze_count() > 0
        del node
        gc.collect()                                        # did not walk it (frozen); at the bound: thaws
        assert alive() is not None and policy.thaws == 1 and policy.freezes == 0 and gc.get_freeze_count() == 0
        gc.collect()                                        # walks everything once, and freezes again
        assert alive() is None and policy.freezes == 1 and gc.get_freeze_count() > 0
    finally:
        gc.callbacks.remove(pauses.callback)
        gc.unfreeze()


@dataclass(frozen=True, slots=True)
class _Row:   # the shape of ideas.ideas.series.Bar: a tracked object holding plain values
    ts: datetime
    close: float


def test_after_the_freeze_a_full_collection_no_longer_walks_the_long_lived_rows():
    now = datetime(2026, 11, 4, 5, 30, tzinfo=timezone.utc)
    pauses = loop_watchdog.GcPauses(slow_ms=0)              # every full collection counts as slow here
    policy = gc_policy.FreezeAfterSlowFull(slow_ms=0, max_freezes=1)
    pauses.listeners.append(policy)
    gc.callbacks.append(pauses.callback)
    rows = {i: _Row(now, float(i)) for i in range(50_000)}  # long-lived, like the day's bar cache
    try:
        gc.collect()                                        # the slow full collection: the policy freezes
        assert policy.freezes == 1 and gc.get_freeze_count() >= len(rows)
        assert len(gc.get_objects(2)) < len(rows)           # a full collection now walks less than the rows alone
        gc.collect()
        assert rows[49_999].close == 49_999.0               # frozen objects stay intact and reachable
    finally:
        gc.callbacks.remove(pauses.callback)
        gc.unfreeze()
        del rows


def test_install_raises_the_young_threshold_and_keeps_the_older_ones(monkeypatch):
    """T-2930: old code left the default 700, 186 young collections a second live."""
    monkeypatch.setattr(gc_policy, "POLICY", None)
    before = gc.get_threshold()
    try:
        gc.set_threshold(700, 10, 10)
        gc_policy.install(loop_watchdog.GcPauses())
        assert gc.get_threshold() == (gc_policy.GEN0_THRESHOLD, 10, 10)
    finally:
        gc.set_threshold(*before)


def test_the_switch_turns_the_policy_off_and_status_says_so(monkeypatch):
    monkeypatch.setenv("IDEAS_GC_FREEZE", "false")
    monkeypatch.setattr(gc_policy, "POLICY", None)
    before = gc.get_threshold()
    monkeypatch.setattr(gc, "set_threshold", lambda *a: None)   # the threshold has its own test
    pauses = loop_watchdog.GcPauses()
    assert gc_policy.install(pauses) is None and pauses.listeners == [] and gc.get_threshold() == before
    assert loop_watchdog.stats()["gc"]["freeze"] == {"on": False}
    monkeypatch.delenv("IDEAS_GC_FREEZE")
    policy = gc_policy.install(pauses)
    gc_policy.install(pauses)                               # once per process
    assert pauses.listeners == [policy] and loop_watchdog.stats()["gc"]["freeze"]["on"] is True
