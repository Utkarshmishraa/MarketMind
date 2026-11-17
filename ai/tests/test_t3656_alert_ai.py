"""T-3656 (owner spec 16 Nov 2026): the Round 3 explainer on a live alert (card 1) and the research predictor's batch scoring
and rolling live figures (card 2). The verdict is the numeric one and cannot be overwritten; an AI timeout, a malformed or an
unsupported answer keeps the verdict and says "explanation unavailable"; no future data enters either request; every snapshot
is scored whether it agrees with the numeric reader or not; duplicates never count twice; the AI page keeps live figures apart
from the round results. SIMULATED facts and answers (fake model calls), fixed instants. Fails on the code before T-3656 (no
alert_explainer or alert_research module, no explain route, no live block)."""
from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from aiad.api import second_opinion_routes
from aiad.intelligence import alert_explainer as ax, alert_research as ar, model_rounds

NOW = datetime(2026, 11, 16, 11, 0, tzinfo=UTC)


def facts(**over):
    f = {"schema": "second_opinion.facts/1", "at": "2026-11-16T10:00:00+05:30", "session": "2026-11-16", "symbol": "SBIN",
         "side": "CE", "direction": 1, "family": "BREAKOUT", "is_index": False,
         "market_chain": {"status": "OK", "symbol": "NIFTY", "as_of": "2026-11-16T09:58:00+05:30", "pcr": 1.12},
         "own_chain": {"status": "UNKNOWN", "reason": "no option chain recorded for stocks"},
         "news": {"status": "UNKNOWN", "reason": "news check not done"},
         "similar": {"status": "OK", "win_pct": 41.0, "alerts": 80, "as_of": "2026-11-13"}}
    f.update(over)
    return f


SCORE = {"probability": 0.31, "base_rate": 0.4, "version": "so-test", "n": 1118, "beats_base": True,
         "skill_state": "BEATS_BASE_RATE"}


def test_no_measured_skill_no_works_or_fails_and_no_model_call():
    """Review C F-6: a score whose model does not beat the base rate gives no verdict word and never calls the model."""
    called = []
    unskilled = {**SCORE, "beats_base": False}
    assert ax.verdict_of(unskilled) is None and "verdict" not in ax.evidence_of(facts(), unskilled)
    card = ax.explain(facts(), unskilled, write=lambda ev: called.append(ev) or "", now=lambda: NOW)
    assert card["verdict"] is None and card["status"] == "unavailable" and not called


def good_answer(ev):
    return json.dumps({"verdict": ev["verdict"]["read"], "why": [{"text": "Alerts like this won 41.0 % of the time.",
                                                                  "cites": ["similar"]}],
                       "unknown": sorted(k for k, v in ev.items() if isinstance(v, dict) and v.get("available") is False)})


def caller(content):
    return lambda evidence: content


def test_a_clean_answer_is_shown_with_its_meta_and_the_numeric_verdict():
    ev = ax.evidence_of(facts(), SCORE)
    card = ax.explain(facts(), SCORE, write=caller(good_answer(ev)), now=lambda: NOW)
    assert card["status"] == "ok" and card["validation"]["passed"] and card["why"][0]["cites"] == ["similar"]
    assert card["verdict"]["read"] == "FAILS" and card["verdict"]["works_probability_pct"] == 31
    assert card["model"] == ax.WRITER and card["prompt_version"] == ax.TEMPLATE_VERSION and card["latency_ms"] is not None
    assert card["unknown"] == ["news", "own_chain"] and card["label"] == "AI"


def test_the_verdict_cannot_be_overwritten():
    ev = ax.evidence_of(facts(), SCORE)
    flipped = json.loads(good_answer(ev))
    flipped["verdict"] = "WORKS"
    card = ax.explain(facts(), SCORE, write=caller(json.dumps(flipped)), now=lambda: NOW)
    assert card["status"] == "rejected" and card["verdict"]["read"] == "FAILS" and card["why"] is None
    assert card["words"].startswith(ax.UNAVAILABLE)


