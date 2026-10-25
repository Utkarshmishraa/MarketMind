"""T-1263 / T-368 / T-1153 (owner approved 25 Oct 2026): an approval is bound to one evidence manifest (code, settings,
dataset, cost model); a manifest that no longer matches HOLDs; owner-only withdraw / suspend / resume / rollback, each
with a reason; bounded experiments record every attempted trial. Old behaviour: an approval was a bare reference, so a
changed cost model or edited evidence kept it ELIGIBLE, and nothing could withdraw or suspend it. SIMULATED data only."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from orchestrator.tests.test_backtest_gate import bundle, codes, verdict
from replay_lab.backtest import gate_store, manifest

MIA = Path(__file__).resolve().parents[2]
KEY = ("INTRADAY_BREAKDOWN", "PE", "ALL", "REAL_OPTION")
PARTS = {"code": "c1", "settings": "s1", "cost_model": "k1"}
T0 = datetime(2026, 10, 1, 10, 0, tzinfo=timezone.utc)


def _store(tmp_path, versions=("v1",)):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    for i, v in enumerate(versions):
        store.record_certification({"family": KEY[0], "side": KEY[1], "market_regime": KEY[2], "layer": KEY[3],
                                    "config_version": v, "verdict": "CERTIFIED", "evaluated_at": f"2026-09-3{i}T14:00",
                                    "dev": {"n": 40 + i}, "holdout": {"sessions_range": ["2026-07-01", "2026-07-31"]}})
    return store


def _approved(tmp_path):
    store = _store(tmp_path)
    store.record_approval(*KEY, "v1", "SIMULATED-OWNER-OK", now=T0, now_parts=PARTS)
    return store, store.certification(*KEY, "v1")


def test_a_matching_digest_behaves_exactly_as_today(tmp_path):
    _, cert = _approved(tmp_path)
    assert cert["manifest_digest"] and json.loads(cert["manifest_json"])["parts"]["dataset"]
    legacy = {k: v for k, v in cert.items() if k not in ("manifest_json", "manifest_digest")}
    bound = verdict(bun=bundle(certification=cert, manifest_now=PARTS))
    before = verdict(bun=bundle(certification=legacy))
    assert bound["verdict"] == "ELIGIBLE"
    assert bound == before


@pytest.mark.parametrize("part", ["code", "settings", "cost_model"])
def test_a_changed_part_holds_manifest_mismatch(tmp_path, part):
    _, cert = _approved(tmp_path)
    held = verdict(bun=bundle(certification=cert, manifest_now={**PARTS, part: "changed"}))
    assert held["verdict"] == "HOLD" and "MANIFEST_MISMATCH" in codes(held)
    assert part in next(r["detail"] for r in held["reasons"] if r["code"] == "MANIFEST_MISMATCH")


def test_edited_evidence_or_a_missing_fingerprint_holds(tmp_path):
    _, cert = _approved(tmp_path)
    edited = {**cert, "dev_json": json.dumps({"n": 400})}
    assert "MANIFEST_MISMATCH" in codes(verdict(bun=bundle(certification=edited, manifest_now=PARTS)))
    assert "MANIFEST_MISMATCH" in codes(verdict(bun=bundle(certification=cert)))           # fail closed
    tampered = {**cert, "manifest_digest": "0" * 16}
    assert "MANIFEST_MISMATCH" in codes(verdict(bun=bundle(certification=tampered, manifest_now=PARTS)))


def test_the_manifest_digest_is_deterministic(tmp_path):
    _, cert = _approved(tmp_path)
    assert manifest.build(cert, PARTS) == manifest.build(dict(cert), dict(PARTS))
    assert manifest.build(cert, PARTS)["digest"] == cert["manifest_digest"]


def test_owner_actions_need_a_reason_and_hold_until_resumed(tmp_path):
    store, cert = _approved(tmp_path)
    with pytest.raises(ValueError):
        store.record_approval_action(*KEY, "SUSPEND", "  ")
    with pytest.raises(ValueError):
        store.record_approval_action(*KEY, "APPROVE", "sneaky")
    store.record_approval_action(*KEY, "SUSPEND", "SIMULATED: check the roll week", now=T0 + timedelta(days=1))
    held = verdict(bun=bundle(certification=cert, manifest_now=PARTS, approval_action=store.latest_approval_action(*KEY)))
    assert "SUSPENDED" in codes(held)
    store.record_approval_action(*KEY, "RESUME", "SIMULATED: checked", now=T0 + timedelta(days=2))
    ok = verdict(bun=bundle(certification=cert, manifest_now=PARTS, approval_action=store.latest_approval_action(*KEY)))
    assert ok["verdict"] == "ELIGIBLE"
    store.record_approval_action(*KEY, "WITHDRAW", "SIMULATED: edge gone", now=T0 + timedelta(days=3))
    assert "WITHDRAWN" in codes(verdict(bun=bundle(certification=cert, manifest_now=PARTS,
                                                   approval_action=store.latest_approval_action(*KEY))))
    with pytest.raises(Exception):
        with store.connect() as conn:
            conn.execute("DELETE FROM approval_actions")                    # append-only


def test_rollback_needs_an_earlier_approval_and_only_that_one_is_eligible(tmp_path):
    store = _store(tmp_path, versions=("v1", "v2"))
    store.record_approval(*KEY, "v1", "SIMULATED-OK-1", now=T0, now_parts=PARTS)
    with pytest.raises(ValueError):
        store.record_approval_action(*KEY, "ROLLBACK", "no earlier one", target_digest="x")
    store.record_approval(*KEY, "v2", "SIMULATED-OK-2", now=T0 + timedelta(days=1), now_parts={**PARTS, "code": "c2"})
    old, new = store.certification(*KEY, "v1"), store.certification(*KEY, "v2")
    with pytest.raises(ValueError):
        store.record_approval_action(*KEY, "ROLLBACK", "SIMULATED", target_digest=new["manifest_digest"])
    store.record_approval_action(*KEY, "ROLLBACK", "SIMULATED: v2 worse", now=T0 + timedelta(days=2),
                                 target_digest=old["manifest_digest"])
    action = store.latest_approval_action(*KEY)
    assert "ROLLED_BACK" in codes(verdict(bun=bundle(certification=new, manifest_now={**PARTS, "code": "c2"},
                                                     approval_action=action)))
    assert verdict(bun=bundle(certification=old, manifest_now=PARTS, approval_action=action))["verdict"] == "ELIGIBLE"


def test_actions_are_manual_only():
    """record_approval_action is called only by the owner CLI replay_lab/backtest/approvals.py (and tests)."""
    callers = sorted(p.relative_to(MIA).as_posix() for p in MIA.rglob("*.py")
                     if "tests" not in p.parts and "node_modules" not in p.parts
                     and re.search(r"\.record_approval_action\(", p.read_text(encoding="utf-8", errors="ignore")))
    assert callers == ["replay_lab/backtest/approvals.py"]


# ── T-1153 bounded experiments ────────────────────────────────────────────────────────────────────────────────

def test_experiment_identity_bounds_and_every_trial_recorded(tmp_path):
    inputs = {"manifest": "abc", "dataset": "d1"}
    exp = manifest.experiment(inputs, {"stop_atr": [0.3, 0.6]}, seed=7)
    assert exp["experiment_id"] == manifest.experiment(dict(inputs), {"stop_atr": (0.3, 0.6)}, seed=7)["experiment_id"]
    assert exp["experiment_id"] != manifest.experiment(inputs, {"stop_atr": [0.3, 0.6]}, seed=8)["experiment_id"]
    for bad in ({"stop_atr": [0.6, 0.3]}, {"stop_atr": ["a", 1]}, {"stop_atr": [1]}):
        with pytest.raises(ValueError):
            manifest.experiment(inputs, bad, seed=7)
    with pytest.raises(ValueError):
        manifest.trial(exp, {"stop_atr": 0.9}, "DONE")                     # outside the bounds
    with pytest.raises(ValueError):
        manifest.trial(exp, {"stop_atr": 0.4}, "FAILED")                   # a failure needs its reason
    rows = [manifest.trial(exp, {"stop_atr": 0.4}, "DONE"),
            manifest.trial(exp, {"stop_atr": 0.5}, "FAILED", "SIMULATED: data gap"),
            manifest.trial(exp, {"stop_atr": 0.6}, "CANCELLED", "SIMULATED: stopped")]
    path = tmp_path / "trials.jsonl"
    assert manifest.record_trials(path, rows) == 3
    assert manifest.record_trials(path, rows) == 0                          # idempotent
    assert [json.loads(line)["status"] for line in path.read_text().splitlines()] == ["DONE", "FAILED", "CANCELLED"]
