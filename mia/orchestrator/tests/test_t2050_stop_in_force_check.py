"""T-2050 (live 26 Oct, NIFTY 22600 CE): the Desk's stop check measured MIA's trailed stop (150.60) while the stop in
force was the owner's broker GTT (120; trade_tracker stop_in_force, T-2003: your plan > your GTT > MIA rule). The check
now reads level_sources.in_force, the same stop every view shows (alerts-fx.js rowStop is the browser copy of the rule).
Fails on the old code: STOP_APPROACHING fired 1.40 above the trail although the stop in force was 32 away.
Every value is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timezone

from orchestrator.alerts import facts

T0 = datetime(2026, 10, 26, 6, 0, tzinfo=timezone.utc)   # 11:30 IST, SIMULATED
CFG = {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03, "clear_margin": 0.0}}
SOURCES = {"in_force": {"stop": 120.0, "source": "BROKER_GTT", "label": "your broker GTT stop"},
           "mia": {"source": "MIA_RULE", "status": "AVAILABLE", "stop": 150.6, "initial_stop": 107.3, "trailed": True,
                   "targets": [190.0, 210.0]},
           "yours": {"source": "BROKER_GTT", "gtt_stop": 120.0, "gtt_target": None, "own_stop": None}}


def _row(**over) -> dict:
    row = {"position_id": "P-SIM-1", "side": "BUY", "avg_price": 160.0, "ltp": 152.0, "stop": 107.3, "current_stop": 150.6,
           "risk_stop": 120.0, "risk_stop_source": "BROKER_GTT", "level_sources": SOURCES, "targets": [190.0, 210.0],
           "quote_age_seconds": 2}
    return {**row, **over}


def _kinds(rows) -> list[str]:
    return [f.kind for f in facts.derived(rows, T0, CFG)]


def test_stop_check_reads_the_stop_in_force_not_the_tighter_mia_trail():
    assert facts.row_stop(_row()) == 120.0
    assert "STOP_APPROACHING" not in _kinds([_row()])            # 1.40 above the trail, 32 above the stop in force
    near = facts.derived([_row(ltp=122.0)], T0, CFG)
    assert [f.kind for f in near] == ["STOP_APPROACHING"] and near[0].detail["stop"] == 120.0


def test_short_position_stop_in_force_is_above_the_price():
    short = _row(side="SELL", avg_price=160.0, ltp=172.0, current_stop=173.0,
                 level_sources={**SOURCES, "in_force": {"stop": 185.0, "source": "USER_PLAN"},
                                "mia": {**SOURCES["mia"], "stop": 173.0}})
    assert "STOP_APPROACHING" not in _kinds([short])
    assert _kinds([{**short, "ltp": 184.0}]) == ["STOP_APPROACHING"]


def test_a_row_without_an_in_force_answer_keeps_its_own_stop():
    old = _row(level_sources=None, ltp=151.5)
    assert facts.row_stop(old) == 150.6
    assert _kinds([old]) == ["STOP_APPROACHING"]
