"""The edge table read route (owner 19 Nov 2026): read only, a missing or bad file is "no record" (never a grade), the lookup gives one row and its plain
sentence, the file is re-read only when it moved. A stand-in file under a temp data root; no network, no clock."""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import edge_record, edge_table_router as route
from shared.contracts import edge_table as et


def _row(level, family, side, grade, **kw):
    return {"id": f"{level}|{family}|{side}", "level": level, "family": family, "layer": "MODELLED", "side": side, "regime_key": kw.pop("regime_key", None),
            "unit_short": "of the risk", "decimals": 1, "n": 466, "win_pct": 52.4, "edge_pct": 16.8, "edge_pct_low": 7.8, "edge_pct_high": 26.6,
            "grade": grade, **kw}


TABLE = {"schema": et.SCHEMA, "generated_at": "2026-11-19T20:00:00+00:00", "label": et.LABEL, "design": {"reps": 1000}, "grade_counts": {"family|small edge": 1},
         "rows": [_row("family", "ORB60", "PE", et.SMALL_EDGE), _row("market_cell", "ORB60", "PE", et.SMALL_EDGE, regime_key="RANGE|NORMAL_VOL|ALIGNED", n=120),
                  _row("market_cell", "ORB60", "PE", et.NOT_TESTED, regime_key="TREND_UP|HIGH_VOL|ALIGNED", n=12),
                  _row("paper_family", "STAGED_BREAKOUT", "BUY", et.NO_EDGE, n=563, edge_pct=-2.9), _row("library_rule", "MY_RULE", "ALL", et.NO_EDGE)]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    edge_record._kept.clear()
    monkeypatch.delenv("MIA_BACKTEST_DATA_DIR", raising=False)
    monkeypatch.setenv("MM_BACKTEST_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(route.build_router())
    return TestClient(app), tmp_path


def _write(root, table):
    p = et.path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(table), encoding="utf-8")


def test_no_file_is_no_record_never_a_grade(client):
    c, _ = client
    body = c.get("/api/ideas/edge-table").json()
    assert body["state"] == "NO_RECORD" and body["rows"] == [] and "not been built" in body["reason"]
    one = c.get("/api/ideas/edge-table/lookup", params={"family": "ORB60", "side": "PE"}).json()
    assert one["state"] == "NO_RECORD" and one["row"] is None and one["sentence"] == et.NO_RECORD


def test_the_default_read_gives_the_family_and_paper_rows_and_a_level_narrows_it(client):
    c, root = client
    _write(root, TABLE)
    body = c.get("/api/ideas/edge-table").json()
    assert body["state"] == "OK" and {r["level"] for r in body["rows"]} == {"family", "paper_family"} and body["label"] == et.LABEL
    cells = c.get("/api/ideas/edge-table", params={"level": "market_cell"}).json()["rows"]
    assert len(cells) == 2
    assert [r["family"] for r in c.get("/api/ideas/edge-table", params={"family": "STAGED_BREAKOUT", "level": "paper_family"}).json()["rows"]] == ["STAGED_BREAKOUT"]
    assert c.get("/api/ideas/edge-table", params={"level": "bogus"}).status_code == 422


def test_the_lookup_gives_the_measured_market_cell_else_the_family_row_with_its_sentence(client):
    c, root = client
    _write(root, TABLE)
    cell = c.get("/api/ideas/edge-table/lookup", params={"family": "ORB60", "side": "PE", "regime_key": "RANGE|NORMAL_VOL|ALIGNED"}).json()
    assert cell["row"]["level"] == "market_cell" and cell["row"]["n"] == 120
    fam = c.get("/api/ideas/edge-table/lookup", params={"family": "ORB60", "side": "PE", "regime_key": "TREND_UP|HIGH_VOL|ALIGNED"}).json()
    assert fam["row"]["level"] == "family"   # a cell that is not tested is not preferred to the family record
    assert fam["sentence"].startswith("Our record for this setup: 466 trades, win 52 %, edge +16.8 % of the risk per trade (95 % range +7.8 to +26.6)")
    assert fam["sentence"].endswith("not a promise.")
    assert c.get("/api/ideas/edge-table/lookup", params={"family": "UNKNOWN"}).json()["state"] == "NO_RECORD"
    assert c.get("/api/ideas/edge-table/lookup").status_code == 422   # a family is required


def test_a_half_written_file_is_no_record_and_a_new_file_is_read_again(client):
    c, root = client
    _write(root, TABLE)
    assert c.get("/api/ideas/edge-table").json()["state"] == "OK"
    et.path(root).write_text("{half", encoding="utf-8")
    assert c.get("/api/ideas/edge-table").json()["state"] == "NO_RECORD"
    _write(root, {**TABLE, "generated_at": "2026-11-20T20:00:00+00:00"})
    assert c.get("/api/ideas/edge-table").json()["generated_at"] == "2026-11-20T20:00:00+00:00"


def test_the_route_reads_and_never_writes(client):
    c, root = client
    _write(root, TABLE)
    before = et.path(root).read_bytes()
    assert c.post("/api/ideas/edge-table", json={}).status_code == 405
    assert c.get("/api/ideas/edge-table").status_code == 200 and et.path(root).read_bytes() == before
