"""T-297 certification must require the approved sample and honest strategy labels."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from orchestrator.ideas.backtest_gate import threshold_reasons
from replay_lab.backtest.gate_store import load_strategies
from replay_lab.backtest.stats import cell_metrics

ROOT = Path(__file__).resolve().parents[2]


def test_certification_gate_has_approved_trade_session_and_t_thresholds():
    risk = yaml.safe_load((ROOT / "config" / "risk.yaml").read_text(encoding="utf-8"))
    gate = risk["backtest_gate"]

    assert gate["min_trades"] >= 200
    assert gate["min_sessions"] >= 40
    assert gate["min_t_stat"] >= 3


def test_cell_metrics_reports_t_statistic_on_session_mean_r():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(40):
        session = (start + timedelta(days=index)).date().isoformat()
        r_multiple = 1.0 if index % 2 == 0 else 1.01
        rows.append({
            "session": session,
            "entry_at": f"{session}T10:00:00+00:00",
            "symbol": "TEST",
            "outcome": "T1_BEFORE_STOP",
            "net_rupees": r_multiple * 100,
            "risk_rupees": 100,
            "reward_rupees": 200,
            "cost_rupees": 0,
            "slippage_rupees": 0,
        })

    stats = cell_metrics(rows, {"bootstrap": {}}, "T297", [])

    assert stats["t_stat_sessions"] == 40
    assert stats["t_stat"] >= 3


def test_gate_refuses_cells_below_session_count_or_t_statistic():
    gate = {
        "min_trades": 200,
        "min_sessions": 40,
        "min_t_stat": 3,
        "min_t1_rate": 0.5,
        "min_expectancy_rupees": 0,
        "min_expectancy_ci_low_rupees": 0,
        "min_stressed_expectancy_rupees": 0,
        "max_drawdown_r": 9,
        "min_walk_forward_positive_share": 0.5,
    }
    reasons = threshold_reasons({
        "n": 220,
        "sessions": 39,
        "t_stat_sessions": 39,
        "t_stat": 2.99,
        "t1_rate": 0.6,
        "break_even_t1_rate": 0.5,
        "expectancy": 10,
        "ci_low": 1,
        "stressed_expectancy": 5,
        "max_dd": 100,
        "max_dd_r": 1.0,
        "wf_positive_share": 0.7,
    }, gate, gate["min_trades"])

    assert {code for code, _ in reasons} >= {"INSUFFICIENT_SESSIONS", "T_STAT_BELOW_MIN"}


def test_strategy_library_does_not_call_a_literature_prior_proven():
    library = load_strategies()

    assert all(spec["status"] != "PROVEN" for spec in library["classes"].values())
    assert all(spec["status"] != "PROVEN" for spec in library["families"].values())
