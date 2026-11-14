"""T-2738 (live 2 Nov 21:33 IST: /session/today 684 ms against its 500 ms budget, recovered later): off-market the
Session checks' inputs are served whatever their age (T-2298), so the only read that still waited was the first one
after a start: nothing was held, and it measured the Kite profile check, the ideas health and the AIAD status while the
caller waited. Now the service start measures them once in the background (``warm_inputs`` in the app's lifespan),
and that first read is served from it. SIMULATED inputs, counted loads, no network, no wall clock.

Fails on the old code: SWRCache had no ``warm`` and session_controller no ``warm_inputs``; the first read loaded."""
from __future__ import annotations

from pathlib import Path

from src.controllers import session_controller as sc
from src.core.swr import SWRCache


def test_warm_loads_once_in_the_background_and_the_first_read_is_served_from_it():
    loads, started = [], []
    cache = SWRCache("t", lambda key: loads.append(key) or {"n": len(loads)}, fresh_seconds=15, stale_seconds=120)
    assert cache.warm(spawn=started.append) is True
    assert cache.warm(spawn=started.append) is False          # one warm-up, not one per call
    assert loads == []                                          # nothing measured on the caller's thread
    started[0]()
    assert loads == [None]
    assert cache.get().value == {"n": 1} and loads == [None]    # the first read waits for nothing
    assert cache.warm(spawn=started.append) is False            # held: nothing to warm


def test_a_failed_warm_up_leaves_the_first_read_to_load_as_before():
    started, loads = [], []

    def load(key):
        loads.append(key)
        if len(loads) == 1:
            raise RuntimeError("down")
        return {"ok": True}
    cache = SWRCache("t", load, fresh_seconds=15, stale_seconds=120)
    cache.warm(spawn=started.append)
    started[0]()
    assert cache.peek() is None
    assert cache.get().value == {"ok": True} and len(loads) == 2


def test_the_session_inputs_are_warmed_at_service_start(monkeypatch):
    calls = []
    monkeypatch.setattr(sc._inputs, "warm", lambda key=None, spawn=None: calls.append(key) or True)
    assert sc.warm_inputs() is True and calls == [None]
    lifespan = (Path(__file__).resolve().parents[1] / "src" / "app_factory.py").read_text(encoding="utf-8")
    # T-3510: still warmed at start, now off the event loop (warm_session_inputs runs it in a thread)
    assert "warm_session_inputs(session_controller.warm_inputs)" in lifespan.split("async def lifespan", 1)[1].split("yield", 1)[0]
