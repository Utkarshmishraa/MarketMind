"""T-1245: the user-strategy routes of the Backtest page (RESEARCH / USER). Temp store, no live services."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.user_strategies_router import PREFIX, build_router
from strategy_lab.user_store import UserStrategyStore

SPEC = {"name": "RSI push", "instrument": "NIFTY 50", "direction": "PE", "timeframe": "15m",
        "entry_from": "09:45", "entry_until": "14:00", "exit_by": "15:00", "stop_atr": 1.5, "target_r": 2.0,
        "conditions": [{"kind": "compare_value", "left": {"indicator": "rsi", "length": 14}, "op": "crosses_below",
                        "value": 40}]}


@pytest.fixture
def api(tmp_path):
    store = UserStrategyStore(tmp_path / "u.sqlite3")
    app = FastAPI()
    app.include_router(build_router(store))
    return TestClient(app), store


def test_catalogue_is_dropdown_data_only(api):
    tc, _ = api
    cat = tc.get(PREFIX + "/catalogue").json()
    assert {"indicators", "comparators", "timeframes", "instruments", "directions", "stop_atr", "target_r"} <= set(cat)
    assert "RESEARCH" in cat["label"]


def test_save_versions_activate_and_results(api):
    tc, store = api
    first = tc.post(PREFIX, json={"spec": SPEC})
    assert first.status_code == 201
    sid = first.json()["strategy_id"]
    second = tc.post(PREFIX, json={"spec": {**SPEC, "target_r": 1.0}, "strategy_id": sid}).json()
    assert [v["version"] for v in second["versions"]] == [2, 1] and second["active"] is False
    assert tc.post(PREFIX + f"/{sid}/activate").json()["active"] is True
    assert tc.get(PREFIX).json()["active"] == 1
    assert tc.post(PREFIX + f"/{sid}/deactivate").json()["active"] is False
    store.record_run(sid, 2, second["latest"]["fingerprint"], "2026-10-21", "2026-10-21T21:00:00+00:00", "COMPLETE",
                     {"trades": 3, "mean_r": 0.25})
    runs = tc.get(PREFIX + "/results", params={"strategy_id": sid}).json()["runs"]
    assert runs[0]["split"] == "DEVELOPMENT" and runs[0]["result"]["mean_r"] == 0.25


def test_refusals_carry_every_problem(api):
    tc, _ = api
    bad = tc.post(PREFIX, json={"spec": {**SPEC, "stop_atr": 50, "direction": "LONG"}})
    assert bad.status_code == 422
    problems = bad.json()["detail"]["problems"]
    assert any("stop_atr" in p for p in problems) and any("CE or PE" in p for p in problems)
    assert tc.post(PREFIX, json={"spec": SPEC, "strategy_id": "usr_nope"}).status_code == 404
    assert tc.post(PREFIX + "/usr_nope/deactivate").status_code == 404


def test_sixth_activation_is_refused(api):
    tc, _ = api
    ids = [tc.post(PREFIX, json={"spec": {**SPEC, "name": f"s{i}"}}).json()["strategy_id"] for i in range(6)]
    for sid in ids[:5]:
        assert tc.post(PREFIX + f"/{sid}/activate").status_code == 200
    refused = tc.post(PREFIX + f"/{ids[5]}/activate")
    assert refused.status_code == 409 and "at most 5" in refused.json()["detail"]
