"""Pullback read (owner 7 Nov 2026): a mocked model, fixed times. Old code: `market/pullback_read` was an unsupported
task, no route, no table, no record. SIMULATED positions and figures."""
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence import pullback, pullback_store as store
from aiad.intelligence.contracts import IntelligenceRequest, IntelligenceResult
from aiad.intelligence.runner import SUPPORTED, run_intelligence
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_phase2 import ollama, snap

NOW = datetime(2026, 11, 9, 6, 10, tzinfo=UTC)
TESTED = "Tested: over 7.5 years a touch was no better than a random time; on 15 live sessions worst day 86 % larger."
FACTS = {"line": {"timeframe": "15m", "ema": 3233.0, "atr": 40.0},
         "candle": {"closed_back": True, "low": 3225.0, "close": 3240.0},
         "volume_on_dip": {"ratio": 0.6},
         "futures_oi": {"available": False, "why": "not held"}}
INPUTS = {"quantity": 700, "lot_size": 350, "avg_price": 100.0, "last_price": 80.0, "gains_when_price": "rises",
          "option_type": "CE", "strike": 3150.0, "price_at_failure": 60.0, "book_open_rupees": 56000.0,
          "book_delta_rupees": 900000.0, "delta_rupees_per_lot": 450000.0}


def ctx(**over):
    return {"facts": FACTS, "add_cap_lots": 2, "tested_record": TESTED, "add_inputs": INPUTS, **over}


def answer(read="HOLDING", conf="moderate", lots=0, why=None):
    return json.dumps({"read": read, "confidence": conf, "add_lots": lots, "why": why if why is not None else [
        {"text": "The candle closed back over the line at 3240.", "cites": ["candle"]}]})


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def run(conn, replies, **over):
    req = IntelligenceRequest(domain="market", task="pullback_read", context=ctx(**over))
    return run_intelligence(req, conn, transport=ollama(capture_handler(list(replies), [])), snap=snap(12))


def model(**over):
    return pullback.PullbackContext.model_validate(ctx(**over))


def test_the_task_is_a_capability():
    assert ("market", "pullback_read") in SUPPORTED


def test_a_read_citing_the_facts_passes_with_its_provider(conn):
    r = run(conn, [answer()])
    assert r.status == "ok" and r.provider == "local"
    out = pullback.outcome_of(r, model())
    assert out["state"] == "READY" and out["read"] == "HOLDING" and out["confidence"] == "moderate"
    assert out["model"] and out["add"]["suggested"] is False   # a position at a loss: said, never suggested


def test_a_line_citing_nothing_is_rejected_and_says_so(conn):
    bad = answer(why=[{"text": "The dip looks fine.", "cites": []}])
    r = run(conn, [bad, bad])
    out = pullback.outcome_of(r, model())
    assert r.status == "unavailable" and out["state"] == "REJECTED"
    assert out["reason"].startswith("AI read rejected") and "cites no fact" in out["reason"]
    assert "read" not in out


def test_an_invented_number_is_rejected(conn):
    bad = answer(why=[{"text": "Volume on the dip was 0.2 times normal.", "cites": ["volume_on_dip"]}])
    out = pullback.outcome_of(run(conn, [bad, bad]), model())
    assert out["state"] == "REJECTED"


def test_a_true_number_from_another_fact_is_not_support():
    line = answer(why=[{"text": "Volume on the dip reached 3240.", "cites": ["volume_on_dip"]}])
    assert any("do not hold" in e for e in pullback.check_answer(json.loads(line), model()))


def test_a_fact_not_given_or_not_available_cannot_be_cited():
    made_up = answer(why=[{"text": "Breadth is fine.", "cites": ["breadth"]}])
    missing = answer(why=[{"text": "Open interest is falling.", "cites": ["futures_oi"]}])
    assert any("not given" in e for e in pullback.check_answer(json.loads(made_up), model()))
    assert any("not available" in e for e in pullback.check_answer(json.loads(missing), model()))


def test_the_wording_guard_still_applies(conn):
    bad = answer(why=[{"text": "You should buy here, the candle closed back.", "cites": ["candle"]}])
    assert pullback.outcome_of(run(conn, [bad, bad]), model())["state"] == "REJECTED"


