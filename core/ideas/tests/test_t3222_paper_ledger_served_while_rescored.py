"""T-3222 (in-app timing 7 Nov 15:52: GET /api/ideas/paper-ledger 2.5 s; 11 Nov browser p95 2.9 s, p50 5 ms): the scored
body was dropped as soon as the ledger file or its write-ahead log moved (the ledger database is written all day), so
the next read waited for a full scoring. Counting test: scorings on the reader's path after a ledger write. SIMULATED
ledger, no network."""
from __future__ import annotations

import asyncio
import threading

from option_charges import load_costs

from ideas import paper_ledger as pl
from ideas import paper_scores as ps
from ideas.paper_ledger_router import build_router
from ideas.tests.test_paper_ledger import session
from ideas.tests.test_t236_session_outcomes import DAY


def test_a_ledger_write_is_rescored_behind_the_read_not_on_it(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    on_path, gate = [], threading.Event()
    real = ps.scores_view

    def scoring(store):
        on_path.append(1)
        if len(on_path) > 1:
            gate.wait(10)                              # a slow scoring (the grown ledger): held until released
        return real(store)
    monkeypatch.setattr(ps, "scores_view", scoring)
    router = build_router("unused.sqlite3", ledger)

    async def run():
        first = await router.read_scores("LIVE")
        pl.run(s, ledger, DAY, load_costs(), tape_roots=[])   # a write moves the ledger file / its WAL
        try:   # old code: the first read after the write waited for the held scoring (timed out here)
            served = await asyncio.wait_for(asyncio.gather(*[router.read_scores("LIVE") for _ in range(4)]), 2)
        finally:
            gate.set()
        await asyncio.gather(*router.kept_scores.rebuilding.values())   # the ONE background scoring
        return first, served
    first, served = asyncio.run(run())
    assert all(body == first for body in served)       # the kept body, at once, while the scoring was held
    assert len(on_path) == 2                           # one scoring at start, ONE behind the reads


def test_a_new_ist_day_still_waits_for_its_scoring(tmp_path, monkeypatch):
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(session(tmp_path), ledger, DAY, load_costs(), tape_roots=[])
    calls = []
    real = ps.scores_view
    monkeypatch.setattr(ps, "scores_view", lambda store: calls.append(1) or real(store))
    from datetime import date

    from ideas import clock as clk
    today = [date(2026, 11, 11)]
    monkeypatch.setattr(clk, "today", lambda: today[0])
    router = build_router("unused.sqlite3", ledger)

    async def run():
        await router.read_scores("LIVE")
        today[0] = date(2026, 11, 12)                  # the `recent` window counts back from today
        await router.read_scores("LIVE")
    asyncio.run(run())
    assert len(calls) == 2
