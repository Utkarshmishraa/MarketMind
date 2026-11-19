"""T-3765 wiring: GET /api/ideas/opportunities joins the scanner's shortlist with the evidence grade of each name's rule family
and ranks it (ideas.opportunities). Fixtures only; no store, no clock beyond the injected one. Before this there was no read:
the ranking existed only as a pure function nothing called."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import opportunities_router as orr

VIEW = {"at": "2026-11-20T10:00:00+05:30", "session": "2026-11-20", "scanned": 180, "universe": 200, "shortlist": [
    {"symbol": "AAA", "side": "CE", "level": 101.0, "level_kind": "list", "distance_pct": 0.2, "close": 100.8},
    {"symbol": "BBB", "side": "PE", "level": 90.0, "level_kind": "previous day", "distance_pct": 0.1, "close": 90.1},
    {"symbol": "CCC", "side": "CE", "level": 55.0, "level_kind": "list", "distance_pct": 2.5, "close": 53.6},
]}
FAMILIES = {"rows": [
    {"family": "STAGED_BREAKOUT", "side": "CE", "kind": "LONG_RUN", "grade": {"grade": "SMALL EDGE"}},
    {"family": "STAGED_BREAKDOWN", "side": "PE", "kind": "LONG_RUN", "grade": {"grade": "NO EDGE"}},
    {"family": "STAGED_BREAKOUT", "side": "CE", "kind": "RECENT_ONLY", "grade": {"grade": "PROVEN"}},   # never stands in
]}


def client(view, families, clock=lambda: 0.0):
    async def read():
        got = families()
        return got
    app = FastAPI()
    app.include_router(orr.build_router(lambda: view, read, clock))
    return TestClient(app)


def test_grade_first_then_distance_with_the_unproven_group_and_the_sample_size():
    body = client(VIEW, lambda: FAMILIES).get("/api/ideas/opportunities").json()
    assert body["state"] == "READY" and body["label"].startswith("DECISION SUPPORT / UNCALIBRATED")
    assert [r["name"] for r in body["ranked"]] == ["AAA", "CCC"]           # SMALL EDGE both, nearer first
    assert [r["name"] for r in body["unproven"]] == ["BBB"]                # its family: NO EDGE, however near
    assert body["unproven"][0]["why_not"].startswith("its rule family has not shown an edge (no edge)")
    assert body["ranked"][1]["why_not"].startswith(orr.GATE_FAR) and body["ranked"][0]["why_not"] is None
    assert body["near"] == ["AAA"] and body["silence"] is None
    assert body["sample"] == {"scanned": 180, "universe": 200, "listed": 3}


def test_a_recent_only_row_never_grades_a_family_and_no_grade_means_not_tested():
    assert orr.grade_map(FAMILIES) == {("STAGED_BREAKOUT", "CE"): "SMALL EDGE", ("STAGED_BREAKDOWN", "PE"): "NO EDGE"}
    body = client(VIEW, lambda: {"rows": []}).get("/api/ideas/opportunities").json()
    assert body["ranked"] == [] and {r["grade"] for r in body["unproven"]} == {"NOT TESTED"}
    assert "silence card" in body["silence"]                               # nothing verified near: it points to the silence card


def test_before_the_first_scan_the_board_is_empty_and_says_so():
    body = client(None, lambda: FAMILIES).get("/api/ideas/opportunities").json()
    assert body["state"] == "NONE" and body["ranked"] == [] and body["unproven"] == [] and "scan" in body["note"]


def test_an_unreadable_grade_source_is_stated_and_every_name_is_not_tested():
    def broken():
        raise RuntimeError("no summary")
    body = client(VIEW, broken).get("/api/ideas/opportunities").json()
    assert body["state"] == "READY" and body["ranked"] == []
    assert "could not be read" in body["grades_note"] and {r["grade"] for r in body["unproven"]} == {"NOT TESTED"}


def test_the_grades_are_kept_for_five_minutes():
    calls, now = [], [0.0]
    def families():
        calls.append(1)
        return FAMILIES
    c = client(VIEW, families, lambda: now[0])
    c.get("/api/ideas/opportunities"); c.get("/api/ideas/opportunities")
    assert len(calls) == 1
    now[0] = orr.GRADE_TTL_S + 1
    c.get("/api/ideas/opportunities")
    assert len(calls) == 2


def test_the_families_body_grades_the_summary_rows_by_the_one_grader():
    """families_body reads the Backtest page's own summary and research and returns rows keyed by family and side."""
    import asyncio

    class Prepared:
        async def summary(self):
            return {"state": "OK", "families": [{"family": "STAGED_BREAKOUT", "side": "CE", "trades": 12, "expectancy_rs": -40.0}]}

        def research(self):
            return {"state": "UNAVAILABLE"}
    grades = orr.grade_map(asyncio.run(orr.families_body(Prepared())))
    assert grades == {("STAGED_BREAKOUT", "CE"): "NO EDGE"}               # 12 trades, a loss: never an edge
