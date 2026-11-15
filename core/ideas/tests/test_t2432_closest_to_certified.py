"""T-2432 (owner 30 Oct): the "closest to certified" list from certification output records.
Fixture certify.py cells (SIMULATED figures, no clock); thresholds are passed in as the config the certification uses."""
from __future__ import annotations

from ideas import certification_distance as _cd
from backtest.core import gate_rules

class cd:
    """The module under test, given the gate rules the page reader passes in."""
    closest = staticmethod(lambda report, gate, validation, version=None: _cd.closest(report, gate, validation, version, gate_rules))


GATE = {"min_trades": 200, "min_sessions": 40, "min_t_stat": 3, "min_expectancy_rupees": 0,
        "min_expectancy_ci_low_rupees": 0, "min_stressed_expectancy_rupees": 0, "max_drawdown_r": 20,
        "min_walk_forward_positive_share": 0.5, "min_t1_rate": "break_even"}
VALIDATION = {"minimum_sample": {"holdout_trades": 60}, "backtest_gate": {"fdr_q": 0.10}}


def cell(family, status, **kw):
    return {"family": family, "side": "CE", "market_regime": "ALL", "layer": "REAL_OPTION|minute", "status": status, **kw}


REPORT = {"config_version": "v1", "generated_at": "2026-10-30T10:00:00Z",
          "certification": {"holdout": {"sessions": 618}, "cells": [
              cell("FAR", "DEVELOPMENT_FAIL",
                   development={"n": 80, "sessions": 20, "t_stat": 0.4, "expectancy": -5.0},
                   reasons=["INSUFFICIENT_TRADES: n 80 < 200", "INSUFFICIENT_SESSIONS: sessions 20 < 40",
                            "T_STAT_BELOW_MIN: session-level t 0.40 < 3.00", "NEGATIVE_EXPECTANCY: expectancy -5.00 < 0.00"]),
              cell("NEAR_T", "DEVELOPMENT_FAIL",
                   development={"n": 300, "sessions": 60, "t_stat": 2.5, "expectancy": 40.0},
                   reasons=["T_STAT_BELOW_MIN: session-level t 2.50 < 3.00"]),
              cell("NEAR_FDR", "DEVELOPMENT_FAIL",
                   development={"n": 300, "sessions": 60, "t_stat": 3.4, "p_value": 0.2, "expectancy": 40.0},
                   reasons=["FDR: p 0.2 not significant at q 0.1 over 9 cells"]),
              cell("WAIT_HOLD", "PENDING_HOLDOUT_SAMPLE", holdout_trades=45),
              cell("LOST_HOLD", "FAILED", holdout={"n": 70, "expectancy": -3.0, "sessions": 50},
                   reasons=["NEGATIVE_EXPECTANCY: expectancy -3.00 < 0.00"]),
              cell("DONE", "CERTIFIED"), cell("UNP", "UNPROVEN_FAMILY"),
              cell("MODEL", "MODELLED_SCREEN_ONLY"),
          ]}}


def test_ranked_by_failing_checks_then_shortfall():
    out = cd.closest(REPORT, GATE, VALIDATION, "v1")
    assert out["state"] == "OK" and out["current"] is True
    order = [c["family"] for c in out["cells"]]
    # one failing check each first (smallest shortfall first), the four-check cell last
    assert order[-1] == "FAR"
    assert set(order[:4]) == {"NEAR_T", "NEAR_FDR", "WAIT_HOLD", "LOST_HOLD"}
    ranks = [(c["failing"], c["shortfall"]) for c in out["cells"]]
    assert ranks == sorted(ranks)
    assert [c["rank"] for c in out["cells"]] == [1, 2, 3, 4, 5]


def test_unlisted_cells_and_shortfalls():
    out = cd.closest(REPORT, GATE, VALIDATION, "v1")
    by = {c["family"]: c for c in out["cells"]}
    assert not {"DONE", "UNP", "MODEL"} & set(by)
    far = {k["id"]: k for k in by["FAR"]["checks"]}
    assert (far["trades"]["have"], far["trades"]["need"], far["trades"]["short"]) == (80, 200, 120)
    assert (far["sessions"]["have"], far["sessions"]["need"], far["sessions"]["short"]) == (20, 40, 20)
    assert (far["t_stat"]["have"], far["t_stat"]["need"], far["t_stat"]["short"]) == (0.4, 3, 2.6)
    assert far["expectancy"]["kind"] == "rupees"
    fdr = by["NEAR_FDR"]["checks"][0]
    assert (fdr["id"], fdr["have"], fdr["need"]) == ("fdr", 0.2, 0.10)
    hold = by["WAIT_HOLD"]["checks"][0]
    assert (hold["id"], hold["have"], hold["need"], hold["short"]) == ("holdout_trades", 45, 60, 15)
    assert by["LOST_HOLD"]["stage"] == "holdout" and by["NEAR_T"]["stage"] == "development"


def test_thresholds_come_from_the_config_passed_in():
    out = cd.closest(REPORT, {**GATE, "min_trades": 500, "min_t_stat": 4}, VALIDATION)
    far = {k["id"]: k for k in {c["family"]: c for c in out["cells"]}["FAR"]["checks"]}
    assert far["trades"]["need"] == 500 and far["t_stat"]["need"] == 4
    assert out["thresholds"]["trades"] == 500 and out["thresholds"]["fdr_q"] == 0.10


