"""T-1358 (owner, 22 Oct 2026 ~17:45): "Yes: on a version mismatch, keep holding families whose last complete
backtest was negative, labelled with the old version; never release on an old figure; approvable with a reason."

Pinned here (mode enforce_negative): while the gate cache's newest complete run is built for another config version
(a deploy changed the code before the rebuild), an entry whose cell was negative in that run is HELD_BACKTEST with the
older run's figures and 'previous build <v> (as of <date>)'; an older positive or unknown figure keeps the
shadow routing; the verdict itself stays HOLD CONFIG_VERSION_MISMATCH without a figure (never ELIGIBLE), and in mode
enforce an older positive figure releases nothing. Old code: every mismatch verdict had no figure, so nothing was held.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import NEGATIVE, POSITIVE_UNPROVEN, by_key, negative_store, scenario

OLD = "old000000001"
LABEL = f"previous build {OLD} (as of 2026-09-30)"


@pytest.fixture
def older_run(gate_root):   # noqa: F811
    """The newest COMPLETE run was built for an older config version (a deploy changed the code afterwards): the
    eligible X cell, a negative STAGED_BREAKDOWN X cell and a positive STAGED_BREAKDOWN Y cell, all for OLD only."""
    store = gate_root["store"]
    run_id = store.begin_run(OLD)
    store.finish_run(run_id, OLD, [good_cell(), good_cell(**NEGATIVE), good_cell(**POSITIVE_UNPROVEN)], [], trials=1)
    with store.connect() as conn:
        conn.execute("UPDATE runs SET finished_at = ?", ("2026-09-30T13:00:00+00:00",))
    assert store.latest_run("COMPLETE")["config_version"] == OLD != gate_root["version"]
    return gate_root


def test_older_negative_cell_is_held_with_the_old_version_label(tmp_path, older_run, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    assert held["status"] == "HELD_BACKTEST"
    verdict = held["payload"]["backtest_gate"]
    assert verdict["verdict"] == "HOLD" and verdict.get("expectancy") is None   # no current figure
    assert "CONFIG_VERSION_MISMATCH" in {r["code"] for r in verdict["reasons"]}
    assert verdict["older_version"]["config_version"] == OLD and verdict["older_version"]["expectancy"] == -211.0
    hold = held["payload"]["backtest_hold"]
    assert hold["code"] == "NEGATIVE_EXPECTANCY_AFTER_COSTS"
    assert "-211" in hold["reason"] and "T1 59% vs break-even 71%" in hold["reason"] and LABEL in hold["reason"]
    assert hold["older_version"] == {"config_version": OLD, "as_of": "2026-09-30", "label": LABEL}
    assert (hold["figures"]["n"], hold["figures"]["expectancy"], hold["figures"]["config_version"]) == (406, -211.0, OLD)


def test_older_positive_or_unknown_figure_releases_nothing(tmp_path, older_run, monkeypatch):
    """T-2077 (owner 26 Oct 2026): a mismatch verdict has no current figure, so it is held as "no backtest figure"
    (before: released UNCHANGED); an older positive figure never releases it."""
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    for key in ("good1:NEW_IDEA", "pos1:NEW_IDEA", "unk1:NEW_IDEA"):
        item = created[key]
        assert item["status"] == "HELD_BACKTEST", key
        hold = item["payload"]["backtest_hold"]
        assert hold["code"] == backtest_gate.NO_FIGURE_HOLD, key
        assert hold["reason"].startswith("no backtest figure: the backtest results were built for an older code"), key
        verdict = item["payload"]["backtest_gate"]
        assert verdict["verdict"] == "HOLD" and verdict["routing"] == "HELD_BACKTEST", key   # never ELIGIBLE on old cells
    assert created["good1:NEW_IDEA"]["payload"]["backtest_gate"]["older_version"]["expectancy"] == 300.0
    assert "older_version" not in created["unk1:NEW_IDEA"]["payload"]["backtest_gate"]   # no old cell: unknown


def test_in_enforce_an_older_positive_figure_never_releases(tmp_path, older_run, monkeypatch):
    set_mode(monkeypatch, "enforce", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    good = by_key(store.save_ideas(scenario()))["good1:NEW_IDEA"]
    assert good["payload"]["backtest_gate"]["older_version"]["verdict"] in ("ELIGIBLE", "HOLD")
    assert good["status"] == "HELD_BACKTEST" and good["payload"]["backtest_gate"]["verdict"] == "HOLD"


def test_pure_rule_uses_the_older_figure_only_on_a_version_mismatch():
    hold = lambda v: backtest_gate._holds_entry(v, "enforce_negative")   # noqa: E731
    mismatch = [{"code": "CONFIG_VERSION_MISMATCH", "detail": "cache old vs live new"}]
    assert hold({"verdict": "HOLD", "reasons": mismatch, "older_version": {"expectancy": -5.0}}) is True
    # T-2077 (owner 26 Oct 2026): with no current figure every one of these is held (no figure), never released
    assert hold({"verdict": "HOLD", "reasons": mismatch, "older_version": {"expectancy": 5.0}}) is True
    assert hold({"verdict": "HOLD", "reasons": mismatch, "older_version": {"expectancy": None}}) is True
    assert hold({"verdict": "HOLD", "reasons": mismatch}) is True
    # the older figure itself is read only on a version mismatch
    assert backtest_gate.older_negative_expectancy(
        {"verdict": "HOLD", "reasons": [{"code": "STALE"}], "older_version": {"expectancy": -5.0}}) is None
    assert backtest_gate.older_negative_expectancy(
        {"verdict": "HOLD", "reasons": mismatch, "older_version": {"expectancy": -5.0}}) == -5.0


def test_held_on_the_older_figure_is_refused(tmp_path, older_run, monkeypatch):
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the held-card rule; the essentials are verified
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    settings = make_settings(tmp_path / "live.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        body = client.get("/api/orchestrator/monitor", params={"view": "desk"}).json()
        rows = {r["event_id"]: r for r in body["queue"]["held"]}
        assert held["event_id"] in rows
        # T-2243: a held list row with figures leaves the hold reason out; the case file reads it from GET /inbox/{id}
        item = client.get(f"/api/orchestrator/inbox/{held['event_id']}", params={"fresh": "true"}).json()["item"]
        assert LABEL in item["payload"]["backtest_hold"]["reason"]
        # T-2127: a held card is a WATCH row (desk_action.py): no written reason releases it
        for reason in ("x", "SIMULATED: owner takes the older negative figure knowingly"):
            refused = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve", json={"override_reason": reason})
            # T-2121: an older build's figure is "not available" for the running code, never "Backtest loses"
            detail = refused.json()["detail"]
            assert refused.status_code == 409 and "Watch only - do not trade: Backtest not available" in detail, detail
        assert store.inbox.get(held["event_id"])["status"] == "HELD_BACKTEST"
