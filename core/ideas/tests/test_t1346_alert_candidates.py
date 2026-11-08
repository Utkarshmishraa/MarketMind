"""T-1346 phase 2 alert review loop: the pre-registered candidate grid, the append-only evaluations the owner decides
on, and the guard that no tuning path writes core/config. REPLAY / SIMULATED data only; nothing reaches Kite, no order."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from ideas import alert_candidates as ac
from ideas.paper_ledger import PaperLedger
from backtest.splits import load_validation

MIA = Path(__file__).resolve().parents[2]
VALIDATION = load_validation()


def stored_row(forward=None) -> dict:
    """One OPEN evaluation as the nightly search stored it (a holdout PASS on the minimum holdout sample)."""
    result = {"label": ac.LABEL, "candidate_id": "LEVELS_OUT_OF_SCALE:stop_atr=0.3", "status": ac.PASS}
    if forward:
        result["forward"] = forward
    return {"evaluation_id": "LEVELS_OUT_OF_SCALE:stop_atr=0.3@2026-11-01T02:00:00+05:30",
            "candidate_id": "LEVELS_OUT_OF_SCALE:stop_atr=0.3", "tag": "LEVELS_OUT_OF_SCALE", "param": "stop_atr",
            "value_json": json.dumps(0.3), "evaluated_at": "2026-11-01T02:00:00+05:30", "params_version": "simulated-v1",
            "verdict": ac.PASS, "open": 1, "holdout_sessions": json.dumps(["2026-10-30"]),
            "holdout_trades": int(VALIDATION["minimum_sample"]["holdout_trades"]), "result_json": json.dumps(result)}


def test_grid_changes_one_parameter_and_only_tunable_tags(tmp_path):
    rows = ac.grid({"grid": {"LEVELS_OUT_OF_SCALE": {"stop_atr": [0.36, 0.30]},
                             "WICK_ACTIVATION": {"activation_filters.close_beyond_range_bars": [1]}}})
    assert [r["candidate_id"] for r in rows] == ["LEVELS_OUT_OF_SCALE:stop_atr=0.36", "LEVELS_OUT_OF_SCALE:stop_atr=0.3",
                                                 "WICK_ACTIVATION:activation_filters.close_beyond_range_bars=1"]
    assert rows[2]["overrides"] == {"staged": {"activation_filters": {"close_beyond_range_bars": 1}}}
    committed = ac.load_settings()
    assert committed["grid"] and int(committed["max_open_per_tag"]) == 3
    bad = tmp_path / "alert_review.yaml"
    bad.write_text("candidates: {holm_alpha: 0.05, max_open_per_tag: 3, grid: {REPEAT_ALERT: {x: [1]}}}\n",
                   encoding="utf-8")
    with pytest.raises(ValueError):
        ac.load_settings(bad)          # a DEFECT tag is fixed by ticket, never tuned


def test_evaluations_are_append_only(tmp_path):
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    ac.CandidateStore(ledger).append([stored_row()])
    with ledger.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE alert_candidate_evaluations SET open = 0")
    with ledger.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM alert_candidate_evaluations")


def _config_hashes():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((MIA / "config").glob("*.y*ml"))}


def test_no_tuning_path_writes_mia_config(tmp_path):
    before = _config_hashes()
    ac.CandidateStore(PaperLedger(tmp_path / "x-paper-ledger.sqlite3")).append([stored_row()])
    assert _config_hashes() == before
    for name in ("alert_candidates.py", "tuning_decisions.py", "alert_review_router.py"):
        path = MIA / "ideas" / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for banned in ("write_text(", "safe_dump(", "yaml.dump(", "open(CONFIG", '"w")', "'w')"):
            assert banned not in text, f"{name} must never write config ({banned})"


# ── owner decisions (append-only, APPROVE refused below the evidence bar) ──────────────────────────────────────

def _open_candidate(tmp_path, forward=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ledger = PaperLedger(tmp_path / "o-paper-ledger.sqlite3")
    row = stored_row(forward)
    ac.CandidateStore(ledger).append([row])
    return ledger, row["evaluation_id"]


def test_decisions_are_append_only_and_approve_needs_the_forward_track(tmp_path):
    from ideas import tuning_decisions as td
    db = tmp_path / "o.sqlite3"
    ledger, eid = _open_candidate(tmp_path)
    view = td.candidates_view(db, ledger, VALIDATION)
    assert not td.path_of(db).exists()                                  # a GET never creates the decisions file
    (card,) = view["candidates"]
    assert card["approve_allowed"] is False and card["approve_blocked_reason"].startswith("FORWARD_TRACK_MISSING")
    with pytest.raises(td.DecisionError) as refused:
        td.decide(db, ledger, {"evaluation_id": eid, "decision": "APPROVE", "reason": "looks good"}, VALIDATION)
    assert refused.value.status == 409 and "FORWARD_TRACK_MISSING" in refused.value.problem
    for bad, status in (({"evaluation_id": eid, "decision": "REJECT", "reason": " "}, 422),
                        ({"evaluation_id": "nope", "decision": "REJECT", "reason": "x"}, 404)):
        with pytest.raises(td.DecisionError) as err:
            td.decide(db, ledger, bad, VALIDATION)
        assert err.value.status == status
    saved = td.decide(db, ledger, {"evaluation_id": eid, "decision": "reject", "reason": "too few days"}, VALIDATION)
    assert saved["decision"] == "REJECT" and td.decided_ids(db) == {eid}
    with pytest.raises(td.DecisionError) as again:
        td.decide(db, ledger, {"evaluation_id": eid, "decision": "REJECT", "reason": "x"}, VALIDATION)
    assert again.value.status == 409
    assert td.candidates_view(db, ledger, VALIDATION)["candidates"] == []
    with sqlite3.connect(td.path_of(db)) as conn:
        for sql in ("UPDATE tuning_decisions SET reason = 'x'", "DELETE FROM tuning_decisions"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)


def test_approve_is_recorded_only_with_enough_forward_evidence(tmp_path):
    from ideas import tuning_decisions as td
    minimum = VALIDATION["minimum_sample"]
    thin, eid = _open_candidate(tmp_path, forward={"sessions": 3, "trades": 12})
    assert td.approve_block(ac.CandidateStore(thin).open_rows()[0], VALIDATION).startswith(
        "BELOW_MINIMUM_SAMPLE")
    ledger, eid = _open_candidate(tmp_path / "b", forward={"sessions": int(minimum["sessions"]),
                                                           "trades": int(minimum["holdout_trades"])})
    saved = td.decide(tmp_path / "o.sqlite3", ledger, {"evaluation_id": eid, "decision": "APPROVE",
                                                       "reason": "beats current rules on forward paper"}, VALIDATION)
    assert saved["decision"] == "APPROVE"


def test_decision_route_is_behind_the_service_token(tmp_path):
    from shared.observability.service_token import HEADER
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    from starlette.testclient import TestClient
    client = TestClient(create_app(make_settings(tmp_path / "o.sqlite3")), raise_server_exceptions=False)
    assert client.get("/api/ideas/alert-review/candidates").json()["candidates"] == []
    body = {"evaluation_id": "nope", "decision": "REJECT", "reason": "x"}
    assert client.post("/api/ideas/alert-review/decisions", json=body).status_code == 404   # through the guard
    client.headers.pop(HEADER, None)
    assert client.post("/api/ideas/alert-review/decisions", json=body).status_code == 401