def test_states_are_stated_never_guessed():
    assert cd.closest(None, GATE, VALIDATION)["state"] == "UNAVAILABLE"
    skipped = {"certification": {"status": "SKIPPED", "reason": "older rules"}}
    assert cd.closest(skipped, GATE, VALIDATION)["reason"] == "older rules"
    only_done = {"certification": {"cells": [cell("DONE", "CERTIFIED")]}}
    assert cd.closest(only_done, GATE, VALIDATION)["state"] == "EMPTY"
    assert cd.closest(REPORT, GATE, VALIDATION, "other")["current"] is False


def test_an_empty_list_says_why_every_cell_was_left_out():
    # live 1 Nov: the report's candidates were all unproven families and the card read "None waiting on tests"
    report = {"config_version": "old", "certification": {"cells": [
        cell("BREAKOUT", "UNPROVEN_FAMILY"), cell("BREAKDOWN", "UNPROVEN_FAMILY"), cell("MODEL", "MODELLED_SCREEN_ONLY")]}}
    out = cd.closest(report, GATE, VALIDATION, "new")
    assert out["state"] == "EMPTY" and out["current"] is False and out["cells"] == []
    assert out["left_out"] == {"UNPROVEN_FAMILY": 2, "MODELLED_SCREEN_ONLY": 1}
    assert out["reason"].startswith("none of the 3 candidate cells can be certified now: 2 idea type not yet backed")
    assert "1 modelled prices only" in out["reason"]
    listed = cd.closest(REPORT, GATE, VALIDATION, "v1")
    assert listed["reason"] is None and listed["left_out"] == {"CERTIFIED": 1, "UNPROVEN_FAMILY": 1,
                                                               "MODELLED_SCREEN_ONLY": 1}


def test_the_families_read_carries_the_list_and_a_new_report_rebuilds_it(tmp_path, monkeypatch):
    import json

    from ideas import backtest_summary as bs
    from ideas.tests.test_t2362_backtest_families_kept import _bump, _setup
    store, state, days, _trades = _setup(tmp_path, monkeypatch)
    report = tmp_path / "gate_report.json"
    report.write_text(json.dumps(REPORT), encoding="utf-8")
    monkeypatch.setattr(bs, "_report_file", lambda: report)
    monkeypatch.setattr("shared.contracts.risk_rules.load_config", lambda *a, **k: ({"backtest_gate": GATE}, None))
    monkeypatch.setattr("backtest.splits.load_validation", lambda *a, **k: VALIDATION)
    first = bs.page_summary()
    assert first["closest_to_certified"]["state"] == "OK" and first["closest_to_certified"]["current"] is True
    assert first["closest_to_certified"]["cells"][-1]["family"] == "FAR"
    bs.page_summary()
    assert state["builds"] == 1
    report.write_text(json.dumps({"certification": {"cells": []}, "config_version": "v1"}), encoding="utf-8")
    _bump(report)
    assert bs.page_summary()["closest_to_certified"]["state"] == "UNAVAILABLE" and state["builds"] == 2


def test_t2870_t2871_the_last_certify_run_figures_ride_with_the_list():
    """T-2870 / T-2871 (live 5 Nov: no holdout sessions, cumulative trials, DSR or PBO anywhere on the Backtest page):
    the answer carries the run's own figures as certify.py wrote them; an unmeasured DSR or PBO keeps its reason."""
    dsr = lambda v: {"state": "OK", "dsr": v, "trials": 412}
    report = {"config_version": "v1", "generated_at": "2026-11-04T11:27:58Z", "certification": {
        "trials": 412, "run_trials": 130, "fdr_trials": 9,
        "holdout": {"from": "2024-04-30", "to": "2026-11-04", "sessions": 620},
        "pbo": {"state": "OK", "pbo": 0.4211, "splits": 70, "trials": 412},
        "cells": [cell("A", "DEVELOPMENT_FAIL", development={"n": 300, "sessions": 60, "deflated_sharpe": dsr(0.31)},
                       reasons=["T_STAT_BELOW_MIN: session-level t 2.50 < 3.00"]),
                  cell("B", "DEVELOPMENT_FAIL", development={"n": 300, "sessions": 60, "deflated_sharpe": dsr(0.62)},
                       reasons=["T_STAT_BELOW_MIN: session-level t 2.90 < 3.00"])]}}
    run = cd.closest(report, GATE, VALIDATION)["run"]
    assert (run["trials"], run["run_trials"], run["holdout"]["sessions"]) == (412, 130, 620)
    assert run["dsr"] == {"measured": 2, "cells": 2, "best": 0.62, "reason": None}
    assert run["pbo"] == {"state": "OK", "pbo": 0.4211, "splits": 70, "trials": 412, "reason": None}
    none = {**report, "certification": {**report["certification"],
                                       "pbo": {"state": "UNAVAILABLE", "reason": "no trial has per-block results"},
                                       "cells": [cell("A", "DEVELOPMENT_FAIL",
                                                      development={"deflated_sharpe": {"state": "UNAVAILABLE", "reason": "2 observations (needs 3)"}},
                                                      reasons=["T_STAT_BELOW_MIN: session-level t 2.50 < 3.00"])]}}
    run = cd.closest(none, GATE, VALIDATION)["run"]
    assert run["dsr"]["best"] is None and run["dsr"]["reason"] == "2 observations (needs 3)"
    assert run["pbo"]["state"] == "UNAVAILABLE" and run["pbo"]["reason"] == "no trial has per-block results"