def test_t3790_the_note_is_the_code_template_and_passes_every_check():
    """T-3790 (workstream C, 17 Nov: the template passed every check on 456 real alerts; the language-model explainers
    did not): the default note is written by the template from the cited facts, the chance kept the right way round.
    Old code: explain asked the Ollama tag qwen3-8b-explainer-r3:q8_0 (missing from the live store)."""
    card = ax.explain(facts(), SCORE, now=lambda: NOW)
    assert card["status"] == "ok" and card["validation"]["passed"] and card["label"] == "AI" and card["model"] == ax.WRITER
    assert [line["cites"] for line in card["why"]] == [["verdict"], ["base_rate"], ["similar"]]
    assert card["why"][0]["text"] == ("The second-opinion model gives a 31 % chance that the first target comes before the "
                                      "stop, so the call is FAILS.")
    assert "1118 past alerts" in card["why"][1]["text"] and "41.0 %" in card["why"][2]["text"]
    assert card["unknown"] == ["news", "own_chain"]
    bare = ax.explain(facts(similar={"status": "UNKNOWN", "reason": "none"}), {**SCORE, "base_rate": None}, now=lambda: NOW)
    assert bare["status"] == "ok" and len(bare["why"]) == 1 and bare["unknown"] == ["news", "own_chain", "similar"]
    assert not hasattr(ax, "DEFAULT_TAG") and not hasattr(ax, "MODEL_ENV") and not hasattr(ax, "ARTIFACT")


@pytest.mark.parametrize("content", ["not json", '{"verdict": "FAILS"}', '{"verdict":"FAILS","why":[],"unknown":[]}',
                                     '{"verdict":"FAILS","why":[{"text":"x","cites":["made_up"]}],"unknown":[]}'])
def test_a_malformed_answer_is_rejected(content):
    card = ax.explain(facts(), SCORE, write=caller(content), now=lambda: NOW)
    assert card["status"] == "rejected" and card["verdict"]["read"] == "FAILS" and card["why"] is None


def test_an_unsupported_number_or_name_is_rejected():
    ev = ax.evidence_of(facts(), SCORE)
    for text in ("Alerts like this won 77 % of the time.", "RELIANCE alerts like this won 41.0 % of the time."):
        bad = json.loads(good_answer(ev))
        bad["why"][0]["text"] = text
        card = ax.explain(facts(), SCORE, write=caller(json.dumps(bad)), now=lambda: NOW)
        assert card["status"] == "rejected" and (card["validation"]["unsupported_numbers"] or card["validation"]["unsupported_entities"])


def test_trade_wording_is_rejected():
    ev = ax.evidence_of(facts(), SCORE)
    bad = json.loads(good_answer(ev))
    bad["why"][0]["text"] = "Buy now: alerts like this won 41.0 % of the time."
    assert ax.explain(facts(), SCORE, write=caller(json.dumps(bad)), now=lambda: NOW)["status"] == "rejected"


def test_no_future_data_enters_either_request():
    late_news = facts(news={"status": "OK", "label": "POSITIVE", "read_for": "2026-11-16T10:30:00+05:30"})
    with pytest.raises(ax.FutureData):
        ax.evidence_of(late_news, SCORE)
    with pytest.raises(ax.FutureData):
        ax.evidence_of(facts(similar={"status": "OK", "win_pct": 41.0, "as_of": "2026-11-17"}), SCORE)
    with pytest.raises(ax.FutureData):
        ax.evidence_of(facts(outcome={"label": 1}), SCORE)
    called = []
    card = ax.explain(late_news, SCORE, write=lambda ev: called.append(ev) or "", now=lambda: NOW)
    assert card["status"] == "unavailable" and not called            # never written
    snap = {"alert_id": "a1", "facts": late_news, "snapshot_sha": ar.snapshot_sha(late_news), "numeric": SCORE}
    out = ar.predictions([snap], lambda rows: {r["id"]: 0.5 for r in rows}, NOW)
    assert out == [{"alert_id": "a1", "refused": out[0]["refused"]}] and "dated after" in out[0]["refused"]
    clean = ar.row_of({"alert_id": "a2", "facts": facts(), "snapshot_sha": ar.snapshot_sha(facts()), "numeric": SCORE})
    prompt = clean["messages"][0]["content"]
    assert '"verdict"' not in prompt and "outcome" not in prompt     # the predictor never sees the numeric verdict


def test_a_chain_expiry_is_a_contract_term_not_future_data():
    """Workstream C (17 Nov 2026): every logged chain carries its expiry (a later date known in advance). The check refused
    1,159 of 1,592 real facts bodies on it, so the explainer, the research predictor and the retrain dropped every alert
    with a chain. A later as_of in the same block is still refused."""
    chain = {"status": "OK", "symbol": "NIFTY", "as_of": "2026-11-16T09:58:00+05:30", "expiry": "2026-11-17", "pcr": 1.12}
    ev = ax.evidence_of(facts(market_chain=chain), SCORE)
    assert ev["market_chain"]["expiry"] == "2026-11-17"
    with pytest.raises(ax.FutureData):
        ax.evidence_of(facts(market_chain={**chain, "as_of": "2026-11-16T10:05:00+05:30"}), SCORE)


