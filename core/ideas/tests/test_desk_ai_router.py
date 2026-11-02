"""9 Oct 2026 demo: the desk AI assistant routes (ideas/desk_ai_router.py).

SIMULATED ideas / decisions and a fake AIAD (answer_fn / explain_fn). No model, no Kite, no orders, nothing written.
"""
from __future__ import annotations

import asyncio
import json
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import desk_ai_router
from ideas.aiad_text import AiadUnavailable

IDEA = {"idea_id": "i-1", "symbol": "SIMNIFTY", "kind": "OPTION", "side": "BUY", "status": "ACTIVE", "entry": 100,
        "stop": 80, "targets": [130], "reasons": ["SIMULATED breakout"], "events": [{"type": "NEW_IDEA", "at": "2026-10-09T04:00:00+00:00", "price": 100}]}
OWNER = {"X-MarketMind-Loopback-Write": "1"}   # set by the web write proxy for the owner only (T-1768)
DECISION = {"decision_id": "d-1", "decision": "ALERT_CE", "instrument": "NIFTY", "created_at": "2026-10-09T04:00:00+00:00", "reasons": ["SIMULATED"]}


class Store:
    def __init__(self):
        self.ideas_list = [IDEA]

    def idea(self, idea_id, events="full"):
        return dict(IDEA) if idea_id == "i-1" else None

    def ideas(self, status=None, limit=200, session=None, events="full"):
        self.last_call = {"limit": limit, "session": session, "events": events}
        return self.ideas_list


class Repo:
    def decision(self, decision_id):
        return dict(DECISION) if decision_id == "d-1" else None


def client(answer_text="Why it fired: SIMULATED breakout at 100.", fail=None, calls=None, personal=None):
    calls = calls if calls is not None else []

    async def answer_fn(question, evidence, purpose):
        calls.append((purpose, question, evidence))
        if fail:
            raise AiadUnavailable(fail)
        return {"answer": answer_text, "provider": {"label": "qwen (local model)"}, "checks": [{"name": "grounded", "ok": True}]}

    async def explain_fn(decision):
        calls.append(("explain_decision", decision["decision_id"], None))
        if fail:
            raise AiadUnavailable(fail)
        return {"analysis": {"summary": "SIMULATED: CE setup armed.", "risk_flags": ["spread wide"], "missing_information": []},
                "provider": {"label": "qwen (local model)"}, "data_quality": {"label": "LIVE_FRESH"}}

    async def personal_fn(day=None):
        return personal or {"available": True, "closed_count": 2}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=answer_fn, explain_fn=explain_fn,
                                                   personal_fn=personal_fn, inline_wait_s=2.0))
    return TestClient(app), calls


def test_idea_explain_is_labelled_ai_and_cached():
    c, calls = client()
    r = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert r["available"] and r["ai"] and r["text"].startswith("Why it fired")
    assert "please verify" in r["label"] and "never approves, sizes or executes" in r["label"]
    assert r["provider"] == "qwen (local model)"
    assert calls[0][0] == "desk_explain" and "Data quality" in calls[0][1]
    assert calls[0][2]["idea"]["idea_id"] == "i-1"
    again = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert again["cached"] is True and len(calls) == 1


def test_decision_explain_uses_explain_decision_and_computed_data_quality():
    c, calls = client()
    r = c.get("/api/ideas/desk/ai/explain", params={"decision_id": "d-1"}).json()
    assert r["available"] and "Why it fired: SIMULATED: CE setup armed." in r["text"] and "What to check: spread wide" in r["text"]
    assert r["data_quality"] == "LIVE_FRESH" and calls[0][0] == "explain_decision"


def test_unavailable_returns_the_reason_and_is_not_cached():
    calls = []
    c, _ = client(fail="AI service HTTP 401", calls=calls)
    r = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert r == {"available": False, "reason": "AI service HTTP 401", "label": desk_ai_router.LABEL}
    c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"})
    assert len(calls) == 2


