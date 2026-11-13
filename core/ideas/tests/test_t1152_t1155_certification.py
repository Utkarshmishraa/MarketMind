"""T-1152 (owner approval next to a CERTIFIED cell), T-1155 (holdout keyed on sessions, cumulative trials) and the
Deflated Sharpe Ratio (report only). SIMULATED data only; nothing reaches Kite, nothing places orders."""
import json
import re
import sqlite3
from pathlib import Path

import pytest

from ideas.tests.test_backtest_gate import (BT, GATE, LAYER, LIBRARY, bundle, codes, trades, verdict)
from backtest.core import gate_store
from backtest.core.certify import approval_state, certify, trial_sharpe
from backtest.splits import load_validation
from strategy_lab.stats import deflated_sharpe, deflated_sharpe_from_returns, expected_max_sharpe

MIA = Path(__file__).resolve().parents[2]
KEY = ("INTRADAY_BREAKDOWN", "PE", "ALL", LAYER)     # T-1584: one certification per family x side x layer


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
    # T-2873: and the owner go-live button's approve_cell (backtest/core/approvals.py), behind the owner-only route
    assert sorted(callers) == ["backtest/core/approvals.py", "backtest/core/certify.py", "backtest/core/gate_store.py"]
    text = (MIA / "backtest/core/certify.py").read_text(encoding="utf-8")
    assert text.count("record_approval(") == 1 and "def approve(" in text
    # T-2873: approve_cell is called only by the owner's go-live press (backtest.core.go_live), and that only by the
    # owner-only route; no job calls either
    users = sorted(p.relative_to(MIA).as_posix() for p in MIA.rglob("*.py")
                   if "tests" not in p.parts and "node_modules" not in p.parts
                   and re.search(r"\bapprove_cell\(", p.read_text(encoding="utf-8", errors="ignore")))
    assert users == ["backtest/core/approvals.py", "backtest/core/go_live.py"]
    assert "go_live.press(" in (MIA / "ideas/backtest_summary.py").read_text(encoding="utf-8")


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
    assert trial_sharpe(["2016-10-18", "2024-04-25"]) is None   # 13 Nov 2026: a date span here crashed the whole certify run


def test_every_stored_trial_row_keeps_development_a_summary_or_empty():
    """13 Nov 2026: 60 T-3229 study rows stored their date span under ``development``; certification reads that field as a
    summary and the night's certify job crashed. A span goes in ``development_span``."""
    from backtest import trial_ledger
    bad = [r.get("variant") for r in trial_ledger.read_rows(trial_ledger.STUDY_REGISTER)
           if r.get("development") is not None and not isinstance(r["development"], dict)]
    assert bad == []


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


# ── T-1584: one certification per family x side, market type as a sign-consistency check ─────────────────────

def _mixed(other: str, every: int = 4, wins: int = 7, limit: int | None = None) -> list[dict]:
    """trades() with every ``every``-th session (at most ``limit`` of them) moved to market type ``other``, where only
    ``wins`` of its 10 trades per session reach T1 (the rest stop out)."""
    rows = trades()
    sessions = sorted({t["session"] for t in rows})
    chosen = set(sessions[::every][:limit] if limit else sessions[::every])
    for t in rows:
        if t["session"] in chosen:
            win = int(t["entry_at"][14:16]) - 10 < wins
            trend, vol = other.split("|")
            t.update(market_regime=other, market_trend=trend, market_vol=vol, regime_key=f"{other}|ALIGNED",
                     outcome="T1_BEFORE_STOP" if win else "STOP_FIRST", net_rupees=900.0 if win else -600.0)
            # T-2421: the certification judges the managed exit; same figures
            t["managed_exit"] = {**t["managed_exit"], "outcome": t["outcome"], "net_rupees": t["net_rupees"]}
    return rows


def _cell(result):
    return [c for c in result["cells"] if c["family"] == KEY[0]][0]


def test_edge_only_in_one_market_type_fails_the_consistency_check():
    result = certify(_mixed("TREND_UP|NORMAL_VOL", wins=3), GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1",
                     lambda k: None)
    cell = _cell(result)
    assert result["records"] == [] and cell["status"] == "DEVELOPMENT_FAIL" and "holdout" not in cell
    assert cell["reasons"] and all(r.startswith("REGIME_NEGATIVE: TREND_UP|NORMAL_VOL") for r in cell["reasons"])
    assert cell["development"]["expectancy"] > 0      # the pooled cell alone would have passed: the check decides
    bad = [r for r in cell["development"]["regimes"] if r["significantly_negative"]]
    assert [r["market_regime"] for r in bad] == ["TREND_UP|NORMAL_VOL"]


