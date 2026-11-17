"""T-3801: the two Research reads over HTTP (GET /api/ideas/jump-risk, /api/ideas/companies[/<symbol>]) with a fixed
clock and job status: what each answers with data, with no store, and that both are mounted by the ideas app. The
company store is filled by its real writer. Fails on the old code: neither route existed."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fundamentals.records import Company
from fundamentals.store import Store
from ideas import companies_router
from ideas.clock import IST
from ideas.jump_risk import router as jrouter
from ideas.jump_risk.store import JumpRiskStore

NOW = datetime(2026, 11, 17, 18, 0, tzinfo=IST)
CFG = {"enabled": True, "ai_extract": True, "news_stream": {"enabled": True},
       "companies": [{"nse_symbol": "HAL", "name": "Hindustan Aeronautics Limited", "ir_page": None}],
       "sources": {"ai_filings": {"enabled": True}, "bse_announcements": {"enabled": True}}}


def status(job, now):
    return {"job": job, "last_session": "2026-11-16", "last_status": "SUCCESS", "last_finished_at": None,
            "last_result": "done", "next_run_at": "2026-11-18T16:00+05:30"}


def client(router) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_companies_lists_the_store_with_its_two_jobs_and_the_owner_needs(tmp_path):
    path = tmp_path / "fundamentals.sqlite3"
    Store(path).upsert_company(Company(nse_symbol="HAL", name="Hindustan Aeronautics Limited"), datetime(2026, 11, 16, tzinfo=UTC))
    c = client(companies_router.build_router(path, now=lambda: NOW, status_of=status, config_of=lambda: CFG))
    body = c.get("/api/ideas/companies").json()
    assert body["state"] == "OK" and [x["nse_symbol"] for x in body["companies"]] == ["HAL"]
    assert [j["name"] for j in body["jobs"]] == ["Company filings refresh", "Facts from stored news"]
    assert body["owner_needs"] == ["Investor-relations page not named yet for HAL: their results and order-book pages are "
                                   "not read until the owner names them."]
    card = c.get("/api/ideas/companies/hal").json()
    assert card["state"] == "OK" and card["company"]["name"] == "Hindustan Aeronautics Limited" and card["facts"] == []
    assert c.get("/api/ideas/companies/NOPE").json()["state"] == "NOT_FOUND"
    assert c.get("/api/ideas/companies/bad%20name").status_code == 422


def test_companies_with_no_store_says_so_and_which_jobs_fill_it(tmp_path):
    c = client(companies_router.build_router(tmp_path / "none.sqlite3", now=lambda: NOW, status_of=status, config_of=lambda: CFG))
    body = c.get("/api/ideas/companies").json()
    assert body["state"] == "EMPTY" and "does not exist yet" in body["reason"]
    assert body["jobs"][0]["next_run_at"] == "2026-11-18T16:00+05:30" and body["jobs"][0]["does"]


def test_jump_risk_route_answers_the_empty_state_with_the_job(tmp_path):
    store = JumpRiskStore(tmp_path / "j.sqlite3", read_only=True)
    c = client(jrouter.build_router(lambda: store, now=lambda: NOW, status_of=status))
    body = c.get("/api/ideas/jump-risk").json()
    assert body["state"] == "EMPTY" and body["job"]["last_result"] == "done" and body["job"]["name"] == "Jump-risk job"


def test_the_ideas_app_mounts_both_reads():
    source = (companies_router.__file__.rsplit("companies_router.py", 1)[0] + "api.py")
    text = open(source, encoding="utf-8").read()
    assert "build_jump_risk_router()" in text and "build_companies_router()" in text


def test_the_web_fixture_is_what_the_real_writers_and_reads_build_today(tmp_path):
    import json

    from ideas.tests import t3801_web_fixture as fx
    assert json.loads(fx.FIXTURE.read_text(encoding="utf-8")) == fx.build(tmp_path), \
        "rewrite it: python -m ideas.tests.t3801_web_fixture (the web tests must see the real shapes)"


def test_ideas_never_imports_the_filing_fetcher():
    """Review S5: ideas reads the company store and its settings only (fundamentals.view, fundamentals.config), never
    fundamentals.job / intake / news_stream (they carry the web client and the polite fetcher)."""
    import ast
    from pathlib import Path
    root = Path(companies_router.__file__).resolve().parent
    found = []
    for path in root.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            found += [f"{path.name}: {n}" for n in names if n.startswith("fundamentals") and n not in ("fundamentals.view", "fundamentals.config")]
    assert found == []