def test_missing_subject_and_unknown_ids():
    c, _ = client()
    assert c.get("/api/ideas/desk/ai/explain").status_code == 422
    assert c.get("/api/ideas/desk/ai/explain", params={"idea_id": "nope"}).status_code == 404
    assert c.get("/api/ideas/desk/ai/explain", params={"decision_id": "nope"}).status_code == 404


def test_approve_and_sizing_wording_is_withheld():
    for text in ("You could approve this idea.", "Position sizing: 3 lots.", "Take 2 lots here.", "Place an order now."):
        c, _ = client(answer_text=text)
        r = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
        assert r["available"] is False and r["withheld"] is True and "text" not in r, text


def test_ask_sends_focus_and_session_evidence():
    c, calls = client(answer_text="The evidence shows the stop at 80.")
    r = c.post("/api/ideas/desk/ai/ask", json={"question": "Which risk checks applied?", "idea_id": "i-1"}).json()
    assert r["available"] and r["focus"] is True and r["question"] == "Which risk checks applied?"
    purpose, question, evidence = calls[0]
    assert purpose == "desk_ask" and evidence["focus"]["idea"]["idea_id"] == "i-1"
    assert "decisions_today" not in evidence and "no_trade_cycles_today" not in evidence   # T-2437: retired engine
    assert c.post("/api/ideas/desk/ai/ask", json={"question": "x"}).status_code == 422


def test_debrief_includes_personal_trades_and_safe_side_words():
    c, calls = client(answer_text="Session: 1 idea, 1 alert. Your trades: 2 closed.")
    r = c.get("/api/ideas/desk/ai/debrief").json()
    assert r["available"] and r["session"]
    evidence = calls[0][2]
    assert evidence["your_trades"] == {"available": True, "closed_count": 2}
    assert evidence["day_ideas"]["ideas_by_status"] == {"ACTIVE": 1}
    assert "BUY" not in json.dumps(evidence["day_ideas"])   # never the bare word the AIAD guard rejects


def test_past_date_debrief_reads_the_trackers_matching_date():
    dates = []

    async def historical_personal(day=None):
        dates.append(day)
        return {"available": True, "date": day, "day_totals": {"completed_trades": 1}}

    calls = []

    async def answer_fn(question, evidence, purpose):
        calls.append(evidence)
        return {"answer": "Session: one idea. Your trades: one closed trade.", "provider": {"label": "x"}}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), answer_fn=answer_fn, personal_fn=historical_personal))
    response = TestClient(app).get("/api/ideas/desk/ai/debrief?date=2026-10-08").json()

    assert response["available"] and dates == ["2026-10-08"]
    assert calls[0]["your_trades"]["date"] == "2026-10-08"


def test_no_order_or_decision_write_paths():
    src = desk_ai_router.__file__
    text = open(src, encoding="utf-8").read()
    for bad in ("place_order", "modify_order", "cancel_order", "/approve", "record_decision"):
        assert bad not in text
    routes = {(m, r.path) for r in desk_ai_router.build_router(Repo(), Store()).routes for m in r.methods}
    assert routes == {("GET", "/api/ideas/desk/ai/explain"), ("POST", "/api/ideas/desk/ai/ask"),
                      ("GET", "/api/ideas/desk/ai/debrief")}


# --- T-1790: Explain answers at once (cached or pending); the model runs in the background; new ideas pre-generated
def _endpoint(router, suffix):
    return next(r.endpoint for r in router.routes if r.path.endswith(suffix))


async def _until_answered(explain, **subject):
    """Polls the route the way the desk does, yielding the loop between polls (no wall-clock sleep), bounded."""
    for _ in range(200):
        body = await explain(decision_id=None, mode="live", **subject)
        if not body.get("pending"):
            return body
        await asyncio.sleep(0)
    raise AssertionError("still pending")