WINNING = {**INPUTS, "last_price": 120.0}   # bought at 100, now 120: in profit


def test_lots_above_the_cap_or_on_a_failing_read_are_rejected():
    assert any("above the hard cap" in e
               for e in pullback.check_answer(json.loads(answer(lots=3)), model(add_inputs=WINNING)))
    assert any("unless the read is HOLDING" in e
               for e in pullback.check_answer(json.loads(answer("FAILING", lots=1)), model(add_inputs=WINNING)))
    assert any("above the hard cap" in e
               for e in pullback.check_answer(json.loads(answer(lots=1)), model(add_cap_lots=0, add_inputs=WINNING)))


def test_the_cap_is_one_lot_whatever_the_host_sends():
    """Old code: the host's cap of 2 let the model name 2 lots."""
    assert pullback.check_answer(json.loads(answer(lots=1)), model(add_inputs=WINNING)) == []
    assert any("above the hard cap of 1" in e
               for e in pullback.check_answer(json.loads(answer(lots=2)), model(add_inputs=WINNING)))
    assert pullback.evidence(model(add_inputs=WINNING))["add_cap_lots"] == 1
    assert pullback.add_block(model(add_inputs=WINNING), 2)["lots"] == 1


def test_a_position_at_a_loss_is_never_told_it_could_add():
    """Old code: 'You could add 1 lot. This averages a losing option' on a position bought at 100, now 80."""
    assert pullback.evidence(model())["add_cap_lots"] == 0          # the model is told: no add on a loss
    assert any("only for a position in profit" in e for e in pullback.check_answer(json.loads(answer(lots=1)), model()))
    add = pullback.add_block(model(), 1)
    # (100 x 700 + 80 x 350) / 1050 = 93.33; to the failure line (60 - 80) x 1050 = -21,000
    assert add["suggested"] is False and add["lots"] == 0 and add["averaging_a_loser"] is True
    assert add["words"].startswith("This lowers the average of a position at a loss")
    assert "could add" not in add["words"] and "No add is suggested" in add["words"]
    assert add["new_average"] == 93.33 and add["breakeven"] == 3243.33 and add["rupees_to_failure"] == -21000.0
    assert add["cap_lots"] == 0 and add["cap_label"] == "UNCALIBRATED" and add["tested_record"] == TESTED
    assert pullback.add_block(model(), 0)["suggested"] is False   # said on every read of a loss, never suggested


def test_a_position_in_profit_gets_the_add_line_with_breakeven_and_rupees_to_the_failure_line():
    add = pullback.add_block(model(add_inputs=WINNING), 1)
    # (100 x 700 + 120 x 350) / 1050 = 106.67; breakeven 3150 + 106.67; (60 - 120) x 1050 = -63,000 to the line
    assert add["suggested"] is True and add["lots"] == 1 and add["kind"] == "adds to a position in profit"
    assert add["words"].startswith("You could add 1 lot. This adds to a position in profit")
    assert add["new_average"] == 106.67 and add["breakeven"] == 3256.67 and add["rupees_to_failure"] == -63000.0
    assert "new breakeven 3,256.67" in add["words"] and "Rs 63,000 loss on the whole position from here to the failure line" in add["words"]
    assert (add["book_before"], add["book_after"]) == (56000.0, 98000.0) and add["book_delta_after"] == 1350000.0
    assert pullback.add_block(model(add_inputs=WINNING), 0) is None    # no lots named: no suggestion


def test_a_put_in_profit_has_its_breakeven_below_the_strike_and_a_sold_leg_profits_on_a_fall():
    add = pullback.add_block(model(add_inputs={**WINNING, "option_type": "PE"}), 1)
    assert add["breakeven"] == 3043.33
    sold = {**INPUTS, "gains_when_price": "falls"}             # sold at 100, now 80: in profit
    assert pullback.add_block(model(add_inputs=sold), 1)["suggested"] is True
    assert pullback.add_block(model(add_inputs={**WINNING, "gains_when_price": "falls"}), 1)["suggested"] is False


def test_no_add_without_its_figures():
    assert pullback.add_block(model(add_inputs=None), 1) is None
    assert pullback.add_block(model(add_inputs={**INPUTS, "price_at_failure": None}), 1) is None


