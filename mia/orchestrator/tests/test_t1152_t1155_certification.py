"""T-1152 (owner approval next to a CERTIFIED cell), T-1155 (holdout keyed on sessions, cumulative trials) and the
Deflated Sharpe Ratio (report only). SIMULATED data only; nothing reaches Kite, nothing places orders."""
import json
import re
import sqlite3
from pathlib import Path

import pytest

from orchestrator.tests.test_backtest_gate import (BT, GATE, LAYER, LIBRARY, bundle, codes, trades, verdict)
from replay_lab.backtest import gate_store
from replay_lab.backtest.certify import approval_state, certify, trial_sharpe
from replay_lab.splits import load_validation
from strategy_lab.stats import deflated_sharpe, deflated_sharpe_from_returns, expected_max_sharpe

MIA = Path(__file__).resolve().parents[2]
KEY = ("INTRADAY_BREAKDOWN", "PE", "TREND_DOWN|NORMAL_VOL", LAYER)


# ── T-1152 ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_certified_without_owner_approval_holds_not_approved():
    held = verdict(bun=bundle(certification={"verdict": "CERTIFIED"}))
    assert held["verdict"] == "HOLD" and "NOT_APPROVED" in codes(held)
    ok = verdict(bun=bundle(certification={"verdict": "CERTIFIED", "approval_ref": "SIMULATED-OWNER-OK"}))
    assert ok["verdict"] == "ELIGIBLE" and ok["certification"]["approval_ref"] == "SIMULATED-OWNER-OK"


def _cert(store, version="v1", verdict_="CERTIFIED", repeat=False, stamp="2026-09-30T14:00:00+00:00"):
    store.record_certification({"family": KEY[0], "side": KEY[1], "market_regime": KEY[2], "layer": KEY[3],
                                "config_version": version, "verdict": verdict_, "evaluated_at": stamp,
                                "repeat": repeat, "dev": {}, "holdout": {"sessions_range": ["2026-07-01", "2026-07-31"]}})