def test_an_explain_not_cached_answers_pending_at_once_and_the_answer_follows():
    """Old code: the request waited for the model (live p95 17 s) or said 'busy' to a second subject."""
    gate, calls = asyncio.Event(), []

    async def slow(question, evidence, purpose):
        calls.append(evidence["idea"]["idea_id"])
        await gate.wait()
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "x"}}

    async def run():
        explain = _endpoint(desk_ai_router.build_router(Repo(), Store(), answer_fn=slow), "/explain")
        first = await explain(idea_id="i-1", decision_id=None, mode="live")   # the model is still blocked
        again = await explain(idea_id="i-1", decision_id=None, mode="live")
        gate.set()
        done = await _until_answered(explain, idea_id="i-1")
        cached = await explain(idea_id="i-1", decision_id=None, mode="live")
        return first, again, done, cached

    first, again, done, cached = asyncio.run(run())
    assert first["pending"] is True and first["available"] is False and first["retry_after_s"] > 0
    assert again["pending"] is True and calls == ["i-1"]    # one generation per subject, never a duplicate
    assert done["available"] is True and done["provider"] == "x" and cached["cached"] is True and calls == ["i-1"]


def test_a_miss_answers_pending_without_waiting_even_for_a_fast_model():
    """Live 26 Oct: 460-696 ms in session: a miss waited up to 300 ms inline for the model. Now the first read of an
    uncached card is 'pending' in the same loop turn, and exactly one model call follows in the background."""
    calls = []

    async def instant(question, evidence, purpose):
        calls.append(purpose)
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "qwen (local model)"}}

    async def run():
        explain = _endpoint(desk_ai_router.build_router(Repo(), Store(), answer_fn=instant, clock=lambda: 1000.0), "/explain")
        first = await explain(idea_id="i-1", decision_id=None, mode="live")
        model_calls_at_answer = len(calls)
        done = await _until_answered(explain, idea_id="i-1")
        return first, model_calls_at_answer, done

    first, at_answer, done = asyncio.run(run())
    assert first["pending"] is True and at_answer == 0       # answered before the model was even asked
    assert done["available"] is True and done["provider"] == "qwen (local model)" and calls == ["desk_explain"]


def test_a_changed_card_explains_again_but_a_quote_tick_or_plain_event_does_not():
    """The cache key is the idea's evidence fingerprint (what the card shows). Old key: the status only, so a trailed
    stop or an entry kept the old explanation (it described a stop / entry state the card no longer showed)."""
    current = {**IDEA, "events": [{"type": "WATCHLIST", "at": "2026-10-09T03:55:00+00:00"}]}
    calls = []

    class Live(Store):
        def idea(self, idea_id, events="full"):
            return {**current, "events": list(current["events"])} if idea_id == "i-1" else None

    async def answer_fn(question, evidence, purpose):
        calls.append(evidence["idea"]["current_stop"])
        return {"answer": f"Why it fired: SIMULATED. Stop {evidence['idea']['current_stop']}.", "provider": {"label": "x"}}

    async def run():
        explain = _endpoint(desk_ai_router.build_router(Repo(), Live(), answer_fn=answer_fn, clock=lambda: 50.0), "/explain")
        out = [await _until_answered(explain, idea_id="i-1")]
        current["events"] = current["events"] + [{"type": "NEAR_ENTRY", "at": "2026-10-09T04:01:00+00:00"}]
        out.append(await explain(idea_id="i-1", decision_id=None, mode="live"))    # nothing on the card changed
        current["stop"] = 90                                                        # the stop trailed
        out.append(await explain(idea_id="i-1", decision_id=None, mode="live"))
        out.append(await _until_answered(explain, idea_id="i-1"))
        current["events"] = current["events"] + [{"type": "ACTIVATED", "at": "2026-10-09T04:10:00+00:00"}]   # entered
        out.append(await _until_answered(explain, idea_id="i-1"))
        return out

    first, same, changed, regenerated, entered = asyncio.run(run())
    assert same["cached"] is True and calls[:1] == [80]
    assert changed["pending"] is True                       # a changed card never shows the old card's explanation
    assert regenerated["available"] and "Stop 90" in regenerated["text"]
    assert entered["available"] and calls == [80, 90, 90]   # one model call per card state, the entry a new one


