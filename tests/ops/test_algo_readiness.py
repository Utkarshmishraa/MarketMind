"""Algo readiness report (scripts/algo_readiness.py, owner question 19 Nov 2026): information only, read-only.

The matrix must say NOT READY while no family is proven, NOT MEASURED (never a guessed pass) when a source does not
answer, must compute the capital a fixed-fraction rule would need from the dry-run record, must mark every gate threshold
as CITED or UNCALIBRATED, and the script itself must have no order path: GET only, no Kite client, no credential."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "algo_readiness.py"


def _load():
    spec = importlib.util.spec_from_file_location("algo_readiness", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ar = _load()


def _reads(proven=0, certified=0, paper_sessions=10, equity=27000.0, worst=-6000.0):
    return {
        "research": {"report": {"lines": [f"27 idea types on paper; {proven} proven on paper, the rest not proven yet"],
                                "best": [{"family": "A", "expectancy_r": 0.12, "expectancy_r_ci": [-0.37, 0.52], "closed": 111},
                                         {"family": "B", "expectancy_r": 0.0, "expectancy_r_ci": [-0.1, 0.1], "closed": 559}]},
                     "research_rules": {"market_cells": [{"tier": "NO EDGE"}] * 5, "tries_counted": 1000},
                     "candidates": [], "drift": {"flagged": 0}},
        "scorecard": {"sessions": [f"2026-11-{d:02d}" for d in range(1, paper_sessions + 1)]},
        "risk_budget": {"equity": equity, "enforced": False, "confirmed": False},
        "families": {"families": {"rows": [{"certification": "CERTIFIED"}] * certified + [{"certification": "NOT_CERTIFIED"}]}},
        "dry_run": {"2026-11-18": {"orders_built": 5, "orders_refused": 2, "simulated_fills": 3, "slippage_points_mean": 1.0,
                                   "orders_sent": 0, "ideas": [{"gross_rupees": worst}, {"gross_rupees": 500.0}]},
                    "2026-11-17": {"orders_built": 0, "orders_refused": 0, "simulated_fills": 0, "orders_sent": 0}},
    }


def _status(report, name):
    return next(r["status"] for r in report["matrix"] if r["component"].startswith(name))


def test_no_proven_family_is_not_ready_and_a_proven_certified_one_passes():
    assert _status(ar.build(_reads(proven=0)), "Edge") == ar.NOT_READY
    assert _status(ar.build(_reads(proven=1, certified=0)), "Edge") == ar.NOT_READY   # proven on paper alone is not enough
    assert _status(ar.build(_reads(proven=1, certified=1)), "Edge") == ar.PASS


def test_a_source_that_does_not_answer_is_not_measured_never_a_guessed_pass():
    report = ar.build({"research": None, "scorecard": None, "risk_budget": None, "families": None, "dry_run": {}})
    assert _status(report, "Edge") == ar.NOT_MEASURED
    assert _status(report, "Forward paper") == ar.NOT_MEASURED
    assert _status(report, "Execution realism") == ar.NOT_MEASURED
    assert ar.PASS not in report["counts"]


def test_forward_record_status_follows_the_session_count():
    assert _status(ar.build(_reads(paper_sessions=10)), "Forward paper") == ar.NOT_READY
    assert _status(ar.build(_reads(paper_sessions=30)), "Forward paper") == ar.PARTIAL
    assert _status(ar.build(_reads(paper_sessions=60)), "Forward paper") == ar.PASS


def test_capital_needed_comes_from_the_worst_closed_dry_run_loss_and_the_risk_fraction():
    measure = ar.capital_measure({"equity": 27000.0, "enforced": False}, -6000.0)
    assert measure["worst_loss_pct_of_equity"] == 22.2
    assert measure["capital_needed_for_risk_pct"] == round(6000.0 / (ar.SIZING_RISK_PCT / 100.0))
    report = ar.build(_reads(equity=27000.0, worst=-6000.0))
    assert _status(report, "Money management") == ar.NOT_READY
    assert next(g for g in report["gate"] if g["id"] == "G1.7")["current"] == "capital 27000.0 vs needed 600000"


def test_dry_run_measure_counts_only_sessions_with_orders_and_finds_the_worst_loss():
    measure = ar.dry_run_measure(_reads(worst=-4200.0)["dry_run"])
    assert measure["sessions_read"] == 2 and measure["sessions_with_orders"] == 1
    assert measure["orders_built"] == 5 and measure["simulated_fills"] == 3
    assert measure["worst_closed_gross_rupees"] == -4200.0 and measure["orders_sent"] == 0


def _paper_capital(capital=100000):
    return {"status": "OK", "capital_rupees": capital, "sessions": {"count": 25},
            "rules": {"risk_per_trade_pct": 0.5, "risk_budget_rupees": capital * 0.005, "heat_cap_pct": 2.0,
                      "daily_loss_limit_pct": 2.0},
            "total": {"ideas": 200, "taken": 12, "skipped": {"NOT_AFFORDABLE_RISK": 150}, "net_rupees": 900.0,
                      "max_drawdown_pct": 1.5, "worst_day": {"session": "2026-11-12", "rupees": -800.0, "pct": -0.8}},
            "instruments": [{"symbol": "NIFTY", "ideas": 8, "one_lot_risk_rupees": 3262,
                             "pass_by_capital": {"100000": 1, "200000": 8}},
                            {"symbol": "X", "ideas": 2, "one_lot_risk_rupees": 400, "pass_by_capital": {"100000": 2}}]}


def test_a_one_lakh_start_shows_one_lot_over_the_risk_budget_heat_cap_and_daily_loss_limit():
    pc = ar.paper_capital_measure(_paper_capital())
    assert pc["risk_budget"] == 500.0 and pc["day_limit_rupees"] == 2000.0 and pc["heat_cap_rupees"] == 2000.0
    assert pc["median_one_lot_risk"] == 3262
    assert pc["capital_for_median_lot"] == round(3262 / 0.005)
    assert pc["one_lot_over_daily_limit"] is True and pc["one_lot_over_heat_cap"] is True
    assert (pc["option_ideas"], pc["option_ideas_one_lot_fits"]) == (10, 3)
    reads = _reads()
    reads["paper_capital"] = _paper_capital()
    report = ar.build(reads)
    money = next(r for r in report["matrix"] if r["component"].startswith("Money management"))
    assert "paper capital 100000" in money["evidence"] and "3262" in money["evidence"]
    assert "paper capital 100000 vs 652400" in next(g for g in report["gate"] if g["id"] == "G1.7")["current"]


def test_a_missing_or_not_ok_paper_capital_read_is_not_measured_never_guessed():
    assert ar.paper_capital_measure(None) == {}
    assert ar.paper_capital_measure({"status": "UNAVAILABLE"}) == {}
    money = next(r for r in ar.build(_reads())["matrix"] if r["component"].startswith("Money management"))
    assert "NOT MEASURED" in money["evidence"]


def test_the_risk_engine_is_not_ready_while_limits_are_advisory():
    assert _status(ar.build(_reads()), "Risk engine") == ar.NOT_READY


def test_the_stage_0_controls_move_the_order_path_rows_and_the_g1_8_count_and_still_say_nothing_is_live():
    """D-015 stage 0 (owner 21 Nov 2026): the dry-run controls, risk engine and reconciliation plan are built; no order exists."""
    report = ar.build(_reads())
    safety = next(r for r in report["matrix"] if r["component"].startswith("Order-path safety"))
    assert safety["status"] == ar.PARTIAL
    for built in ("session guard", "price-band", "freeze-quantity", "market-protection", "reconciliation plan", "rate planner"):
        assert built in safety["evidence"], built
    assert "band is not known" in safety["gap"] and "does not exist" in safety["gap"]
    risk_row = next(r for r in report["matrix"] if r["component"].startswith("Risk engine"))
    assert "pure risk engine" in risk_row["evidence"] and "blocks no real order" in risk_row["gap"]
    now = {g["id"]: g["current"] for g in report["gate"]}
    assert now["G1.8"].startswith("3 of 5 built") and "not built" in now["G1.8"]
    assert "0 of 5" not in now["G1.8"] and "not built" not in now["G2.5"] and "built" in now["G2.4"]
    assert "no live" in now["G2.7"] and "not live" in now["G2.8"] and "not live" in now["G2.9"]          # never a live claim


def test_every_gate_row_has_a_source_marked_cited_or_uncalibrated_and_a_current_value():
    report = ar.build(_reads())
    assert report["gate"], "no gate rows"
    for row in report["gate"]:
        assert row["source"].startswith(("CITED", "UNCALIBRATED")), row["id"]
        assert row["current"], row["id"]
        assert re.match(r"G[012]\.\d", row["id"])
    assert {g["id"] for g in report["gate"]} >= {"G1.1", "G1.2", "G1.9", "G2.6", "G2.7", "G2.8", "G2.9"}


def test_the_report_is_labelled_information_only_and_text_names_every_component():
    report = ar.build(_reads())
    assert "information only" in report["label"] and report["orders"].startswith("none")
    out = ar.text(report)
    for row in report["matrix"]:
        assert row["component"] in out
    assert "UNCALIBRATED" in out


def test_the_script_has_no_order_path_get_only_and_no_kite_client():
    source = SCRIPT.read_text(encoding="utf-8")
    assert re.search(r'method="GET"', source)
    assert not re.search(r"""method\s*=\s*['"](?:POST|PUT|PATCH|DELETE)['"]|\.(?:post|put|patch|delete)\s*\(|data\s*=""", source)
    assert not re.search(r"\b(?:place|modify|cancel|exit)_(?:order|gtt)\b|kiteconnect|KiteConnect|access_token|api_secret", source)


def test_gather_reads_only_the_listed_get_paths_and_each_dry_run_session():
    seen: list[str] = []

    def get(path):
        seen.append(path)
        return {"sessions": ["2026-11-18", "2026-11-19"]} if path == "/api/ideas/paper-scorecard" else {}

    reads = ar.gather(get)
    assert set(reads["dry_run"]) == {"2026-11-18", "2026-11-19"}
    assert "/api/trades/dry-run/summary?session=2026-11-19" in seen
    assert all(p.startswith(("/api/ideas/", "/api/trades/dry-run/summary")) for p in seen)
