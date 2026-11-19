"""Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): the selected Desk idea's case cards are served
again, as one prepared read GET /api/ideas/desk/idea/{event_id} (ideas/idea_detail.py), plus the AI note's explain read.

Old behaviour (the 8 Nov rebuild): no such read; the Desk case showed the row's numbers and its why only, so the
Decision, Trade levels, Exit liquidity, Against the plan, Past results and This idea's alerts cards were gone, and
GET /api/ideas/desk/idea/... and /desk/ai/explain answered 404. Every row is SIMULATED; no Kite."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from ideas import desk_view_case, desk_view_router, idea_detail
from ideas.tests.test_t3266_desk_view import CODE, idea, monitor_result

LEVELS = {"NIFTY": (25100.0, 24900.0), "BANKNIFTY": (52000.0, 51500.0)}


def _strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            # T-3525: "strategy" is a machine subject like size / strike (the shared strategy contract's codes for the
            # page's later strategy workbench to word), never shown as it is
            if k not in ("chart", "size", "strike", "event_id", "idea_id", "lane", "at", "id", "key", "symbol",
                         "exchange", "tier", "tone", "state", "side", "chart_instrument", "provenance", "strategy"):
                yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, str):
        yield value


def _card(body, cid):
    return next((c for c in body["idea"]["cards"] if c["id"] == cid), None)


def test_a_ready_option_idea_has_its_case_cards_in_the_old_order():
    result = monitor_result()
    item, lane = idea_detail.find(result, "O1")
    item["payload"]["contract"].update(option_type="CE", strike=25300)
    body = idea_detail.build(item, lane, alerts=idea_detail.idea_alerts(result, "I-O1"), levels=LEVELS,
                             index_now={"NIFTY": 25150.0})
    assert [c["id"] for c in body["idea"]["cards"]] == ["decision", "levels", "plan", "past", "events"]
    dec = _card(body, "decision")
    assert dec["verdict"]["tone"] == "ok" and dec["verdict"]["text"].startswith("Ready - verified")
    rows = {r["key"]: r for r in _card(body, "levels")["rows"]}
    assert rows["entry"]["value"] == "120.50" and rows["stop"]["value"] == "101.25"
    assert rows["t1"]["value"] == "140.00" and rows["t2"]["value"] == "160.00"
    assert rows["t1"]["sub"] == "+₹1,462 per lot" and rows["stop"]["sub"] == "-₹1,444 per lot"   # lot 75
    plan = _card(body, "plan")
    assert plan["state"] == "agrees" and plan["text"] == "Plan: calls above 25,100.00 · now 25,150.00 · agrees"
    assert _card(body, "past")["text"]
    assert [e["tier"] for e in _card(body, "events")["items"]] == ["action"]   # A2, the idea's own alert
    # what the page reads itself for this idea: the option strike and the chart
    assert body["idea"]["strike"] == {"underlying": "NIFTY", "strike": 25300.0, "optionType": "CE", "stop": None}
    assert body["idea"]["idea_id"] == "I-O1" and body["idea"]["head"]["symbol"] == "NIFTY26N1025300CE"
    assert not [s for s in _strings(body) if CODE.search(s)]


def test_t3923_a_stock_ideas_levels_are_per_share_never_per_lot():
    """Fails on the old code: a cash stock's Trade levels read 'Stop 964.90 (-₹66 per lot)' (live 17 Nov 2026)."""
    stock = idea("S9", "AARTISIM", "10:00", kind="EQUITY")
    stock["payload"].update(price=1030.9)
    stock["payload"]["detail"].update(stop=964.9, targets=[1063.5])
    card = idea_detail.levels_card(stock)
    rows = {r["key"]: r for r in card["rows"]}
    assert rows["stop"]["sub"] == "-₹66.00 per share" and rows["t1"]["sub"] == "+₹32.60 per share"
    assert card["note"] == "price in ₹, per share"
    assert not [s for s in _strings(card) if "lot" in s.lower()]


def test_against_the_plan_follows_the_old_lean_rule():
    put = idea("P", "NIFTY", "10:00")
    put["payload"]["contract"]["option_type"] = "PE"
    assert idea_detail.plan_card(put, LEVELS, {"NIFTY": 24950.0})["state"] == "not-yet"
    assert idea_detail.plan_card(put, LEVELS, {"NIFTY": 24850.0})["text"].startswith("Plan: puts below 24,900.00")
    stock = idea("S", "RELIANCE", "10:00", kind="EQUITY")
    assert idea_detail.plan_card(stock, LEVELS, {})["state"] == "other"
    assert desk_view_case.lean_of("CE", "SELL") == "down" and desk_view_case.lean_of(None, None) is None


