"""T-1346 phase 2 alert review loop: the nightly candidate search (holdout once, Holm, cap per tag, trial ledger) and
the guard that no tuning path writes mia/config. REPLAY / SIMULATED data only; nothing reaches Kite, no order."""
import hashlib
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from orchestrator import alert_candidates as ac
from orchestrator.paper_ledger import PaperLedger
from replay_lab.splits import load_validation

MIA = Path(__file__).resolve().parents[2]
VALIDATION = load_validation()
SETTINGS = {"max_open_per_tag": 3, "holm_alpha": 0.05, "bootstrap_samples": 500, "grid": {}}
BASE = {"config_version": "simulated-v1", "staged": {"stop_atr": 0.44, "activation_filters": {"underlying_confirm": False}}}


def sessions(n=60):
    out, day = [], date(2026, 10, 5)     # after validation.yaml calibration_sessions (never holdout)
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


SESSIONS = sessions()


def fake_ledger(gain_of):
    """ledger_of(params): 30 trades per session; ``gain_of(staged params)`` rupees added to every trade."""
    calls = []

    def ledger_of(params):
        calls.append(params)
        gain = gain_of(params["staged"])
        return [{"session": s, "entry_at": f"{s}T10:{k:02d}:00", "net_rupees": (500.0 if k % 2 else -400.0) + gain}
                for s in SESSIONS for k in range(30)]
    ledger_of.calls = calls
    return ledger_of


def candidate(tag, param, value):
    return ac.grid({"grid": {tag: {param: [value]}}})[0]


def by_stop(staged):
    return {0.30: 100.0, 0.36: -100.0}.get(staged["stop_atr"], 0.0)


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


def test_winner_scored_once_on_the_holdout_and_refused_after_that(tmp_path):
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    cands = [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.30), candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.36)]
    store = ac.CandidateStore(ledger)
    first = ac.search(SESSIONS, fake_ledger(by_stop), BASE, cands, VALIDATION, SETTINGS, store.spent)
    status = {c["candidate_id"]: c["status"] for c in first["cells"]}
    assert status == {"LEVELS_OUT_OF_SCALE:stop_atr=0.3": ac.PASS, "LEVELS_OUT_OF_SCALE:stop_atr=0.36": ac.DEV_FAIL}
    (ev,) = first["evaluations"]
    assert ev["open"] == 1 and json.loads(ev["holdout_sessions"]) == SESSIONS[-len(json.loads(ev["holdout_sessions"])):]
    assert {t["scope"] for t in first["trials"]} == {"ALERT_REVIEW"} and len(first["trials"]) == 2
    store.append(first["evaluations"])
    again = ac.search(SESSIONS, fake_ledger(by_stop), BASE, cands, VALIDATION, SETTINGS, store.spent)
    assert again["evaluations"] == []
    assert {c["candidate_id"]: c["status"] for c in again["cells"]}["LEVELS_OUT_OF_SCALE:stop_atr=0.3"] == \
        ac.REFUSED_SPENT
    assert [r["evaluation_id"] for r in store.open_rows()] == [ev["evaluation_id"]]
    assert store.open_rows({ev["evaluation_id"]}) == []          # decided candidates leave the open list


def test_development_loser_never_looks_at_the_holdout():
    out = ac.search(SESSIONS, fake_ledger(lambda s: -100.0 if s["stop_atr"] == 0.36 else 0.0), BASE,
                    [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.36)], VALIDATION, SETTINGS,
                    lambda *_: pytest.fail("a development loser must not ask for holdout sessions"))
    assert out["evaluations"] == [] and out["cells"][0]["status"] == ac.DEV_FAIL and "holdout" not in out["cells"][0]


def test_holm_across_the_night_and_too_few_holdout_trades_spend_nothing():
    noisy = fake_ledger(lambda s: 0.0)
    out = ac.search(SESSIONS, noisy, BASE, [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.30)], VALIDATION, SETTINGS,
                    lambda *_: set())
    assert out["cells"][0]["status"] == ac.DEV_FAIL                     # no gain: not significant, dropped silently
    small = dict(VALIDATION, minimum_sample={**VALIDATION["minimum_sample"], "holdout_trades": 10_000})
    pending = ac.search(SESSIONS, fake_ledger(by_stop), BASE, [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.30)],
                        small, SETTINGS, lambda *_: set())
    assert pending["evaluations"] == [] and pending["cells"][0]["status"] == ac.PENDING


