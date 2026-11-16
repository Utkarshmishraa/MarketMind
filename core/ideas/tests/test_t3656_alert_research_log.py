"""T-3656 (owner spec 16 Nov 2026): the fact log's Round 3 additions. Unique opportunities (raw alerts vs one opportunity per
idea and per symbol + side + family inside the window, duplicates flagged); outcomes with a calculation version and the three
definitions kept apart (net after costs PROVISIONAL); the research predictor's AI prediction and the numeric one logged as two
separate SCORE rows on the same immutable snapshot (a changed snapshot refused) without touching the badge; the Ideas AI
note's explainer block whose verdict comes from the numeric score only, with "explanation unavailable" on any AI failure,
and the owner-only flag. Fixed instants, SIMULATED facts and scores, a real ideas store (migrations included). Fails on the
code before T-3656 (no opportunity ids, no outcome definitions, no research rows, no explainer block or flag)."""
from __future__ import annotations

from datetime import datetime

import pytest

from ideas import alert_budget
from ideas.alerts import second_opinion as so
from ideas.clock import IST
from ideas.tests.test_t3611_alert_news_context import store  # noqa: F401 - its fixture

NOW = datetime(2026, 11, 16, 16, 30, tzinfo=IST)


def facts(symbol="SBIN", side="CE", family="BREAKOUT", at="2026-11-16T10:00:00+05:30"):
    return {"schema": so.FACTS_SCHEMA, "at": at, "session": "2026-11-16", "symbol": symbol, "side": side, "direction": 1,
            "family": family, "is_index": False, "market_chain": {"status": "OK", "pcr": 1.1},
            "own_chain": so.unknown("no option chain recorded for stocks"), "news": so.unknown("news check not done"),
            "similar": so.unknown("too few alerts like this")}


def score(p, base=0.4):
    return {"probability": p, "base_rate": base, "beats_base": True, "skill_state": "BEATS_BASE_RATE", "version": "so-test",
            "n": 1118}


def put_facts(conn, aid, idea, at, sc=None, **kw):
    so._write(conn, aid, "2026-11-16", idea, so.FACTS, so.LIVE, at, NOW, {"facts": facts(at=at, **kw), "score": sc})


def test_dedup_raw_alerts_vs_unique_opportunities():
    rows = [{"alert_id": "a1", "idea_id": "i1", "session": "s", "fired_at": "2026-11-16T10:00:00+05:30", "facts": facts()},
            {"alert_id": "a2", "idea_id": "i1", "session": "s", "fired_at": "2026-11-16T11:30:00+05:30", "facts": facts()},  # same idea
            {"alert_id": "a3", "idea_id": "i2", "session": "s", "fired_at": "2026-11-16T10:20:00+05:30", "facts": facts()},  # 20 min
            {"alert_id": "a4", "idea_id": "i3", "session": "s", "fired_at": "2026-11-16T12:00:00+05:30", "facts": facts()},  # later
            {"alert_id": "a5", "idea_id": "i4", "session": "s", "fired_at": "2026-11-16T10:05:00+05:30", "facts": facts(side="PE")}]
    got = so.opportunity_ids(rows)
    assert got["a1"][0] == got["a2"][0] == got["a3"][0] and not got["a1"][1] and got["a2"][1] and got["a3"][1]
    assert not got["a4"][1] and got["a4"][0] != got["a1"][0]          # outside the window: a new opportunity
    assert not got["a5"][1] and got["a5"][0] != got["a1"][0]          # the other side: its own
    assert so.opportunity_ids(list(reversed(rows))) == got            # order of the input does not matter


def test_outcomes_keep_three_definitions_apart_with_a_calculation_version():
    d = so.outcome_definitions("SL", 0.4)        # stopped first, yet ended above zero R (a trail): the labels differ
    assert d["first_target_before_stop"] == {"label": 0, "provisional": False}
    assert d["net_after_costs"]["label"] == 1 and d["net_after_costs"]["provisional"] is True
    assert d["line_held_day"]["status"] == so.UNKNOWN
    assert so.outcome_definitions("T1", None)["net_after_costs"]["status"] == so.UNKNOWN   # never 0 for unknown
    assert so.OUTCOME_CALC_VERSION == "outcome/2"