def test_a_cached_answer_is_checked_by_the_wording_guard_on_every_read(monkeypatch):
    """T-2227 style: the one guard runs on every read, so a guard rule added after an answer was cached still
    withholds it (old code served the cached text unchecked)."""
    async def answer_fn(question, evidence, purpose):
        return {"answer": "Why it fired: SIMULATED breakout; traders might buy above 100.", "provider": {"label": "x"}}

    async def run():
        explain = _endpoint(desk_ai_router.build_router(Repo(), Store(), answer_fn=answer_fn), "/explain")
        before = await _until_answered(explain, idea_id="i-1")
        monkeypatch.setattr(desk_ai_router, "_GUARD", desk_ai_router._GUARD + [
            ("trade instruction", re.compile(r"\bmight buy\b", re.IGNORECASE))])
        return before, await explain(idea_id="i-1", decision_id=None, mode="live")

    before, after = asyncio.run(run())
    assert before["available"] is True
    assert after["available"] is False and after["withheld"] is True and "text" not in after and after["cached"] is True


class BusStore(Store):
    def __init__(self):
        super().__init__()
        self.listeners = []
        self.change_bus = self

    def add_listener(self, fn):
        self.listeners.append(fn)

    def idea(self, idea_id, events="full"):
        return {**IDEA, "idea_id": idea_id} if idea_id in ("i-1", "i-2") else None


def _pregen_case(monkeypatch, *, ai_fails=False, session=True):
    from ideas import market_context
    monkeypatch.setattr(market_context, "in_session", lambda *a, **k: session)
    store, calls, done = BusStore(), [], {}

    async def answer_fn(question, evidence, purpose):
        idea_id = evidence["idea"]["idea_id"]
        calls.append(idea_id)
        if ai_fails:
            raise AiadUnavailable("AI service unreachable: ConnectError")
        done.setdefault(idea_id, asyncio.Event()).set()
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "x"}}

    async def run():
        explain = _endpoint(desk_ai_router.build_router(Repo(), store, answer_fn=answer_fn, inline_wait_s=2.0), "/explain")
        await explain(idea_id="i-1", decision_id=None, mode="live")    # the desk's own ask: the AI is up (or not)
        store.listeners[0]({"type": "new_idea", "ids": ["i-2"]})       # the idea store's change hint
        if ai_fails or not session:
            for _ in range(5):
                await asyncio.sleep(0)
            return None
        await asyncio.wait_for(done.setdefault("i-2", asyncio.Event()).wait(), 2)
        return await explain(idea_id="i-2", decision_id=None, mode="live")

    return asyncio.run(run()), calls


def test_a_new_idea_is_explained_before_anyone_opens_it(monkeypatch):
    body, calls = _pregen_case(monkeypatch)
    assert body["available"] is True and body["cached"] is True     # opened later: answered from the cache at once
    assert calls == ["i-1", "i-2"]


def test_no_pre_generation_while_the_ai_is_down_or_out_of_session(monkeypatch):
    assert _pregen_case(monkeypatch, ai_fails=True)[1] == ["i-1"]   # a stopped AI is never asked by the hint
    assert _pregen_case(monkeypatch, session=False)[1] == ["i-1"]

def test_ask_carries_the_users_own_trades_from_the_tracker_summary():
    """Rehearsal 9 Oct: the ask answer said "no user trades" while one was open: the evidence had only MIA's
    decisions. The owner's question carries the Trade Tracker summary (personal_summary_router) as personal_trades."""
    summary = {"available": True, "day_totals": {"open_legs": 1}, "open_legs": [{"name": "NIFTY 22200 CE (SIMULATED)",
                                                                              "r_multiple_now": -0.15}]}
    c, calls = client(answer_text="One trade of yours is open.", personal=summary)
    assert c.post("/api/ideas/desk/ai/ask", json={"question": "What should I check?"}, headers=OWNER).json()["available"]
    assert calls[-1][2]["personal_trades"] == summary
    assert "not the user's trades" in calls[-1][2]["note"]


