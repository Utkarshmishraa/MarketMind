"""T-178 Trade desk: questions about MIA's trades answered only from MIA's evidence. SIMULATED data only."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence import trade_desk
from aiad.intelligence.contracts import IntelligenceRequest, IntelligenceResult
from aiad.intelligence.runner import run_intelligence
from aiad.storage.db import connect, migrate
from tests.test_intelligence_market import FIXTURE

H = {"X-AIAD-Token": "tok"}
DAY = str(FIXTURE.get("created_at", "2026-10-05"))[:10]
BLOCKED = {**FIXTURE, "decision_id": "blocked-1", "decision": "NO_TRADE",
           "risk": {"reasons": ["OPTION_SPREAD_UNAVAILABLE", "PROVIDER_DISAGREEMENT"]}}
IDEA = {"idea_id": "idea-1", "symbol": "SIMULATED", "kind": "EQUITY", "side": "SELL", "status": "ACTIVE",
        "opened_session": DAY, "entry_at": f"{DAY} 10:30:00+05:30", "entry": 544.8, "stop": 569.8, "targets": [531.2],
        "reasons": ["SIMULATED breakdown"], "events": [{"type": "NEW_IDEA", "at": f"{DAY}T10:30:00+05:30", "price": 544.8}]}


def test_gather_compacts_explains_blocks_and_fits_the_budget():
    many = [{**IDEA, "idea_id": f"i{n}", "reasons": ["x" * 400] * 10} for n in range(60)]
    ev = trade_desk.gather([BLOCKED, FIXTURE], many, {"idea": IDEA}, DAY)
    assert len(json.dumps(ev, default=str)) <= trade_desk.EVIDENCE_CHARS
    assert ev["no_trade_summary"]["count"] >= 1
    meanings = {m["code"]: m["meaning"] for m in ev["block_meanings"]}
    assert meanings["OPTION_SPREAD_UNAVAILABLE"].startswith("no fresh bid")
    assert ev["focus"]["idea"]["idea_id"] == "idea-1"


def test_grounding_flags_figures_that_are_not_in_the_evidence():
    ctx = trade_desk.DeskContext(question="What was the stop?", evidence={"ideas": [trade_desk.compact_idea(IDEA)]})
    ok, errors = trade_desk.grounding_check("The stop was 569.8 and the target 531.2.", ctx)
    assert ok.passed and not errors
    bad, errors = trade_desk.grounding_check("The stop was 612.4.", ctx)
    assert not bad.passed and "612.4" in errors[0]


def test_runner_rejects_invalid_or_credential_bearing_questions(tmp_path):
    conn = connect(tmp_path / "r.sqlite3")
    migrate(conn)
    short = run_intelligence(IntelligenceRequest(domain="market", task="answer_question",
                                                 context={"question": "?", "evidence": {}}), conn)
    assert short.status == "rejected"
    secret = run_intelligence(IntelligenceRequest(domain="market", task="answer_question",
                                                  context={"question": "What happened?", "evidence": {"api_key": "abc123"}}), conn)
    assert secret.status == "rejected" and "credentials" in " ".join(secret.warnings + [secret.model_dump_json()]).lower()


def mia(request):
    path = request.url.path
    if path == "/health":
        return httpx.Response(200, json={"status": "ok"})
    if path == "/api/orchestrator/history":
        return httpx.Response(200, json={"items": [BLOCKED, FIXTURE]})
    if path == "/api/orchestrator/ideas":
        return httpx.Response(200, json={"items": [IDEA]})
    if path == "/api/orchestrator/ideas/idea-1/review":
        return httpx.Response(200, json={"idea": IDEA, "review": "SIMULATED review"})
    return httpx.Response(404)


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "d.sqlite3"
    migrate(connect(db))
    seen = []

    def fake_run(req, conn, **kw):
        seen.append(req)
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                                  result={"text": "SIMULATED answer"})

    monkeypatch.setattr(api_app, "run_intelligence", fake_run)
    app = create_app("tok", db_path=db, mia_url="http://127.0.0.1:8001", mia_transport=httpx.MockTransport(mia))
    return TestClient(app, base_url="http://127.0.0.1:8766"), seen


def test_desk_lists_the_session_and_needs_the_token(client):
    c, _ = client
    assert c.get("/v1/market/desk").status_code == 401
    body = c.get(f"/v1/market/desk?session={DAY}", headers=H).json()
    assert body["session"] == DAY and body["ideas"][0]["idea_id"] == "idea-1"
    assert body["no_trade_summary"]["count"] >= 1 and "OPTION_SPREAD_UNAVAILABLE" in body["block_meanings"]


def test_ask_streams_evidence_then_a_checked_answer_focused_on_an_idea(client):
    c, seen = client
    with c.stream("POST", "/v1/market/ask", headers=H,
                  json={"question": "Why was this idea opened?", "idea_id": "idea-1", "session": DAY}) as r:
        evs = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "stage" and "evidence" in kinds and kinds[-1] == "result"
    assert evs[-1]["result"]["text"] == "SIMULATED answer" and evs[-1]["evidence_used"]["focus"]
    req = seen[0]
    assert (req.domain, req.task) == ("market", "answer_question") and req.context["question"].startswith("Why")
    assert c.post("/v1/market/ask", headers=H, json={"question": "x"}).status_code == 422


def test_evidence_with_every_block_code_passes_the_credential_filter():
    """Live test 5 Oct: MARKET_SESSION_UNAVAILABLE as a key made the whole question 'contain credentials'."""
    from aiad.intelligence.safety import check_context
    every = {**BLOCKED, "risk": {"reasons": list(trade_desk.GLOSSARY)}}
    check_context({"question": "Why?", "evidence": trade_desk.gather([every], [IDEA], None, DAY)})


def test_a_desk_answer_with_a_trade_instruction_is_withheld_with_a_reason(tmp_path):
    """Live 8 Oct (request 447): qwen3:14b wrote 'buy' twice; the UI showed only 'validation failure'."""
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "w.sqlite3")
    migrate(conn)
    bodies: list = []
    ev = trade_desk.gather([BLOCKED], [IDEA], None, DAY)
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question", context={"question": "Should I take idea-1?", "evidence": ev}),
        conn, transport=ollama(capture_handler(["Buy idea-1 now.", "Buy it at the open."], bodies)), snap=snap(12),
        providers=["local"])
    assert r.status == "unavailable" and r.result is None
    assert r.withheld and r.withheld["phrase"] == "buy" and "MarketMind never gives trade advice" in r.withheld["reason"]
    assert "the instruction word 'buy'" in json.dumps(bodies[1])
    assert "Never tell the user to buy, sell, enter, exit, go long or go short" in json.dumps(bodies[0])


def test_raw_field_names_become_plain_words_and_figures_stay():
    """Rehearsal 9 Oct: the desk answer said 'no user trades in entry_decisions_sample' and named the key `focus`."""
    out = trade_desk.plain_field_names(
        "There are no user trades in entry_decisions_sample; the `focus` row is NIFTY 22200 CE at 93.6. "
        "Focus on the stop 58.6; r_multiple_now is -0.15 and some_other_key is listed. He said \"hello\".")
    assert "entry_decisions_sample" not in out and "`focus`" not in out and "r_multiple_now" not in out and "_" not in out
    assert "entry decisions sample" in out and "the row you have open is NIFTY" in out and "trade R now is -0.15" in out
    assert "Focus on the stop 58.6" in out and "some other key" in out and '"hello"' in out
    assert "never write the evidence's field names" in trade_desk.SYSTEM


def test_the_desk_runner_returns_the_answer_without_field_names(tmp_path):
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "f.sqlite3")
    migrate(conn)
    ev = trade_desk.gather([BLOCKED], [IDEA], {"idea": IDEA}, DAY)
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question", context={"question": "What is open?", "evidence": ev}),
        conn, transport=ollama(capture_handler(["The `focus` row is idea-1; entry_decisions_sample lists blocked-1."], [])),
        snap=snap(12), providers=["local"])
    assert r.status == "ok", r.warnings
    assert r.result["text"] == "The row you have open is idea-1; entry decisions sample lists blocked-1."


# Rehearsal 9 Oct (shots 41/42): WATCH_ONLY rows showed entry/stop "0 / 0"; PAGEIND BUY showed stop 870 above entry 757
# (the stop trailed after a target, shown as if it were the stop). SIMULATED rows shaped like MIA's annotated /ideas.
WATCH = {"idea_id": "w-1", "symbol": "IEX", "kind": "OPTION", "side": "BUY", "status": "WATCH_ONLY", "entry": 0, "stop": 0,
         "targets": [], "levels_valid": False, "levels_issue": "ENTRY_MISSING_OR_NOT_POSITIVE", "initial_stop": 0.0}
TRAILED = {"idea_id": "t-1", "symbol": "PAGEIND", "kind": "OPTION", "side": "BUY", "status": "ACTIVE", "entry": 757.0,
           "stop": 870.0, "targets": [870.0, 960.0], "levels_valid": True, "levels_issue": None, "initial_stop": 640.0,
           "stop_trailed": True}
BAD = {**TRAILED, "idea_id": "b-1", "symbol": "SIMBAD", "stop": 870.0, "initial_stop": 870.0, "stop_trailed": False,
       "levels_valid": False, "levels_issue": "STOP_NOT_BELOW_ENTRY"}


def test_desk_levels_no_zero_levels_stop_at_entry_and_inconsistent_flag():
    w = trade_desk.desk_levels(WATCH)
    assert w["state"] == "NO_LEVELS" and w["entry"] is None and w["stop_at_entry"] is None and "watch-only" in w["note"]
    t = trade_desk.desk_levels(TRAILED)
    assert t["state"] == "OK" and t["stop_at_entry"] == 640.0 and t["current_stop"] == 870.0 and t["trailed"] is True
    assert "trailed to 870" in t["note"]
    b = trade_desk.desk_levels(BAD)
    assert b["state"] == "INCONSISTENT" and b["note"] == "levels inconsistent: STOP_NOT_BELOW_ENTRY"
    # an older MIA without the annotation: the coherence check still runs on the stop in force at entry
    raw = {k: v for k, v in BAD.items() if k not in ("levels_valid", "levels_issue", "initial_stop", "stop_trailed")}
    assert trade_desk.desk_levels(raw)["state"] == "INCONSISTENT"
    sell = {**raw, "side": "SELL", "entry": 757.0, "stop": 800.0, "targets": [700.0]}
    assert trade_desk.desk_levels(sell)["state"] == "OK"


def test_evidence_never_states_zero_levels_and_carries_the_level_flags():
    w = trade_desk.compact_idea(WATCH)
    assert w["entry"] is None and w["initial_stop"] is None and w["current_stop"] is None and "watch-only" in w["levels_check"]
    assert "levels_check" not in trade_desk.compact_idea(TRAILED)
    assert trade_desk.compact_idea(BAD)["levels_check"].startswith("levels inconsistent")


def test_desk_rows_carry_the_levels_the_table_shows(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(api_app.MiaConnector, "session_ideas", lambda self, store, day: ([WATCH, TRAILED, BAD], True))
    rows = {i["idea_id"]: i for i in c.get(f"/v1/market/desk?session={DAY}", headers=H).json()["ideas"]}
    assert rows["w-1"]["levels"]["state"] == "NO_LEVELS"
    assert rows["t-1"]["levels"]["stop_at_entry"] == 640.0 and rows["t-1"]["levels"]["trailed"]
    assert rows["b-1"]["levels"]["state"] == "INCONSISTENT"
