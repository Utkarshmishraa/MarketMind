"""T-830 paper ledger scoring and API: Wilson intervals, INSUFFICIENT SAMPLE at the existing minimum, cells never
pooled, PAPER / SIMULATED labels, read-only GETs. SIMULATED fixtures only. Before T-830 neither existed."""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_observability import sqlite_pool
from orchestrator import paper_ledger as pl
from orchestrator import paper_scores as ps
from orchestrator.paper_ledger_router import build_router
from orchestrator.tests.test_paper_ledger import session
from orchestrator.tests.test_t236_session_outcomes import DAY
from replay_lab.baseline import wilson_interval

CFG = {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 500, "bootstrap_seed": 293}


def row(i, outcome, net_r, family="F", version="v@1", verdict="HOLD", sess="2026-10-16", provenance="LIVE"):
    return {"idea_id": f"{family}{version}{verdict}{i}", "session": sess, "provenance": provenance, "family": family,
            "rule_version": version, "gate_verdict": verdict, "outcome": outcome, "status": "CLOSED",
            "card_entry": 10.0, "stop": 8.0, "target_1": 13.0, "risk_points": 2.0, "gross_r": net_r + 0.1,
            "net_r": net_r, "entry_fill_basis": "FALLBACK", "exit_fill_basis": "CANDLE"}


def sample(hits, losses, **kw):
    return ([row(i, "T1_BEFORE_STOP", 1.4, **kw) for i in range(hits)]
            + [row(100 + i, "STOP_FIRST", -1.1, **kw) for i in range(losses)])


def test_t830_wilson_interval_known_values():
    # Wilson score interval, 95 % (z = 1.959964): textbook values (e.g. Newcombe 1998, Table I)
    assert wilson_interval(0, 10) == [0.0, 0.2775]
    assert wilson_interval(5, 10) == [0.2366, 0.7634]
    assert wilson_interval(10, 10) == [0.7225, 1.0]
    assert wilson_interval(81, 263) == [0.2553, 0.3662]
    block = ps.score_cell(sample(18, 12), CFG)
    assert block["status"] == "OK" and block["n"] == 30 and block["hits"] == 18
    assert block["hit_rate"] == 0.6 and block["hit_rate_ci"] == wilson_interval(18, 30)


def test_t830_expectancy_in_r_after_costs_and_break_even():
    block = ps.score_cell(sample(18, 12), CFG)
    assert block["expectancy_r"]["mean"] == round((18 * 1.4 - 12 * 1.1) / 30, 4) and block["expectancy_r"]["ci"]
    assert block["reward_risk_median"] == 1.5 and block["no_skill_rate"] == 0.4
    assert block["break_even_after_costs"] == round(1.1 / 2.5, 4)    # (1 + c) / (1 + rr), c = 0.1 R
    assert block["worst_day_r"] == {"session": "2026-10-16", "net_r": round(18 * 1.4 - 12 * 1.1, 4)}


def test_t830_insufficient_sample_below_the_existing_minimum():
    assert ps._settings()["min_n"] == 30            # validation.yaml reporting.min_n: the existing rule, not a new one
    block = ps.score_cell(sample(20, 9), CFG)
    assert block["status"] == ps.INSUFFICIENT and block["n"] == 29 and block["hits"] == 20
    assert block["hit_rate"] is None and block["hit_rate_ci"] is None and block["expectancy_r"]["mean"] is None
    assert "INSUFFICIENT SAMPLE" in block["note"]


def test_t830_cells_never_pool_versions_or_verdicts_and_exclude_non_live():
    rows = (sample(3, 2) + sample(1, 1, version="v@2") + sample(2, 0, verdict="ELIGIBLE")
            + sample(5, 0, provenance="REPLAY", family="R"))
    out = ps.score(rows, CFG)
    keys = {(c["family"], c["rule_version"], c["gate_verdict"]): c["n"] for c in out["cells"]}
    assert keys == {("F", "v@1", "HOLD"): 5, ("F", "v@2", "HOLD"): 2, ("F", "v@1", "ELIGIBLE"): 2}
    assert out["excluded_non_live"] == {"REPLAY": 5} and out["live_rows"] == 9
    assert out["min_n_source"] == "config/validation.yaml reporting.min_n" and "Holm" in out["multiple_comparisons"]


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    for part in (path, Path(f"{path}-wal")):
        if part.exists():
            digest.update(part.read_bytes())
    return digest.hexdigest()


def client(ledger) -> TestClient:
    app = FastAPI()
    app.include_router(build_router("unused.sqlite3", ledger))
    return TestClient(app)


def test_t830_api_contract_and_gets_never_write(tmp_path):
    from replay_lab.outcomes import load_costs
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    pl.run(session(tmp_path), ledger, DAY, load_costs(), tape_roots=[])
    sqlite_pool.close_all()                       # checkpoint the writer's WAL so the files are at rest
    before = _checksum(ledger.database_path)
    api = client(ledger)
    scores = api.get("/api/orchestrator/paper-ledger")
    rows = api.get(f"/api/orchestrator/paper-ledger/sessions/{DAY.isoformat()}")
    other = api.get("/api/orchestrator/paper-ledger/sessions/2026-10-07")
    assert scores.status_code == rows.status_code == other.status_code == 200
    body = scores.json()
    assert body["label"] == "PAPER / SIMULATED" and body["simulated"] is True and body["decision_support_only"] is True
    assert body["status"] == "OK" and body["sessions"] == [DAY.isoformat()] and "never places" in body["orders"]
    cell = next(c for c in body["cells"] if c["family"] == "OTHER_FAM")
    assert cell["status"] == ps.INSUFFICIENT and cell["hit_rate"] is None and cell["n"] == 1
    assert {"family", "rule_version", "gate_verdict", "split", "n", "min_n", "hit_rate_ci", "expectancy_r"} <= set(cell)
    items = rows.json()["items"]
    assert rows.json()["label"] == "PAPER / SIMULATED" and len(items) == 3
    assert all(i["basis"] == "PAPER" and isinstance(i["targets"], list) for i in items)
    assert other.json()["status"] == "UNAVAILABLE" and other.json()["items"] == []
    assert api.get("/api/orchestrator/paper-ledger/sessions/not-a-date").status_code == 422
    sqlite_pool.close_all()
    assert _checksum(ledger.database_path) == before            # GETs changed nothing


def test_t830_no_ledger_yet_is_unavailable_and_nothing_is_created(tmp_path):
    ledger = pl.PaperLedger(tmp_path / "absent" / "ledger.sqlite3")
    api = client(ledger)
    for url in ("/api/orchestrator/paper-ledger", "/api/orchestrator/paper-ledger/sessions/2026-10-16"):
        body = api.get(url).json()
        assert body["status"] == "UNAVAILABLE" and body["label"] == "PAPER / SIMULATED"
    assert not ledger.database_path.exists()


def test_t830_router_is_get_only():
    methods = {m for r in build_router("unused.sqlite3").routes for m in getattr(r, "methods", set())}
    assert methods <= {"GET", "HEAD"}