OWNER_TRADE_FIELDS = ("personal_trades", "your_trades", "open_legs", "day_totals", "closed_legs_latest")


def test_t2502_explain_evidence_has_no_owner_trades_and_one_cached_answer_serves_owner_and_viewer():
    """T-2502: an explanation is cached per idea and shown to every viewer, so its evidence is the idea alone: the
    Trade Tracker is never read for it and no owner-trade field reaches the AI. Owner and viewer get the same answer."""
    summary = {"available": True, "day_totals": {"open_legs": 1}, "open_legs": [{"name": "NIFTY 22200 CE", "pnl": 715}]}
    reads = []
    calls = []

    async def answer_fn(question, evidence, purpose):
        calls.append((purpose, evidence))
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "qwen (local model)"}}

    async def personal_fn(day=None):
        reads.append(day)
        return summary

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=answer_fn, personal_fn=personal_fn,
                                                   inline_wait_s=2.0))
    c = TestClient(app)
    owner = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}, headers=OWNER).json()
    viewer = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"},
                   headers={"X-MarketMind-Loopback-Write": ""}).json()
    assert owner["available"] and viewer.pop("cached") is True and owner.pop("cached", False) is False
    assert viewer == owner                                              # one answer, whoever asked first
    assert [p for p, _ in calls] == ["desk_explain"] and reads == []    # generated once; the Tracker never read
    text = json.dumps(calls[0][1])
    assert not [f for f in OWNER_TRADE_FIELDS if f in text] and "715" not in text and "NIFTY 22200 CE" not in text


def test_t2498_a_view_only_question_never_carries_the_owners_trades():
    """T-2498: a viewer may ask (T-1768) but the owner's trades are private (T-1981). Only the web write proxy sets the
    from-this-PC marker, and only for the owner; without it the evidence says the trades are private."""
    summary = {"available": True, "open_legs": [{"name": "NIFTY 22200 CE (SIMULATED)", "pnl": 715}]}
    c, calls = client(answer_text="One trade is open.", personal=summary)
    # (service_token_setup gives every TestClient the owner's marker by default; each case overrides it)
    for headers in ({"X-MarketMind-Loopback-Write": ""}, {"X-MarketMind-Loopback-Write": "0"},
                    {"X-MarketMind-Loopback-Write": "true"}):
        assert c.post("/api/ideas/desk/ai/ask", json={"question": "What are my trades?"}, headers=headers).json()["available"]
        asked = [ev for purpose, _, ev in calls if purpose == "desk_ask"][-1]
        assert asked["personal_trades"] == desk_ai_router.OWNER_ONLY_PERSONAL and "715" not in json.dumps(asked)
    c.post("/api/ideas/desk/ai/ask", json={"question": "What are my trades?"}, headers=OWNER)
    assert [ev for purpose, _, ev in calls if purpose == "desk_ask"][-1]["personal_trades"] == summary


def test_a_failed_tracker_read_is_stated_not_hidden():
    async def broken(day=None):
        raise RuntimeError("down")
    calls = []

    async def answer_fn(question, evidence, purpose):
        calls.append(evidence)
        return {"answer": "The Trade Tracker could not be read.", "provider": {"label": "x"}}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=answer_fn, personal_fn=broken, inline_wait_s=2.0))
    assert TestClient(app).post("/api/ideas/desk/ai/ask", json={"question": "Any trades?"}, headers=OWNER).json()["available"]
    assert calls[0]["personal_trades"] == {"available": False, "reason": "Trade Tracker read failed (RuntimeError)"}