def test_research_rows_are_separate_once_and_on_the_logged_snapshot(store):
    with store.connect() as conn:
        put_facts(conn, "a1", "i1", "2026-11-16T10:00:00+05:30", score(0.62))
        put_facts(conn, "a2", "i1", "2026-11-16T10:40:00+05:30", score(0.30))   # a re-send of the idea: a duplicate
        so._write(conn, "a1", "2026-11-16", "i1", so.OUTCOME, so.LIVE, "2026-11-16T10:00:00+05:30", NOW,
                  {"outcome": {"label": 1, "calc_version": so.OUTCOME_CALC_VERSION, "definitions": so.outcome_definitions("T1", 1.2)}})
        snaps = {s["alert_id"]: s for s in so.research_export(conn)}
        assert snaps["a1"]["snapshot_sha"] == so.snapshot_sha(snaps["a1"]["facts"]) and not snaps["a1"]["duplicate"]
        assert snaps["a2"]["duplicate"] and snaps["a2"]["opportunity_id"] == snaps["a1"]["opportunity_id"]
        assert "outcome" not in snaps["a1"]["facts"] and snaps["a1"]["outcomes"]["definitions"]["net_after_costs"]["provisional"]
        badge_before = so.views(conn, ["a1"], {"enabled": True, "agree_margin": 0.05})
        preds = [{"alert_id": "a1", "snapshot_sha": snaps["a1"]["snapshot_sha"], "p_hold": 0.2, "p_raw": 0.45, "call": "F",
                  "model": "round3-B2-runC-step100", "definition": "net_after_costs", "scored_at": NOW.isoformat()},
                 {"alert_id": "a2", "snapshot_sha": "0" * 64, "p_hold": 0.9}]          # a changed snapshot: refused
        assert so.research_import(conn, preds, NOW) == 2                               # a1: research_ai + numeric
        assert so.research_import(conn, preds, NOW) == 0                               # once
        rows = so.rows_of(conn, ["a1", "a2"])
        kinds = [(r["body"]["kind"], r["body"]["prediction"]) for r in rows["a1"] if r["phase"] == so.SCORE]
        assert [k for k, _ in kinds] == [so.RESEARCH_AI, so.NUMERIC]
        assert kinds[0][1]["p_hold"] == 0.2 and kinds[1][1]["probability"] == 0.62   # disagreeing: both logged, apart
        assert not any(r["phase"] == so.SCORE for r in rows["a2"])
        assert so.views(conn, ["a1"], {"enabled": True, "agree_margin": 0.05}) == badge_before   # the badge is untouched


def test_explainer_block_takes_the_verdict_from_the_numeric_score_only():
    snap = {"alert_id": "a1", "facts": facts(), "score": score(0.31)}
    lying = {"status": "ok", "verdict": {"read": "WORKS"}, "why": [{"text": "x", "cites": ["similar"]}], "unknown": [],
             "model": "qwen3-8b-explainer-r3:q8_0", "prompt_version": "r3A-x", "at": "t", "latency_ms": 900,
             "validation": {"passed": True}}
    block = so.explainer_block(snap, lying)
    assert block["verdict"]["read"] == "FAILS" and "verdict" not in block["ai"]       # the AI cannot overwrite it
    assert block["ai"]["validation"] == "passed" and block["ai"]["model"] and block["ai"]["latency_ms"] == 900
    for card in (None, {"status": "unavailable", "words": "explanation unavailable: TimeoutError"},
                 {"status": "rejected", "validation": {"passed": False}, "why": [{"text": "x", "cites": []}]}):
        b = so.explainer_block(snap, card)
        assert b["verdict"]["read"] == "FAILS" and b["ai"]["why"] is None and b["ai"]["words"].startswith("explanation unavailable")
    assert so.explainer_block({**snap, "score": None}, lying)["ai"]["status"] == "unavailable"   # no number, no words


def test_explainer_flag_owner_only_by_default():
    cfg = alert_budget._second_opinion({"second_opinion": {"enabled": True, "agree_margin_pct": 5}})
    assert cfg["explainer"] == "owner"
    assert so.explainer_shown(cfg, owner=True) and not so.explainer_shown(cfg, owner=False)
    assert alert_budget._second_opinion({"second_opinion": {"agree_margin_pct": 5, "explainer": "everyone"}})["explainer"] == "owner"
    assert not so.explainer_shown({**cfg, "explainer": "off"}, owner=True)
    assert not so.explainer_shown({**cfg, "enabled": False}, owner=True)


@pytest.mark.parametrize("owner", [True, False])
def test_the_note_carries_the_explainer_only_for_the_owner(store, owner, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import desk_ai_explain
    monkeypatch.setattr(so, "settings", lambda: {"enabled": True, "agree_margin": 0.05, "explainer": "owner"})
    with store.connect() as conn:
        put_facts(conn, "a1", "IDEA-1", "2026-11-16T10:00:00+05:30", score(0.7))

    class Live:
        def idea(self, idea_id):
            return {"idea_id": idea_id, "status": "NEW", "kind": "EQUITY", "side": "BUY", "family": "BREAKOUT"}

        def connect(self):
            return store.connect()

    async def answer(q, ev, purpose):
        return {"answer": "Why it fired: a breakout.", "provider": {"label": "local AI"}}
    seen = []
    app = FastAPI()
    app.include_router(desk_ai_explain.build_router(Live(), answer_fn=answer, inline_wait_s=5,
                                                    explain_fn=lambda f, s: seen.append(s) or {"status": "unavailable",
                                                                                             "words": "explanation unavailable: TimeoutError"}))
    monkeypatch.setattr("ideas.explain.idea_evidence", lambda idea, review, quote: {"idea": {"direction": "bullish", "card_state": {}}})
    monkeypatch.setattr("ideas.explain.quote_basis", lambda cs: {})
    monkeypatch.setattr("ideas.aiad_text.runtime_off", lambda: False)
    headers = {"x-marketmind-owner-read": "1"} if owner else {}
    body = TestClient(app).get("/api/ideas/desk/ai/explain", params={"idea_id": "IDEA-1"}, headers=headers).json()
    assert body["available"] is True
    if owner:
        assert body["explainer"]["verdict"]["read"] == "WORKS" and body["explainer"]["ai"]["words"].startswith("explanation unavailable")
        assert seen and seen[0]["probability"] == 0.7
    else:
        assert "explainer" not in body