def test_model_failure_is_not_available_and_a_rejected_context_runs_nothing(conn):
    out = pullback.outcome_of(IntelligenceResult(request_id="r", domain="market", task="pullback_read",
                                                 status="unavailable"), model())
    assert out == {"provider": None, "seconds": 0.0, "model": None, "state": "NOT_AVAILABLE",
                   "reason": pullback.AI_NOT_AVAILABLE}
    r = run(conn, [answer()], facts={"api_key": "abcdefghijklmnop1234567890abcdefghij"})
    assert r.status == "rejected"


# ---- the record ----

def scored(conn, read_id, read, held, *, provider="local", state="READY", start=100.0, close=80.0, gains="rises"):
    store.create(conn, read_id, {"position_id": "p1", "timeframe": "5m", "candle_at": "2026-11-09T05:00:00+00:00",
                                 "trigger_at": "2026-11-09T05:05:00+00:00", "facts": FACTS, "limit_seconds": 60}, NOW)
    store.finish(conn, read_id, {"state": state, "read": read if state == "READY" else None, "confidence": "low",
                                 "provider": provider if state == "READY" else None, "model": "qwen3:8b"}, NOW)
    store.set_outcome(conn, read_id, {"held_day": held, "held_next": None, "held_second": None, "price_at_read": start,
                                      "price_day_close": close, "lot_size": 50, "gains_when_price": gains}, NOW)


def test_no_scored_read_says_no_record_yet(conn):
    assert store.record_line(store.record(conn)) == "AI record: no record yet"
    store.create(conn, "read-0001", {"position_id": "p1", "timeframe": "5m", "candle_at": "c", "trigger_at": "t",
                                     "facts": FACTS, "limit_seconds": 60}, NOW)
    assert store.record_line(store.record(conn)) == "AI record: no record yet"


def test_a_bad_record_shows_as_it_is_against_the_base_rate(conn):
    scored(conn, "read-0001", "HOLDING", False)            # wrong: the line broke, staying cost money
    scored(conn, "read-0002", "HOLDING", False)            # wrong
    scored(conn, "read-0003", "FAILING", True, close=120)  # wrong: it held and staying paid
    scored(conn, "read-0004", "HOLDING", True, close=110)  # right
    scored(conn, "read-0005", "UNCLEAR", True, close=110)  # never right or wrong
    scored(conn, "read-0006", None, True, state="NOT_AVAILABLE", close=110)   # no read, but the line's history counts
    rec = store.record(conn)
    assert store.record_line(rec) == "AI right 1 of 4; saying 'fails' every time: 2 of 4, same day (1 unclear not counted)"
    holding = rec["providers"]["local"]["kinds"]["HOLDING"]["held_day"]
    assert (holding["n"], holding["right"], holding["base_rate"]) == (3, 1, 0.6667)
    assert holding["staying_lost"] == 2 and holding["rupees_per_lot_lost"] == -1000.0   # what HOLDING would have cost
    failing = rec["providers"]["local"]["kinds"]["FAILING"]["held_day"]
    assert (failing["n"], failing["right"], failing["base_rate"], failing["staying_lost"]) == (1, 0, 0.3333, 0)
    assert rec["providers"]["local"]["unclear"] == 1 and rec["reads_unanswered"] == 1


def test_a_failing_read_records_the_money_it_would_have_saved(conn):
    scored(conn, "read-0001", "FAILING", False)
    failing = store.record(conn)["providers"]["local"]["kinds"]["FAILING"]["held_day"]
    assert (failing["right"], failing["staying_lost"], failing["rupees_per_lot_lost"]) == (1, 1, -1000.0)


def test_each_provider_keeps_its_own_record(conn):
    scored(conn, "read-0001", "HOLDING", True, close=110)
    scored(conn, "read-0002", "HOLDING", False, provider="claude")
    rec = store.record(conn)
    assert sorted(rec["providers"]) == ["claude", "local"]
    assert store.record_line(rec, "claude").startswith("AI right 0 of 1;")
    assert store.record_line(rec, "local").startswith("AI right 1 of 1;")


def test_a_sold_option_counts_a_rising_price_as_the_loss(conn):
    scored(conn, "read-0001", "HOLDING", False, start=100, close=120, gains="falls")
    assert store.record(conn)["providers"]["local"]["kinds"]["HOLDING"]["held_day"]["rupees_per_lot_lost"] == -1000.0