def test_answer_text_never_shows_raw_field_names():
    c, _ = client(answer_text="There are no user trades in personal_trades. The `focus` row is i-1; "
                              "day_ideas is 1. Focus on the stop 80.")
    r = c.post("/api/ideas/desk/ai/ask", json={"question": "What should I check?"}).json()
    assert r["text"] == ("There are no user trades in your own trades. The row you have open is i-1; "
                         "today's ideas is 1. Focus on the stop 80.")


# T-613 (user 9 Oct ~19:30): "how was my trading day" -> "historical test data", "no MIA ideas" while 127 ideas fired.
def _ev(kind, at):
    return {"type": kind, "at": at}


DAY = [  # SIMULATED fixture day: three ideas, one target-then-trail exit, one stopped, one not entered
    {"idea_id": "sim-a1", "symbol": "SIMHDFC", "family": "STAGED_BREAKOUT", "kind": "OPTION", "side": "BUY",
     "status": "CLOSED", "events": [_ev("IDEA", "t1"), _ev("ACTIVATED", "t2"), _ev("TARGET_1_HIT", "t3"),
                                    _ev("TRAILING_STOP_HIT", "t4")]},
    {"idea_id": "sim-b2", "symbol": "SIMINFY", "family": "EMA_PULLBACK", "kind": "EQUITY", "side": "SELL",
     "status": "CLOSED", "events": [_ev("IDEA", "t1"), _ev("ACTIVATED", "t2"), _ev("STOP_HIT", "t3")]},
    {"idea_id": "sim-c3", "symbol": "SIMTCS", "family": "STAGED_BREAKOUT", "kind": "OPTION", "side": "BUY",
     "status": "APPROACHING", "events": [_ev("WATCHLIST", "t1"), _ev("APPROACHING", "t2")]},
]


def _fixture_app(answer_text="Session: three ideas.", personal=None):
    calls, store = [], Store()
    store.ideas_list = DAY

    async def answer_fn(question, evidence, purpose):
        calls.append((purpose, evidence))
        return {"answer": answer_text, "provider": {"label": "x"}}

    async def personal_fn(day=None):
        return personal or {"available": True}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), store, None, answer_fn=answer_fn, personal_fn=personal_fn, inline_wait_s=2.0))
    return TestClient(app), calls, store


def test_debrief_evidence_lists_the_days_ideas_with_outcomes_and_alert_counts():
    c, calls, store = _fixture_app()
    assert c.get("/api/ideas/desk/ai/debrief").json()["available"]
    block = calls[0][1]["day_ideas"]
    assert block["ideas_total"] == 3 and block["ideas_by_status"] == {"CLOSED": 2, "APPROACHING": 1}
    rows = {r["id"]: r for r in block["ideas_list"]}
    assert set(rows) == {"sim-a1", "sim-b2", "sim-c3"}
    assert rows["sim-a1"] == {"id": "sim-a1", "symbol": "SIMHDFC", "setup": "STAGED_BREAKOUT", "kind": "OPTION",
                              "direction": "bullish view (stock)", "status": "CLOSED", "outcome": "T1 reached, then trailing stop hit"}
    assert rows["sim-b2"]["direction"] == "bearish view (stock)"   # T-1292: the view, not the bare side
    assert rows["sim-b2"]["outcome"] == "stopped out" and rows["sim-c3"]["outcome"] == "not entered"
    assert block["alert_events_by_type"]["ACTIVATED"] == 2 and block["alert_events_by_type"]["TARGET_1_HIT"] == 1
    assert store.last_call["limit"] >= 200 and store.last_call["events"] == "compact"   # not the old 60 cap


def test_ask_about_the_day_carries_the_days_ideas_not_only_the_decisions_table():
    c, calls, _ = _fixture_app()
    assert c.post("/api/ideas/desk/ai/ask", json={"question": "how was my trading day today"}).json()["available"]
    evidence = calls[0][1]
    assert [r["id"] for r in evidence["day_ideas"]["ideas_list"]][:2] == ["sim-a1", "sim-b2"]   # entered first
    assert evidence["is_today"] is True