def test_at_most_three_open_candidates_per_tag():
    cands = [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", v) for v in (0.30, 0.31, 0.32, 0.33)]
    out = ac.search(SESSIONS, fake_ledger(lambda s: 100.0 if s["stop_atr"] < 0.34 else 0.0), BASE, cands,
                    VALIDATION, SETTINGS, lambda *_: set())
    assert sorted(c["status"] for c in out["cells"]) == [ac.DROPPED_CAP, ac.PASS, ac.PASS, ac.PASS]
    assert sum(e["open"] for e in out["evaluations"]) == 3
    capped = ac.search(SESSIONS, fake_ledger(lambda s: 100.0 if s["stop_atr"] < 0.34 else 0.0), BASE, cands[:1], VALIDATION, SETTINGS,
                       lambda *_: set(), open_counts={"LEVELS_OUT_OF_SCALE": 3})
    assert capped["cells"][0]["status"] == ac.DROPPED_CAP


def test_evaluations_are_append_only(tmp_path):
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    out = ac.search(SESSIONS, fake_ledger(by_stop), BASE, [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.30)],
                    VALIDATION, SETTINGS, lambda *_: set())
    ac.CandidateStore(ledger).append(out["evaluations"])
    with ledger.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE alert_candidate_evaluations SET open = 0")
    with ledger.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM alert_candidate_evaluations")


def _config_hashes():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((MIA / "config").rglob("*")) if p.is_file()}


def test_no_tuning_path_writes_mia_config(tmp_path):
    before = _config_hashes()
    ledger = PaperLedger(tmp_path / "x-paper-ledger.sqlite3")
    settings = {**SETTINGS, "grid": {"LEVELS_OUT_OF_SCALE": {"stop_atr": [0.30, 0.36]}}}
    out = ac.run(ledger, SESSIONS, fake_ledger(by_stop), BASE, settings, VALIDATION, tmp_path / "trials.jsonl")
    assert [c["status"] for c in out["cells"]].count(ac.PASS) == 1
    assert len((tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert _config_hashes() == before
    for name in ("alert_candidates.py", "tuning_decisions.py", "alert_review_router.py"):
        path = MIA / "orchestrator" / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for banned in ("write_text(", "safe_dump(", "yaml.dump(", "open(CONFIG", '"w")', "'w')"):
            assert banned not in text, f"{name} must never write config ({banned})"


# ── owner decisions (append-only, APPROVE refused below the evidence bar) ──────────────────────────────────────

def _open_candidate(tmp_path, forward=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ledger = PaperLedger(tmp_path / "o-paper-ledger.sqlite3")
    out = ac.search(SESSIONS, fake_ledger(by_stop), BASE, [candidate("LEVELS_OUT_OF_SCALE", "stop_atr", 0.30)],
                    VALIDATION, SETTINGS, lambda *_: set())
    rows = out["evaluations"]
    if forward:
        rows = [dict(r, result_json=json.dumps({**json.loads(r["result_json"]), "forward": forward})) for r in rows]
    ac.CandidateStore(ledger).append(rows)
    return ledger, rows[0]["evaluation_id"]


def test_decisions_are_append_only_and_approve_needs_the_forward_track(tmp_path):
    from orchestrator import tuning_decisions as td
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
    from orchestrator import tuning_decisions as td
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
    from market_observability.service_token import HEADER
    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    from starlette.testclient import TestClient
    client = TestClient(create_app(make_settings(tmp_path / "o.sqlite3")), raise_server_exceptions=False)
    assert client.get("/api/orchestrator/alert-review/candidates").json()["candidates"] == []
    body = {"evaluation_id": "nope", "decision": "REJECT", "reason": "x"}
    assert client.post("/api/orchestrator/alert-review/decisions", json=body).status_code == 404   # through the guard
    client.headers.pop(HEADER, None)
    assert client.post("/api/orchestrator/alert-review/decisions", json=body).status_code == 401