def test_approval_is_manual_bound_to_the_version_and_never_overwritten(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    _cert(store)
    new = store.certification(*KEY, "v1")
    assert new["approval_ref"] is None and approval_state(new) == "CERTIFIED_NOT_APPROVED"
    with pytest.raises(ValueError):
        store.record_approval(*KEY, "v1", "   ")
    with pytest.raises(ValueError):
        store.record_approval(*KEY, "v2", "SIMULATED-OWNER-OK")      # another config version: nothing to approve
    store.record_approval(*KEY, "v1", "SIMULATED-OWNER-OK")
    assert approval_state(store.certification(*KEY, "v1")) == "APPROVED"
    with pytest.raises(ValueError):
        store.record_approval(*KEY, "v1", "SECOND")                  # never overwritten
    failed = gate_store.GateStore(tmp_path / "failed.sqlite3")
    failed.initialize()
    _cert(failed, verdict_="FAILED")
    with pytest.raises(ValueError):
        failed.record_approval(*KEY, "v1", "SIMULATED-OWNER-OK")


def test_older_cache_gains_nullable_columns_without_losing_rows(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE certifications (family TEXT NOT NULL, side TEXT NOT NULL, market_regime TEXT NOT "
                     "NULL, layer TEXT NOT NULL, config_version TEXT NOT NULL, dev_json TEXT, holdout_json TEXT, "
                     "verdict TEXT, evaluated_at TEXT NOT NULL, repeat INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO certifications VALUES (?, ?, ?, ?, 'v1', '{}', '{}', 'CERTIFIED', 't', 0)", KEY)
    store = gate_store.GateStore(path)
    store.initialize()
    row = store.certification(*KEY, "v1")
    assert row["verdict"] == "CERTIFIED" and row["approval_ref"] is None and row["holdout_sessions"] is None
    assert verdict(bun=bundle(certification=row))["code"] == "NOT_APPROVED"


def test_no_automatic_approval_path():
    """record_approval is called only by the manual ``certify approve`` command (and tests)."""
    callers = []
    for path in MIA.rglob("*.py"):
        if "tests" in path.parts or "node_modules" in path.parts:
            continue
        if re.search(r"\brecord_approval\(", path.read_text(encoding="utf-8", errors="ignore")):
            callers.append(path.relative_to(MIA).as_posix())
    assert sorted(callers) == ["replay_lab/backtest/certify.py", "replay_lab/backtest/gate_store.py"]
    text = (MIA / "replay_lab/backtest/certify.py").read_text(encoding="utf-8")
    assert text.count("record_approval(") == 1 and "def approve(" in text


# ── T-1155 ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_second_config_on_spent_holdout_sessions_is_refused_and_fresh_sessions_are_not(tmp_path):
    validation = load_validation()
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    rows = trades()
    recorded = lambda k: store.first_certification(*k)
    spent = lambda k, sessions: store.spent_holdout(*k, sessions)
    first = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", recorded, spent=spent)
    assert [r["verdict"] for r in first["records"]] == ["CERTIFIED"]
    assert first["records"][0]["holdout_sessions"]
    for record in first["records"]:
        store.record_certification(record)
    second = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v2", recorded, spent=spent)
    assert second["records"] == []
    assert [c["status"] for c in second["cells"] if c["family"] == KEY[0]] == ["REFUSED_SPENT_HOLDOUT"]
    # new data later: the holdout moves onto sessions never evaluated -> a new config may be evaluated on them only
    later = trades(sessions=400)
    fresh = certify(later, GATE, BT["gate_cache"], validation, LIBRARY, "v2", recorded, spent=spent)
    used = set(first["records"][0]["holdout_sessions"])
    cell = [c for c in fresh["cells"] if c["family"] == KEY[0]][0]
    assert cell["status"] in ("CERTIFIED", "FAILED", "REFUSED_SPENT_HOLDOUT"), cell
    for record in fresh["records"]:
        assert not used & set(record["holdout_sessions"]) and record["repeat"] is False


def test_legacy_row_without_sessions_spends_its_recorded_range(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    _cert(store)
    assert store.spent_holdout(*KEY, ["2026-06-30", "2026-07-01", "2026-07-31", "2026-08-03"]) == {
        "2026-07-01", "2026-07-31"}
    store.record_certification({"family": KEY[0], "side": KEY[1], "market_regime": KEY[2], "layer": KEY[3],
                                "config_version": "v0", "verdict": "FAILED", "evaluated_at": "t0", "dev": {},
                                "holdout": {}})
    assert store.spent_holdout(*KEY, ["2026-06-30"]) == {"2026-06-30"}   # no range recorded: fail closed


def test_cumulative_trial_count_accumulates_across_runs():
    validation = load_validation()
    rows = trades()
    one = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: None)
    two = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v2", lambda k: None,
                  prior_trials=one["trials"], prior_trial_sharpes=[0.1, 0.3])
    assert two["trials"] == one["trials"] + two["run_trials"] and two["prior_trials"] == one["trials"]
    assert [t["trial_number"] for t in two["trial_ledger"]][0] == one["trials"] + 1
    for record in two["records"]:
        assert record["dev"]["trials"] == two["trials"]
    dsr = [c for c in two["cells"] if c["family"] == KEY[0]][0]["development"]["deflated_sharpe"]
    assert dsr["state"] == "OK" and dsr["trials"] == two["trials"] and 0.0 <= dsr["dsr"] <= 1.0
    lone = [c for c in one["cells"] if c["family"] == KEY[0]][0]["development"]["deflated_sharpe"]
    assert lone["state"] == "UNAVAILABLE"            # one trial Sharpe: its variance cannot be estimated


# ── Deflated Sharpe Ratio ───────────────────────────────────────────────────────────────────────────────────

def test_dsr_reproduces_the_published_example():
    """Bailey & Lopez de Prado (2014), doi:10.3905/jpm.2014.40.5.094, numerical example: DSR 0.9004."""
    out = deflated_sharpe(2.5 / 250 ** 0.5, 1250, -3.0, 10.0, 100, 0.5 / 250)
    assert out["dsr"] == pytest.approx(0.9004, abs=1e-4)
    assert out["sr0"] * 250 ** 0.5 == pytest.approx(1.789, abs=2e-3)   # expected max SR, annualised


def test_dsr_hand_computed_fixture():
    # returns 1, -1, 2, 0, 3: mean 1, sample sd sqrt(2.5), m2 2, m3 0, m4 6.8 -> SR 0.632456, skew 0, kurtosis 1.7
    # one trial: SR0 = 0, z = 0.632456 * sqrt(4) / sqrt(1 + 0.7 / 4 * 0.4) = 1.264911 / 1.034408 = 1.222836
    out = deflated_sharpe_from_returns([1.0, -1.0, 2.0, 0.0, 3.0], 1, 1.0)
    assert out["sharpe"] == pytest.approx(0.6325, abs=1e-4) and out["skew"] == 0 and out["kurtosis"] == 1.7
    assert out["sr0"] == 0 and out["dsr"] == pytest.approx(0.8893, abs=1e-4)      # Phi(1.222836)
    # SR0 for N 10, V 1: 0.422784 * 1.281552 + 0.577216 * Z(1 - 1/(10e)) = 1.5745
    assert expected_max_sharpe(10, 1.0) == pytest.approx(1.5745, abs=1e-3)
    assert trial_sharpe({"t_stat": 3.0, "t_stat_sessions": 9}) == pytest.approx(1.0)
    assert trial_sharpe({"t_stat": None}) is None


# ── T-1262: probability of backtest overfitting (CSCV, report only) ────────────────────────────────────────────

def test_pbo_hand_computed_fixtures():
    from strategy_lab.stats import pbo_cscv
    months = ["2026-06", "2026-07", "2026-08", "2026-09"]
    # A wins every month: the in-sample best is A in all C(4, 2) = 6 splits and A ranks 2 of 2 out of sample
    # (w = 2/3, logit +0.69) -> PBO 0
    clean = pbo_cscv({"A": dict.fromkeys(months, 1.0), "B": dict.fromkeys(months, 0.0)}, 4)
    assert clean["state"] == "OK" and clean["splits"] == 6 and clean["pbo"] == 0.0
    # A made everything in one lucky month: whenever June is in-sample A is picked and is last out of sample; when
    # June is out of sample B is picked and A beats it -> every split's logit ln(1/2) < 0 -> PBO 1
    lucky = pbo_cscv({"A": dict(zip(months, [3.0, -1.0, -1.0, -1.0])), "B": dict.fromkeys(months, 0.0)}, 4)
    assert lucky["pbo"] == 1.0 and lucky["median_logit"] == pytest.approx(-0.6931, abs=1e-4)


def test_pbo_groups_blocks_and_leaves_out_incomplete_trials():
    from strategy_lab.stats import pbo_cscv
    months = ["2026-05", "2026-06", "2026-07", "2026-08", "2026-09"]
    matrix = {"A": dict.fromkeys(months, 1.0), "B": dict.fromkeys(months, 0.0), "C": {"2026-09": 5.0}}
    out = pbo_cscv(matrix, 4)
    # C lacks four of the five months: it is left out (never padded); 5 months are cut into 4 groups (2, 1, 1, 1)
    assert out["state"] == "OK" and out["left_out"] == 1 and out["trials"] == 2
    assert out["groups"] == 4 and out["blocks"] == 5 and out["pbo"] == 0.0
    assert pbo_cscv(matrix, 4, ["2026-09"])["state"] == "UNAVAILABLE"           # one block cannot be split
    assert pbo_cscv({"A": dict.fromkeys(months, 1.0)}, 4)["state"] == "UNAVAILABLE"   # one trial


def test_certification_output_carries_pbo_and_month_rows():
    validation = load_validation()
    assert int(validation["backtest_gate"]["pbo_max_groups"]) % 2 == 0
    rows = trades()
    one = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v1", lambda k: None)
    scored = [t for t in one["trial_ledger"] if t["month_r"]]
    assert scored, "a trial that reached development scoring records its per-month session R"
    lo, hi = one["development"]["from"], one["development"]["to"]
    dev_months = sorted({t["session"][:7] for t in rows if lo <= t["session"] <= hi})
    assert all(sorted(t["month_r"]) == dev_months for t in scored)
    full = scored[0]["month_r"]
    prior = [dict(full), {m: v + 1.0 for m, v in full.items()}, {dev_months[0]: 9.0}]   # the last one is incomplete
    two = certify(rows, GATE, BT["gate_cache"], validation, LIBRARY, "v2", lambda k: None, prior_trial_months=prior)
    pbo = two["pbo"]
    assert pbo["note"] == "report only: never a gate" and pbo["blocks"] == len(dev_months)
    assert pbo["trials"] == 2 + len(scored) and pbo["left_out"] == 1
    assert (pbo["state"] == "OK") == (len(dev_months) >= 2)