def test_live_mode_never_carries_a_test_data_label():
    c, calls, _ = _fixture_app(answer_text="The data shows this session is historical test data from today. "
                                           "Three ideas fired.")
    debrief = c.get("/api/ideas/desk/ai/debrief").json()
    ask = c.post("/api/ideas/desk/ai/ask", json={"question": "how was my day"}).json()
    for (_, evidence), answer in zip(calls, (debrief, ask)):
        text = json.dumps(evidence).lower()
        assert evidence["data_mode"].startswith("LIVE")
        assert "test data" not in text and "replay" not in text and "historical" not in text
        assert answer["text"] == "Three ideas fired." and "test data" in answer["warnings"][0]
    # T-1851: the old TEST store is retired; a replay ask is refused, never answered from another store
    assert c.post("/api/ideas/desk/ai/ask", json={"question": "how was my day", "mode": "replay"}).status_code == 422
    assert c.get("/api/ideas/desk/ai/explain?idea_id=sim-a1&mode=replay").status_code == 422


def test_evidence_stays_within_the_size_limit_with_a_full_day():
    many = [{**DAY[i % 3], "idea_id": f"sim-{i:03d}"} for i in range(150)]
    c, calls, store = _fixture_app()
    store.ideas_list = many
    c.get("/api/ideas/desk/ai/debrief")
    evidence = calls[0][1]
    assert len(json.dumps(evidence, separators=(",", ":"))) <= desk_ai_router.EVIDENCE_MAX_CHARS
    block = evidence["day_ideas"]
    assert block["ideas_total"] == 150 and 20 <= len(block["ideas_list"]) < 150
    assert f"{len(block['ideas_list'])} of 150 ideas listed" in block["ideas_listed_note"]


def test_debrief_budget_is_the_trackers_day_budget():
    from ideas.personal_summary_router import summarise
    tracker_budget = {"one_r": 1628.69, "daily_limit_r": 3.0, "daily_budget": 4886.07, "realised_net": 19493.0,
                      "open_risk": 0.0, "used": 0.0, "remaining": 4886.07, "used_pct": 0.0, "enforcement": "ADVISORY"}
    body = {"day": {"date": "2026-10-09", "trades": 13, "wins": 7, "losses": 6, "closed_net": 19493.0,
                    "budget": tracker_budget}, "items": []}
    other = {**tracker_budget, "realised_net": -900.0, "used": 900.0, "remaining": 3986.07, "used_pct": 18.4}
    personal = summarise(body, other)    # the Orchestrator risk-day block differs: the Tracker's figure wins
    c, calls, _ = _fixture_app(personal=personal)
    c.get("/api/ideas/desk/ai/debrief")
    risk = calls[0][1]["your_trades"]["risk_today"]
    for key in ("realised_net", "used"):
        assert risk[key] == tracker_budget[key]
    # T-887: facts only, no personal limit reaches the AI evidence
    assert not {"one_r", "daily_limit_r", "daily_budget", "remaining", "used_pct"} & set(risk)
    assert "today's basis" in risk["source"] and "profit is not a loss" in risk["used_basis"]


# --- 24 Oct perf (Decisions: Explain p95 17 s): one AI generation per idea status
def test_idea_explain_cache_survives_a_new_event_but_not_a_status_change(monkeypatch):
    c, calls = client()
    current = {**IDEA, "events": list(IDEA["events"])}
    monkeypatch.setattr(Store, "idea", lambda self, idea_id, events="full": dict(current) if idea_id == "i-1" else None)
    c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"})
    current["events"] = current["events"] + [{"type": "PRICE", "at": "2026-10-09T04:05:00+00:00", "price": 104}]
    assert c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()["cached"] is True
    assert len(calls) == 1                     # before: the event count was in the key, so every event re-asked the model
    current["status"] = "TARGET_1_HIT"
    assert "cached" not in c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert len(calls) == 2