def test_a_thin_contract_gets_its_exit_liquidity_card_and_a_watch_idea_says_why():
    thin = idea("T1", "NIFTY", "10:00", action="WATCH")
    thin["liquidity"] = {"verdict": "THIN", "spread_pct": 4.0, "oi_lots": 10.0, "volume_lots": 2.0, "bid": 10.0, "ask": 10.4,
                         "limits": {"max_spread_pct": 2.0, "min_oi_lots": 100, "min_volume_lots": 50}}
    body = idea_detail.build(thin, "hard_to_exit", levels=LEVELS)
    card = _card(body, "exit-liquidity")
    assert card["tone"] == "act" and card["text"].startswith("Spread too wide")
    assert {r["key"]: r["sub"] for r in card["rows"]}["spread"] == "limit 2%"
    dec = _card(body, "decision")
    assert dec["verdict"]["tone"] == "act" and dec["verdict"]["text"].startswith("Watch: ")
    assert "T-1234" not in dec["verdict"]["text"]


def test_the_four_plain_answers_come_back_from_either_form():
    item = idea("Q", "NIFTY", "10:00", plain={"q": [["GREEN", "Yes"], ["RED", "No"]]})
    answers = idea_detail.plain_answers(item)
    assert [(a["id"], a["tone"], a["text"]) for a in answers] == [("made_money", "ok", "Yes"), ("gain_vs_loss", "crit", "No")]
    assert answers[0]["question"] == "Has this kind of setup made money before?"


def test_the_route_builds_on_demand_keeps_it_and_says_when_an_idea_left():
    calls = {"detail": 0}

    async def latest(_key, wait=True):
        return monitor_result(), {"version": "m1"}

    async def detail(event_id):
        calls["detail"] += 1
        full = dict(idea_detail.find(monitor_result(), event_id)[0])
        full["sizing"] = {"loss_per_lot_all_in": 1500.0}
        return full

    async def watch():
        return {"levels": LEVELS}

    async def run():
        view = desk_view_router.DeskView(latest, None, watch=watch, detail=detail)
        first = await view.idea("O1")
        again = await view.idea("O1")
        with pytest.raises(HTTPException) as gone:
            await view.idea("NOPE")
        return first, again, gone.value.status_code
    first, again, status = asyncio.run(run())
    assert again is first and status == 404 and calls["detail"] == 2
    body = json.loads(first)
    assert body["idea"]["size"]["sizing"] == {"loss_per_lot_all_in": 1500.0}
    assert any("Risk 1 lot" in n["text"] for n in _card(body, "decision")["notes"])


def test_t2938_the_case_read_names_its_steps():
    """T-2938 (case-file read p95 741-798 ms in browser reads, ~90 ms p50): the read names where it waited (monitor
    build, case-file record, watch inputs, cards or kept) so the next slow click names its step. Pinned step clock."""
    from shared.observability.step_timing import StepTimer

    async def latest(_key, wait=True):
        return monitor_result(), {"version": "m1"}

    async def detail(event_id):
        return dict(idea_detail.find(monitor_result(), event_id)[0])

    async def watch():
        return {"levels": LEVELS}
    tick = iter(range(100))

    async def run():
        view = desk_view_router.DeskView(latest, None, watch=watch, detail=detail)
        built, kept = StepTimer(clock=lambda: next(tick)), StepTimer(clock=lambda: next(tick))
        await view.idea("O1", built)
        await view.idea("O1", kept)
        return built.steps, kept.steps
    built, kept = asyncio.run(run())
    assert list(built) == ["monitor", "detail", "watch", "cards"]
    assert list(kept) == ["monitor", "detail", "watch", "kept"]


def test_the_app_serves_the_case_read_and_the_ai_note(tmp_path):
    from fastapi.routing import iter_route_contexts
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    app = create_app(make_settings(tmp_path / "o.sqlite3", insight=False))
    routes = {(m, r.path) for r in iter_route_contexts(app.routes) if r.path for m in (r.methods or ())}
    assert ("GET", "/api/ideas/desk/idea/{event_id}") in routes and ("GET", "/api/ideas/desk/ai/explain") in routes


def test_the_ai_note_is_labelled_ai_and_withholds_sizing_words():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import desk_ai_explain

    class Store:
        change_bus = None

        def idea(self, idea_id):
            return {"idea_id": idea_id, "status": "OPEN", "kind": "OPTION", "side": "BUY", "entry": 120.0, "stop": 100.0,
                    "targets": [140.0], "events": []} if idea_id == "I1" else None

    answers = iter(["Why it fired: a breakout. What to check: the stop. Data quality: no live quote.",
                    "Take 3 lots of it."])

    async def answer(question, evidence, purpose):
        return {"answer": next(answers), "provider": {"label": "local Qwen"}}

    app = FastAPI()
    app.include_router(desk_ai_explain.build_router(Store(), answer_fn=answer, inline_wait_s=2.0))
    c = TestClient(app)
    body = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "I1"}).json()
    assert body["available"] and body["ai"] is True and body["provider"] == "local Qwen" and "AI-written" in body["label"]
    assert c.get("/api/ideas/desk/ai/explain", params={"idea_id": "NOPE"}).status_code == 404
    assert desk_ai_explain.guard_hits("Take 3 lots of it.")