def test_every_snapshot_is_scored_agree_or_not_and_a_changed_one_is_refused():
    a, b = facts(), facts(symbol="TCS")
    snaps = [{"alert_id": "a", "facts": a, "snapshot_sha": ar.snapshot_sha(a), "numeric": SCORE},
             {"alert_id": "b", "facts": b, "snapshot_sha": ar.snapshot_sha(b), "numeric": SCORE},
             {"alert_id": "c", "facts": facts(symbol="INFY"), "snapshot_sha": ar.snapshot_sha(a), "numeric": SCORE}]
    out = ar.predictions(snaps, lambda rows: {"a": 0.9, "b": 0.1}, NOW)
    scored = {r["alert_id"]: r for r in out if "p_hold" in r}
    assert set(scored) == {"a", "b"} and scored["a"]["call"] != scored["b"]["call"]   # agreeing or not, both logged
    assert scored["a"]["p_hold"] == round(ar.calibrated(0.9), 4) and scored["a"]["label"] == ar.LABEL
    assert [r["alert_id"] for r in out if "refused" in r] == ["c"]
    assert ar.predictions(snaps[:1], lambda rows: {"a": 0.9}, NOW, done={"a"}) == []   # once


def _export(aid, held, ai_dup=False, market=False, p=0.6):
    defs = {"first_target_before_stop": {"label": int(bool(held)), "provisional": False},
            "net_after_costs": {"label": int(bool(held)), "provisional": True}, "line_held_day": {"status": "UNKNOWN"}}
    return {"alert_id": aid, "facts": {**facts(), "is_index": market}, "numeric": {"probability": p}, "duplicate": ai_dup,
            "outcomes": {"definitions": defs} if held is not None else None}


def test_metrics_count_unique_opportunities_and_keep_definitions_apart():
    export = [_export("a", True), _export("b", False, p=0.3), _export("c", True, ai_dup=True), _export("d", None),
              _export("e", False, market=True, p=0.7)]
    preds = [{"alert_id": k, "p_hold": v} for k, v in {"a": 0.8, "b": 0.2, "c": 0.1, "d": 0.5, "e": 0.6}.items()]
    m = ar.metrics(export, preds, NOW)
    assert m["counts"] == {"raw_alerts": 5, "unique_opportunities": 4, "duplicates": 1, "ai_scored": 4, "resolved": 3, "unresolved": 1}
    net = m["definitions"]["net_after_costs"]
    o = net["groups"]["overall"]["ai"]
    assert net["provisional"] and o["n"] == 3 and o["confusion"] == {"said_hold_held": 1, "said_hold_failed": 1,
                                                                      "said_fail_held": 0, "said_fail_failed": 1}
    assert o["prevalence_brier"] == round((1 / 3) * (2 / 3), 4) and abs(o["skill"] - (1 - o["brier"] / o["prevalence_brier"])) < 1e-3
    assert net["groups"]["market:index"]["ai"]["n"] == 1 and "setup:BREAKOUT" in net["groups"]
    assert m["definitions"]["line_held_day"]["groups"]["overall"]["ai"] == {"n": 0}
    assert m["label"] == "RESEARCH ONLY - NOT A TRADING SIGNAL" and "after-close batch" in m["mode"]


def test_the_ai_page_keeps_live_figures_apart_from_rounds(tmp_path):
    (tmp_path / "live").mkdir()
    (tmp_path / "live" / "research_predictor.json").write_text(json.dumps(ar.metrics([_export("a", True)], [{"alert_id": "a", "p_hold": 0.7}], NOW)))
    view = model_rounds.view(tmp_path)
    assert view["rounds"] == [] and view["live"]["schema"] == ar.SCHEMA and view["live"]["counts"]["raw_alerts"] == 1
    assert model_rounds.view(None)["live"] is None


def test_the_explain_route_needs_the_capability():
    app, granted = FastAPI(), {"mia": {"market/second_opinion"}}

    def require(client, cap):
        if cap not in granted.get(client, set()):
            raise HTTPException(status_code=403, detail="no")
    second_opinion_routes.register(app, client_guard=lambda: "mia", require_capability=require,
                                   explain_fn=lambda f, s: ax.explain(f, s, write=caller("not json"), now=lambda: NOW))
    web = TestClient(app)
    got = web.post("/v1/second_opinion/explain", json={"facts": facts(), "score": SCORE}).json()
    assert got["status"] == "rejected" and got["verdict"]["read"] == "FAILS"
    granted["mia"] = set()
    assert web.post("/v1/second_opinion/explain", json={"facts": facts(), "score": SCORE}).status_code == 403