def test_idea_explain_reads_the_option_quote_and_not_the_owners_trades(monkeypatch):
    from ideas.ideas import liquidity
    quoted = []

    async def prefetch(contracts, wait=False):
        quoted.append(contracts)
        return {}

    async def personal_fn(day=None):
        raise AssertionError("T-2502: an explanation never reads the owner's trades")

    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    option = {**IDEA, "contract": {"tradingsymbol": "NIFTY26OCT24500CE"}}
    monkeypatch.setattr(Store, "idea", lambda self, idea_id, events="full": dict(option))
    seen = []

    async def answer_fn(question, evidence, purpose):
        seen.append(evidence)
        return {"answer": "Why it fired: SIMULATED breakout at 100.", "provider": {"label": "qwen"}}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=answer_fn, personal_fn=personal_fn, inline_wait_s=2.0))
    body = TestClient(app).get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert body["available"], body
    assert quoted and "personal_trades" not in seen[0]
    assert "quote read failed" not in seen[0]["idea"]["card_state"]["quote_words"]


def _quoted_option_app(monkeypatch, quote: dict, answer_of):
    """An option idea whose card quote is ``quote`` (mutable: a later tick), the model answering ``answer_of(card)``."""
    from ideas.ideas import liquidity

    async def prefetch(contracts, wait=False):
        return {}

    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    monkeypatch.setattr(liquidity, "display_quote", lambda answer, now, max_age_s=None: dict(quote))
    option = {**IDEA, "contract": {"tradingsymbol": "MAZDOCK26NOV1760CE"}}
    monkeypatch.setattr(Store, "idea", lambda self, idea_id, events="full": dict(option))
    seen = []

    async def answer_fn(question, evidence, purpose):
        seen.append(evidence["idea"]["card_state"])
        return {"answer": answer_of(evidence["idea"]["card_state"]), "provider": {"label": "qwen"}}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=answer_fn, inline_wait_s=2.0,
                                                   clock=lambda: 100.0))
    return TestClient(app), seen


def test_t2671_a_cached_explanation_naming_an_old_premium_is_written_again(monkeypatch):
    """Live 2 Nov (MAZDOCK 1760 CE): the explanation said 'live, last price 40.95' while the card showed 49.8. The
    explanation is cached per card for 20 minutes and a quote tick is not a new card, so the old code served the answer
    written from the earlier quote. Now the evidence carries the card's as-of and a stated figure that moved is
    written again from the card's quote."""
    quote = {"state": "LIVE", "ltp": 40.95, "bid": 40.9, "ask": 41.0, "as_of": "2026-11-02T07:50:05+00:00", "age_s": 1}
    c, seen = _quoted_option_app(monkeypatch, quote, lambda card: (
        f"Data quality: live quote, last price {card['quote_prices']['ltp']} as of {card['quote_as_of']}."))
    first = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert "40.95 as of 13:20:05 IST" in first["text"] and seen[0]["quote_as_of"] == "13:20:05 IST"
    quote.update(ltp=49.8, bid=49.7, ask=49.9, as_of="2026-11-02T08:05:00+00:00")
    second = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert "cached" not in second and "49.8" in second["text"] and "40.95" not in second["text"]
    assert len(seen) == 2


def test_t2671_an_explanation_naming_no_premium_survives_a_quote_tick_but_not_a_state_change(monkeypatch):
    quote = {"state": "LIVE", "ltp": 40.95, "as_of": "2026-11-02T07:50:05+00:00", "age_s": 1}
    c, seen = _quoted_option_app(monkeypatch, quote, lambda card: f"Data quality: the option quote is {card['quote']}.")
    c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"})
    quote.update(ltp=49.8)
    assert c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()["cached"] is True
    quote.update(state="STALE", age_s=400)
    again = c.get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert "cached" not in again and "stale" in again["text"] and len(seen) == 2
