"""Owner 12 Nov 2026: GET /api/ideas/paper-scorecard serves the nightly session scorecard (backtest.research.scorecard)
to Backtest > Paper, trimmed to the compact table, never recomputed. Fixture files, no store; SIMULATED / PAPER figures.
Fails on the code before: no such read existed."""
from __future__ import annotations

import json

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from ideas.ideas.router import scorecard_view as sv

BLOCK = {"alerts": 3, "t1": 1, "stopped": 1, "time_positive": 0, "time_negative": 0, "open": 1, "unknown": 0,
         "paper_net": -10.0, "base": {"net": -80.0, "judged": 2, "win": 0.5}, "stress": {"net": -300.0}}


def write(folder, day, alerts=3):
    folder.mkdir(parents=True, exist_ok=True)
    body = {"session": day, "label": "SIMULATED / PAPER", "decision_support": "MarketMind places no order.",
            "totals": {**BLOCK, "alerts": alerts}, "splits": {"regime": {"uptrend": BLOCK}}, "rows": [{"big": "x"}]}
    (folder / f"{day}.json").write_text(json.dumps(body))


def test_the_newest_card_trimmed_without_rows(tmp_path):
    write(tmp_path, "2026-11-10", 5)
    write(tmp_path, "2026-11-11", 3)
    got = sv.read(tmp_path, None)
    assert got["status"] == "OK" and got["session"] == "2026-11-11" and got["totals"]["alerts"] == 3
    assert "rows" not in got and got["splits"]["regime"]["uptrend"]["stress"] == {"net": -300.0}
    assert got["sessions"] == ["2026-11-10", "2026-11-11"]
    assert sv.read(tmp_path, "2026-11-10")["totals"]["alerts"] == 5


def test_no_folder_or_no_file_says_so(tmp_path):
    assert sv.read(None, None)["status"] == "UNAVAILABLE"
    assert sv.read(tmp_path / "none", None)["status"] == "EMPTY"


def test_the_route_reads_the_configured_folder_and_refuses_a_bad_date(tmp_path, monkeypatch):
    write(tmp_path, "2026-11-11")
    monkeypatch.setenv(sv.SCORECARD_ENV, str(tmp_path))
    router = APIRouter()
    sv.register(router, None)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/api/ideas/paper-scorecard").json()["session"] == "2026-11-11"
    assert client.get("/api/ideas/paper-scorecard", params={"session": "11-11"}).status_code == 422
