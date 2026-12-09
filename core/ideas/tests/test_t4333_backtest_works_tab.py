"""T-4333 stage 1: GET /api/ideas/backtest/view/works, the ranked list of every stored strategy result for Research › Results.
The part is built in a process of its own from the night's files (stubbed here), kept, and joined to the families tab's own grade; a
request never computes. Fixed data, no clock, no network."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi import FastAPI

from ideas import backtest_view as bv, backtest_works as bw
from ideas.tests.test_t3273_backtest_view import REGISTER, RESEARCH, SUMMARY

RISK = {"state": "OK", "unit": "R", "mean_r": 0.2, "win_rate": 0.5, "r2_cumulative_r": 0.9, "kelly": {"full": 0.2}, "monte_carlo": {"block": {}},
        "doubling": {}, "label": "RESEARCH · SIMULATED · NOT CERTIFIED"}


def _row(key: str, tier: str, kind: str = "RULE_LINE", **extra) -> dict:
    return {"key": key, "kind": kind, "tier": tier, "rank": 1, "name": key, "development": {"n": 100, "mean_net_pct": 0.1, "net_positive": tier != "NO_EDGE"},
            "confirmation": {"state": "WAITING", "n": 3}, "correction": {"state": "FAILS"}, "grade": "NO EDGE", "risk": dict(RISK), **extra}


WORKS = {"schema": "works/1", "state": "OK", "label": "RESEARCH / PAPER / SIMULATED · NOT CERTIFIED.", "risk_basis": "x", "note": "n", "built_at": "t",
         "tiers": [{"code": "CORRECTED", "words": "a"}, {"code": "WITHIN_CHANCE", "words": "b"}, {"code": "NO_EDGE", "words": "c"}],
         "counts": {"results": 4, "passes_correction_and_confirmed": 0}, "sources": {},
         "rows": [_row("R1|signal", "CORRECTED"), _row("R2|signal", "WITHIN_CHANCE"), _row("R3|signal", "NO_EDGE"),
                  _row("STAGED_BREAKOUT|CE|MODELLED", "NO_EDGE", "LIVE_FAMILY", family="STAGED_BREAKOUT", side="CE", grade=None,
                       development={"n": 120, "mean_net_rupees": 55.0, "mean_r": 0.1, "net_positive": True})]}


def test_a_live_idea_types_grade_is_the_families_tabs_own_and_a_rule_keeps_its_stored_grade():
    families = {"rows": [{"key": "STAGED_BREAKOUT-CE", "grade": {"grade": "SMALL EDGE"}}]}
    joined = bw.join_grades(WORKS, families)
    by = {r["key"]: r for r in joined["rows"]}
    assert by["STAGED_BREAKOUT|CE|MODELLED"]["grade"] == "SMALL EDGE" and by["R1|signal"]["grade"] == "NO EDGE"
    assert bw.join_grades(WORKS, None)["rows"][3]["grade"] is None            # no families read: ungraded, never invented


def test_only_the_card_rows_keep_the_full_risk_block():
    slim = {r["key"]: r for r in bw.slim(WORKS)["rows"]}
    assert "monte_carlo" in slim["R1|signal"]["risk"] and "kelly" in slim["STAGED_BREAKOUT|CE|MODELLED"]["risk"]
    for key in ("R2|signal", "R3|signal"):
        assert set(slim[key]["risk"]) <= set(bw.RECORD_KEYS) and "monte_carlo" not in slim[key]["risk"]


def test_the_basis_sentences_no_screen_reads_are_not_sent_and_the_figures_are():
    row = _row("R4|signal", "NO_EDGE", development={"n": 7, "t": 0.2, "basis": "words", "unit": "u", "selection_window": {}, "later_window": {"n": 2}},
               confirmation={"state": "WAITING", "n": 3, "basis": "words"})
    works = {**WORKS, "rows": [row]}
    sent = bw.slim(works)["rows"][0]
    assert sent["development"] == {"n": 7, "t": 0.2, "later_window": {"n": 2}} and sent["confirmation"] == {"state": "WAITING", "n": 3}
    assert "basis" in row["development"], "the kept list itself is never changed"


def test_which_strategies_we_used_says_good_or_bad_from_each_types_own_record():
    used = bw.answer(WORKS)
    assert [u["key"] for u in used] == ["STAGED_BREAKOUT|CE|MODELLED"] and used[0]["verdict"] == bw.ANSWER_WORDS["good"]
    bad = {**WORKS, "rows": [_row("X|PE|MODELLED", "NO_EDGE", "LIVE_FAMILY", family="X", side="PE", development={"n": 5, "mean_net_rupees": -9.0, "net_positive": False})]}
    assert bw.answer(bad)[0]["verdict"] == bw.ANSWER_WORDS["bad"]
    none = {**WORKS, "rows": [_row("Y|BUY|EQUITY", "NO_EDGE", "LIVE_FAMILY", family="Y", side="BUY", development={"n": 0, "mean_net_rupees": None, "net_positive": False})]}
    assert bw.answer(none)[0]["verdict"] == bw.ANSWER_WORDS["none"]
    assert bw.view(None, None) is None


@pytest.fixture
def app(tmp_path, monkeypatch):
    from ideas import strategy_register
    from ideas.ideas import type_lifecycle
    monkeypatch.setattr(strategy_register, "compute", lambda db, live, summary: REGISTER)
    monkeypatch.setattr(type_lifecycle, "view", lambda db, source: {"types": [], "rule": "the ladder"})
    monkeypatch.setattr(bv.BacktestView, "_curves_build", lambda self: {})
    monkeypatch.setattr(bv.BacktestView, "_works_stamp", lambda self: 1)
    monkeypatch.setattr(bv.BacktestView, "_works_build", lambda self: WORKS)
    view = bv.BacktestView(tmp_path / "trading.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH)
    api = FastAPI()
    api.include_router(bv.build_router(tmp_path / "trading.sqlite3", view=view))
    return api


def _get(app, path):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            return await c.get(path)
    return asyncio.run(run())


def test_the_works_tab_is_a_prepared_read_with_the_part_state_and_the_label(app):
    body = {}
    for _ in range(100):   # the first build never holds the read: BUILDING, then the kept value
        body = _get(app, "/api/ideas/backtest/view/works").json()
        if body["works"]:
            break
        assert body["parts"]["works"]["state"] == "BUILDING"
        time.sleep(0.02)
    assert body["tab"] == "works" and body["parts"]["works"]["state"] == "OK"
    works = body["works"]
    assert "NOT CERTIFIED" in works["label"] and works["counts"]["passes_correction_and_confirmed"] == 0
    assert works["used"][0]["key"] == "STAGED_BREAKOUT|CE|MODELLED"
    assert {r["key"]: r for r in works["rows"]}["STAGED_BREAKOUT|CE|MODELLED"]["grade"] == "NO EDGE"   # the families tab's grade for STAGED_BREAKOUT-CE


def test_the_tab_is_listed_and_no_request_computes(app, monkeypatch):
    assert "works" in bv.TABS
    _get(app, "/api/ideas/backtest/view/works")
    calls = []
    monkeypatch.setattr(bv.BacktestView, "_works_build", lambda self: calls.append(1) or WORKS)
    for _ in range(3):
        _get(app, "/api/ideas/backtest/view/works")
    assert calls == []                                                          # the stamp did not change: served from the kept part


def test_an_unreadable_source_is_said_never_an_empty_list(tmp_path, monkeypatch):
    def boom(self):
        raise FileNotFoundError("no replay data root")
    monkeypatch.setattr(bv.BacktestView, "_works_build", boom)
    monkeypatch.setattr(bv.BacktestView, "_works_stamp", lambda self: 1)
    view = bv.BacktestView(tmp_path / "t.sqlite3", None, summary=lambda: SUMMARY, research=lambda: RESEARCH)
    import asyncio as _a
    body = _a.run(view.tab("works"))
    for _ in range(50):
        body = _a.run(view.tab("works"))
        if body["parts"]["works"]["state"] != "BUILDING":
            break
        time.sleep(0.02)
    assert body["works"] is None and body["parts"]["works"]["state"] in ("UNAVAILABLE", "RETRYING")
    assert "no replay data root" in body["parts"]["works"]["reason"]