def test_a_read_past_its_limit_ends_not_available_and_a_late_answer_does_not_replace_it(conn):
    store.create(conn, "read-0001", {"position_id": "p1", "timeframe": "5m", "candle_at": "c", "trigger_at": "t",
                                     "facts": FACTS, "limit_seconds": 60}, NOW)
    assert store.get(conn, "read-0001", NOW + timedelta(seconds=30), "late")["state"] == "PENDING"
    assert store.get(conn, "read-0001", NOW + timedelta(seconds=61), "late")["state"] == "NOT_AVAILABLE"
    store.finish(conn, "read-0001", {"state": "READY", "read": "HOLDING"}, NOW + timedelta(seconds=62))
    assert store.get(conn, "read-0001", NOW + timedelta(seconds=63), "late")["read"] is None


def test_due_returns_reads_until_their_outcome_is_complete(conn):
    scored(conn, "read-0001", "HOLDING", True)
    when = datetime(2026, 11, 10, tzinfo=UTC)
    assert [r["read_id"] for r in store.due(conn, when)] == ["read-0001"]
    store.set_outcome(conn, "read-0001", {"held_day": True, "complete": True}, NOW)
    assert store.due(conn, when) == []


# ---- the routes ----

@pytest.fixture
def api(tmp_path, monkeypatch):
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    token = create_client(conn, "mia")
    conn.close()
    monkeypatch.setattr(api_app, "run_intelligence", lambda req, conn, **kw: IntelligenceResult(
        request_id=req.request_id, domain=req.domain, task=req.task, status="ok", provider="local",
        result={"json": json.loads(answer())}))
    app = create_app("ui-session-token", db_path=db)
    return TestClient(app, base_url="http://127.0.0.1:8766"), {"Authorization": f"Bearer {token}"}


BODY = {"read_id": "read-0001", "position_id": "p1", "tradingsymbol": "SIMULATED26NOV100CE", "underlying": "SIMULATED",
        "timeframe": "15m", "candle_at": "2026-11-09T05:45:00+00:00", "trigger_at": "2026-11-09T06:00:00+00:00",
        "limit_seconds": 60, "context": ctx()}


def test_post_answers_at_once_the_read_arrives_later_and_is_kept(api):
    client, auth = api
    first = client.post("/v1/pullback/reads", json=BODY, headers=auth)
    assert first.status_code == 202 and first.json()["state"] == "PENDING"
    assert first.json()["limit_seconds"] == 60 and first.json()["record_line"] == "AI record: no record yet"
    assert client.post("/v1/pullback/reads", json=BODY, headers=auth).json()["state"] == "EXISTS"   # once per candle
    for _ in range(100):
        rows = client.get("/v1/pullback/reads", params={"position_id": "p1"}, headers=auth).json()["reads"]
        if rows[0]["state"] != "PENDING":
            break
        time.sleep(0.05)
    assert rows[0]["state"] == "READY" and rows[0]["read"] == "HOLDING" and rows[0]["label"] == "AI"
    assert {k: v for k, v in rows[0]["facts"].items() if k != "verdict"} == FACTS and rows[0]["provider"] == "local"
    saved = client.post("/v1/pullback/outcomes", json={"outcomes": [{"read_id": "read-0001", "outcome": {
        "held_day": True, "held_next": None, "held_second": None}}]}, headers=auth)
    assert saved.json() == {"saved": 1}
    record = client.get("/v1/pullback/record", headers=auth).json()
    assert record["record_line"].startswith("AI right 1 of 1;")


def test_the_routes_need_a_client_and_refuse_secrets(api):
    client, auth = api
    assert client.post("/v1/pullback/reads", json=BODY).status_code == 401
    assert client.get("/v1/pullback/record").status_code == 401
    leaked = {**BODY, "read_id": "read-0002", "context": ctx(facts={"api_key": "abcdefghijklmnop1234567890abcdefghij"})}
    assert client.post("/v1/pullback/reads", json=leaked, headers=auth).status_code == 422
    assert client.get("/v1/pullback/due", params={"before": "2026-11-09T06:00:00"}, headers=auth).status_code == 422
