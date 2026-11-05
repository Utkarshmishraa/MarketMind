"""T-2891 / T-2939: a settled session's Day review and session outcomes are kept on that session's own data stamp.

Root cause (live 5 Nov 09:59: GET /api/ideas/day-review?session=2026-11-04 took 4.92 s against 500 ms; the slow list's
session-outcomes p95 1.3 s): the Day review body was rebuilt whenever its 60 s window ran out, and the session-outcomes
report was keyed on the decisions database's version, which every write of TODAY's session moves, so an earlier session
(which cannot gain ideas any more) was rebuilt in full again and again. Now a HISTORY session (day_review.settled: the
next session's pre-open has started, shared.session calendar) is kept until store.session_version (its ideas, events,
outcomes, links, inbox cards, marks and notes) changes. Fails on the old code: the build counts below grow on every read
past the window. SIMULATED fixtures, a ManualClock, no network, no wall clock."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import FastAPI

from ideas import clock as clk
from ideas import day_review as dr
from ideas import session_outcomes as so
from ideas import session_outcomes_router as sor
from ideas.tests.test_t1594_day_review import NEXT, NEXT_0915, AFTER_CLOSE, _gate_advisory, session, stores  # noqa: F401
from ideas.tests.test_t236_session_outcomes import ACT, DAY, T1, make


def counting_build(monkeypatch) -> list:
    calls: list = []
    real = so.build

    def build(*args, **kwargs):
        calls.append(args[1] if len(args) > 1 else kwargs.get("session"))
        return real(*args, **kwargs)
    monkeypatch.setattr(so, "build", build)
    return calls


def test_a_settled_day_review_is_built_once_and_rebuilt_only_when_its_session_data_changes(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)) as mc:
        first = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert first["period_state"] == "HISTORY" and first["kept"]["kept"] is False and len(calls) == 1
        mc.advance(dr.CACHE_TTL_S * 30)               # far past the 60 s window: old code rebuilt here
        again = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert len(calls) == 1 and again["kept"] == {"kept": True, "basis": dr.SETTLED_BASIS}
        assert again["cards"] == first["cards"]
        # an owner mark is read fresh on every read (never part of the kept body)
        dr.save_feedback(s, marks, {"session": DAY.isoformat(), "idea_id": "WIN", "verdict": "worked", "tags": [],
                                    "by": "owner"})
        marked = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert {c["idea_id"]: c["feedback"] for c in marked["cards"]}["WIN"]["verdict"] == "worked"
        builds = len(calls)
        s.save_ideas([make("LATE", [ACT, T1], "ACTIVE")])   # something stored about that session changes
        changed = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert len(calls) == builds + 1 and "LATE" in {c["idea_id"] for c in changed["cards"]}
    dr.invalidate()


def test_the_evening_review_still_ages_out_and_is_not_treated_as_settled(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    dr.invalidate()
    assert not dr.settled(DAY, AFTER_CLOSE) and dr.settled(DAY, NEXT_0915)
    with clk.use(clk.ManualClock(AFTER_CLOSE)) as mc:
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None)["period_state"] == "OPEN"
        mc.advance(dr.CACHE_TTL_S + 1)
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None)["kept"]["kept"] is False and len(calls) == 2
    dr.invalidate()


def test_session_version_moves_on_a_change_of_that_session_only(tmp_path):
    s = session(tmp_path)
    before = s.session_version(DAY.isoformat())
    assert before == s.session_version(DAY.isoformat()) and before[1][0] == 5
    s.save_ideas([make("OTHERDAY", [ACT, T1], "ACTIVE", opened_session=NEXT)])
    assert s.session_version(DAY.isoformat()) == before          # a write of another session: same stamp
    s.save_ideas([make("LATE", [ACT, T1], "ACTIVE")])
    assert s.session_version(DAY.isoformat()) != before


def test_settled_session_outcomes_are_kept_across_unrelated_writes(tmp_path, monkeypatch):
    s = session(tmp_path)
    calls = counting_build(monkeypatch)

    async def positions(url):
        return [], None
    monkeypatch.setattr(sor, "_positions", positions)
    monkeypatch.setattr(sor, "_costs", lambda: None)
    version = {"v": 1}
    app = FastAPI()
    app.include_router(sor.build_router(store=s))
    app.state.read_version = lambda: version["v"]
    url = f"/api/ideas/session-outcomes?date={DAY.isoformat()}"

    async def reads(mc):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            first = await c.get(url)
            assert first.status_code == 200 and len(first.json()["items"]) == 5 and len(calls) == 1
            for n in range(5):   # writes of today move the database version; far past the 120 s stale window
                version["v"] += 1
                mc.advance(sor.SERVE_STALE_SECONDS + 60)
                kept = await c.get(url)
                assert "kept;dur=" in kept.headers["Server-Timing"] and kept.json() == first.json()
            assert len(calls) == 1                              # old code: 6 builds
            s.save_ideas([make("LATE", [ACT, T1], "ACTIVE")])   # that session changes: built while the read waits
            rebuilt = await c.get(url)
            assert len(rebuilt.json()["items"]) == 6 and len(calls) == 2

    with clk.use(clk.ManualClock(NEXT_0915)) as mc:
        asyncio.run(reads(mc))


def test_today_still_uses_the_database_version(tmp_path, monkeypatch):
    s = session(tmp_path)
    with clk.use(clk.ManualClock(AFTER_CLOSE)):
        assert sor._settled_stamp(s, DAY) is None and sor._settled_stamp(s, None) is None
    with clk.use(clk.ManualClock(NEXT_0915)):
        assert sor._settled_stamp(s, DAY)[0] == DAY.isoformat()
        assert sor._settled_stamp(object(), DAY) is None