def test_steady_edge_across_market_types_certifies_one_pooled_cell():
    result = certify(_mixed("TREND_UP|NORMAL_VOL", wins=8), GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1",
                     lambda k: None)
    assert [(r["market_regime"], r["verdict"]) for r in result["records"]] == [("ALL", "CERTIFIED")]
    regimes = {r["market_regime"]: r for r in _cell(result)["development"]["regimes"]}
    assert set(regimes) == {"TREND_DOWN|NORMAL_VOL", "TREND_UP|NORMAL_VOL"}
    assert not any(r["significantly_negative"] for r in regimes.values())


def test_rare_market_type_below_min_sessions_is_reported_not_tested():
    result = certify(_mixed("TREND_UP|HIGH_VOL", wins=0, limit=5), GATE, BT["gate_cache"], load_validation(), LIBRARY,
                     "v1", lambda k: None)
    rare = [r for r in _cell(result)["development"]["regimes"] if r["market_regime"] == "TREND_UP|HIGH_VOL"]
    assert rare and rare[0]["tested"] is False and rare[0]["significantly_negative"] is False
    assert [r["verdict"] for r in result["records"]] == ["CERTIFIED"]


def test_ineligible_market_type_trades_are_left_out_of_the_pooled_cell():
    result = certify(_mixed("RANGE|NORMAL_VOL", wins=0), GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1",
                     lambda k: None)
    assert {r["market_regime"] for r in _cell(result)["development"]["regimes"]} == {"TREND_DOWN|NORMAL_VOL"}
    only_ineligible = [dict(t, market_regime="RANGE|NORMAL_VOL", regime_key="RANGE|NORMAL_VOL|ALIGNED")
                       for t in trades()]
    out = certify(only_ineligible, GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1", lambda k: None)
    assert out["records"] == [] and _cell(out)["status"] == "REGIME_INELIGIBLE"


def test_consistency_check_fails_closed_without_config_or_risk():
    from backtest.core.certify import regime_consistency
    rows = trades()
    assert regime_consistency(rows, None)[0][0][0] == "REGIME_CHECK_UNCONFIGURED"
    rows[0]["risk_rupees"] = None
    assert regime_consistency(rows, {"min_sessions": 20, "alpha": 0.05})[0][0][0] == "REGIME_UNCHECKED"


def test_pooled_cell_counts_holdout_spent_by_older_per_market_type_certifications(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    store.record_certification({"family": KEY[0], "side": KEY[1], "market_regime": "TREND_DOWN|NORMAL_VOL",
                                "layer": KEY[3], "config_version": "v0", "verdict": "FAILED", "evaluated_at": "t0",
                                "holdout_sessions": ["2026-07-01"], "dev": {}, "holdout": {}})
    assert store.spent_holdout(*KEY, ["2026-07-01", "2026-07-02"]) == {"2026-07-01"}
    # a per-market-type key still reads only its own rows
    assert store.spent_holdout(KEY[0], KEY[1], "TREND_UP|NORMAL_VOL", KEY[3], ["2026-07-01"]) == set()


def test_gate_reads_the_pooled_certification_whatever_today_s_market_type():
    from datetime import date
    from ideas.ideas import backtest_gate
    from backtest.core.gate_rules import ALL_MARKETS
    asked = []
    backtest_gate.cache_bundle(lambda *a: None, None, "v1",
                               {"kind": "OPTION", "symbol": "X", "family": KEY[0], "side": KEY[1]},
                               {"market_trend": "TREND_UP", "market_vol": "HIGH_VOL", "alignment": "ALIGNED"},
                               LAYER, GATE, {}, None, lambda *a: asked.append(a) or None, date(2026, 9, 30))
    assert asked == [(KEY[0], KEY[1], ALL_MARKETS, LAYER)]


def test_negative_expectancy_hold_is_unchanged_by_pooled_certification():
    """enforce_negative (T-1357) reads the regime-matched cell's expectancy, never the certification: a CERTIFIED and
    approved pooled family still holds a negative-expectancy entry, and a positive one is never held by it."""
    from ideas.ideas import backtest_gate
    from ideas.tests.test_backtest_gate import good_cell
    approved = {"verdict": "CERTIFIED", "approval_ref": "SIMULATED-OWNER-OK", "market_regime": "ALL"}
    negative = verdict(bun=bundle(own=good_cell(expectancy=-200.0, ci_low=-400.0, stressed_expectancy=-300.0),
                                  certification=approved))
    assert backtest_gate.negative_expectancy(negative) == -200.0
    assert backtest_gate._holds_entry(negative, "enforce_negative") is True
    positive = verdict(bun=bundle(certification=approved))
    assert positive["verdict"] == "ELIGIBLE" and backtest_gate._holds_entry(positive, "enforce_negative") is False