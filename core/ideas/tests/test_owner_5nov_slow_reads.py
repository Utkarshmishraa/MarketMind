"""Owner 5 Nov 2026 12:30 (System page "Slow pages and APIs", Overall: Slow): ideas reads over budget in session.
SIMULATED fixtures, fixed inputs; no Kite, no orders. Each test fails on the old code:

* Day review (Paper page 9.1 s; live probe 8.7 s cold, 27 ms kept): the bar sources of the session's underlyings were
  rebuilt (every series tail, gzip partitions read whole) each time the body's 60 s window ran out, and every read,
  a kept one too, read the session's whole LIVE ledger body only to take its built_at stamp.
"""
from __future__ import annotations

import os

from backtest.core import recorded
from ideas import day_review as dr
from ideas import paper_ledger as pl
from ideas.tests.test_t1594_day_review import AFTER_CLOSE, DAY, by_id, session, stores
from option_charges import load_costs


def _recording(tmp_path, monkeypatch):
    root = tmp_path / "data"
    part = root / "market_minds/bars_1m/symbol=X/date=2026-10-06/part.parquet"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))
    return root


def test_day_review_bar_sources_are_built_once_per_state_of_their_files(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    root = _recording(tmp_path, monkeypatch)
    calls = []
    real = recorded.session_sources
    monkeypatch.setattr(recorded, "session_sources", lambda *a, **k: calls.append(a) or real(*a, **k))
    dr.invalidate()
    first = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    dr.invalidate()   # the body's 60 s window ran out: the cards are rebuilt, the bar sources' files did not change
    again = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert len(calls) == 1
    assert again["bar_sources"] == first["bar_sources"] and by_id(again)["WIN"]["bar_source"] == "RECORDED_LIVE"
    # a new recording file lands in that session's folder (an input): the answer is rebuilt
    other = root / "market_minds/bars_1m/symbol=X/date=2026-10-06/part-2.parquet"
    other.write_bytes(b"")
    stamp = os.stat(other.parent).st_mtime_ns + 1_000_000
    os.utime(other.parent, ns=(stamp, stamp))
    dr.invalidate()
    dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert len(calls) == 2
    dr.invalidate()


def test_day_review_kept_read_never_reads_the_ledger_body(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    dr.invalidate()
    reads = []
    real = dr._ledger_rows
    monkeypatch.setattr(dr, "_ledger_rows", lambda *a: reads.append(a) or real(*a))
    first = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    kept = dr.view(s, ledger, marks, DAY, costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert len(reads) == 1                                     # the build; the kept read takes the stamp only
    assert kept["cards"] == first["cards"] and kept["ledger_built_at"] == first["ledger_built_at"] is not None
    assert dr.ledger_version(ledger, DAY.isoformat()) == first["ledger_built_at"]
    assert dr.ledger_version(ledger, "2026-10-05") is None
    dr.invalidate()


def test_day_review_keeps_a_bounded_number_of_session_bodies(tmp_path):
    """Old code kept one body per session ever read (no bound): each review of an older session added one for good."""
    from datetime import timedelta
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    dr.invalidate()
    for back in range(dr.CACHE_MAX_SESSIONS + 3):
        dr.view(s, ledger, marks, DAY - timedelta(days=back), costs_cfg=load_costs(), now=AFTER_CLOSE)
    assert len(dr._cache) == dr.CACHE_MAX_SESSIONS and DAY.isoformat() not in dr._cache   # the oldest read went first
    dr.invalidate()


def test_stages_read_after_a_store_write_is_answered_from_the_one_kept_backtest_answer(tmp_path, monkeypatch):
    """Stages (slow list 1.6 s, p50 40 ms): old code read page_summary directly, so the read after a gate-store write
    waited for the rebuild (builds 2 at its answer); the Backtest page's own read already served its kept answer."""
    import asyncio

    import httpx
    from fastapi import FastAPI

    from ideas import backtest_summary as bs
    from ideas import paper_ledger_router
    from ideas.tests.test_t2362_backtest_families_kept import _bump, _run, _setup
    from ideas.ideas import type_lifecycle
    store, state, days, _trades = _setup(tmp_path, monkeypatch)
    seen = []
    real_view = type_lifecycle.view
    monkeypatch.setattr(type_lifecycle, "view", lambda db, source: seen.append(source()) or real_view(db, source))
    app = FastAPI()
    app.include_router(bs.build_router())
    app.include_router(paper_ledger_router.build_router(tmp_path / "decisions.sqlite3"))

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            first = await client.get("/api/ideas/idea-types/stages")
            assert first.status_code == 200 and state["builds"] == 1
            backtest = (await client.get("/api/ideas/backtest/families")).json()
            assert state["builds"] == 1 and backtest["families"][0]["expectancy_rs"] == -1.0   # one kept answer
            _run(store, "v1", days[-1], 5.0)                                # a backtest run writes the store
            _bump(store.path)
            during = await client.get("/api/ideas/idea-types/stages")
            assert during.status_code == 200 and during.json() == first.json()
            # answered from the kept answer (the figures before the write), not from a rebuild it waited for
            assert seen[-1].get("rebuilding") is True and seen[-1]["families"][0]["expectancy_rs"] == -1.0, \
                "the stages read waited for the backtest rebuild"
            await asyncio.gather(*list(bs.FAMILIES_KEPT.rebuilding.values()))
            assert state["builds"] == 2                                     # ONE background build
            await client.get("/api/ideas/idea-types/stages")
            assert "rebuilding" not in seen[-1] and seen[-1]["families"][0]["expectancy_rs"] == 5.0
    asyncio.run(scenario())


def test_the_type_proof_is_judged_once_per_type_per_pass_with_the_same_verdict(monkeypatch):
    """901d5d6a7 (T-2878, the one proof verdict): old code judged it again for every entry card of a pass (each a scan
    of the backtest family rows); now once per idea type per pass, the same verdict on every card."""
    from ideas.ideas import card_readiness
    from ideas.ideas.params import load_params
    from ideas.tests.test_t2111_desk_action import take_card
    from ideas.tests.test_t2688_idea_type_proof import NOW, STAGED, SUPPORTED, rec
    cfg = card_readiness.settings(load_params())
    records = {STAGED: rec(412, -210.0)}
    idea = {"family": "STAGED_BREAKOUT", "side": "BUY", "kind": "OPTION", "events": []}
    alone = card_readiness.annotate(take_card(), idea, NOW, cfg, None, records, SUPPORTED)
    calls = []
    real = card_readiness.type_proof
    monkeypatch.setattr(card_readiness, "type_proof", lambda *a: calls.append(a) or real(*a))
    proofs: dict = {}
    facts = [card_readiness.annotate(take_card(), idea, NOW, cfg, None, records, SUPPORTED, proofs) for _ in range(3)]
    assert len(calls) == 1 and all(f == alone for f in facts), alone


def test_desk_watch_names_its_steps_so_a_slow_read_says_which_one_waited():
    """Watch (slow list 3.5 s, p50 187 ms; live probe 2.6-3.1 s on a read after > 60 s with no Desk read, 40-300 ms
    otherwise): old code sent no Server-Timing, so the operations log could not say which step waited."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ideas.desk_watch_router import build_router
    from shared.observability.step_timing import parse_server_timing

    class Repo:
        def nifty_contexts_for_date(self, day):
            return []

        def recent_nifty_contexts(self, limit):
            return []

    class Insight:
        async def get(self, symbol):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    class Settings:
        freshness_seconds = 60

    app = FastAPI()
    app.include_router(build_router(Repo(), None, Settings(), None, Insight()))
    response = TestClient(app).get("/api/ideas/desk/watch")
    assert response.status_code == 200 and response.json()["rule_contract"]["available"] is False
    assert list(parse_server_timing(response.headers.get("server-timing"))) == [
        "bias", "insight", "contract", "why_none", "scanner"]
