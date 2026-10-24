"""T-1812: the decisions service's event loop is bound to the Desk Explain worker at startup (api.py lifespan).

Root cause: desk_ai_router captured the loop only inside the first GET /desk/ai/explain, and pre-generation also
needed an earlier successful answer, so every new-idea hint before someone opened Explain was dropped (T-1790 (b) did
nothing after a restart). Now the loop is bound at startup and, while the AI's state is still unknown, ONE job probes
it: an AI that is off fails that single call and is not asked again. SIMULATED ideas, a fake AIAD; no model, no Kite."""
from __future__ import annotations

import asyncio
from pathlib import Path

from orchestrator import desk_ai_router
from orchestrator.aiad_text import AiadUnavailable
from orchestrator.tests.test_desk_ai_router import BusStore, Repo, _endpoint


def _startup_case(monkeypatch, *, ai_fails=False, ids=("i-2",)):
    from orchestrator import market_context
    monkeypatch.setattr(market_context, "in_session", lambda *a, **k: True)
    store, calls = BusStore(), []

    async def answer_fn(question, evidence, purpose):
        calls.append(evidence["idea"]["idea_id"])
        if ai_fails:
            raise AiadUnavailable("AI is off: start it on System")
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "x"}}

    async def until(done):   # yields to the worker (and its to_thread reads) until ``done()``; bounded by wait_for
        async def poll():
            while not await done():
                await asyncio.sleep(0.01)
        await asyncio.wait_for(poll(), 3)

    async def run():
        router = desk_ai_router.build_router(Repo(), store, answer_fn=answer_fn)
        explain = _endpoint(router, "/explain")
        router.bind_loop(asyncio.get_running_loop())                   # what the lifespan does at startup
        store.listeners[0]({"type": "new_idea", "ids": list(ids)})     # no Explain read has happened yet
        await until(lambda: asyncio.sleep(0, result=bool(calls)))     # the probe job is running (never re-queued)
        if ai_fails:
            await until(lambda: asyncio.sleep(0, result=bool(calls)))
            store.listeners[0]({"type": "new_idea", "ids": ["i-1"]})   # a later hint
            for _ in range(30):   # an absence check needs a window: the worker would have asked within it
                await asyncio.sleep(0.01)
            return None

        async def cached_i2():
            return (await explain(idea_id="i-2", decision_id=None, mode="live")).get("cached") is True
        await until(cached_i2)
        store.listeners[0]({"type": "new_idea", "ids": ["i-1"]})       # a later hint
        await until(lambda: asyncio.sleep(0, result="i-1" in calls))
        return await explain(idea_id="i-2", decision_id=None, mode="live")

    return asyncio.run(run()), calls


def test_a_new_idea_is_pre_generated_before_the_first_explain_read(monkeypatch):
    body, calls = _startup_case(monkeypatch)
    assert body["available"] is True and body["cached"] is True     # opened later: answered from the cache at once
    assert calls == ["i-2", "i-1"]          # the probe found the AI up, so the next hint is pre-generated too


def test_an_ai_that_is_off_at_startup_is_probed_by_one_call_only(monkeypatch):
    _, calls = _startup_case(monkeypatch, ai_fails=True, ids=("i-2", "i-1"))
    assert calls[0] == "i-2" and "i-1" not in calls   # one call for the burst, none for the later hint


def test_the_lifespan_binds_the_desk_ai_loop():
    src = Path(desk_ai_router.__file__).with_name("api.py").read_text(encoding="utf-8")
    assert "app.state.desk_ai_bind_loop = desk_ai.bind_loop" in src
    assert "bind(asyncio.get_running_loop())" in src
