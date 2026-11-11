"""T-2989 (6 Nov service audit F5): one outcome engine for the signal engine's OBSERVED signals.

The collector's second copy (collector.outcomes, its engine.sqlite3 table ``signal_outcomes`` and the after-close job
``signal_outcomes``) was read by nothing and is deleted. The one walk left is ideas.observed_signals.evaluate (table
``observed_signal_outcomes``). Its T-300 rule tests and the T-375 malformed-input tests, which ran against the deleted
copy, run here against the one that remains. SIMULATED bars; no Kite, no network; nothing can be approved.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from ideas.observed_signals import Bar, IST, evaluate

ROOT = Path(__file__).resolve().parents[3]
ENTRY_AT = datetime(2026, 10, 6, 10, 0, tzinfo=IST)
EXIT_AT = datetime(2026, 10, 6, 14, 30, tzinfo=IST)
NAN, INF = float("nan"), float("inf")
ALL_BAD = [None, NAN, "10", [], {}, INF, -INF, -1, 0]
ALL_IDS = ["None", "nan", "str", "list", "dict", "inf", "-inf", "neg", "zero"]


def test_the_collector_has_no_second_outcome_engine():
    assert not (ROOT / "core" / "collector" / "outcomes.py").exists()
    jobs = yaml.safe_load((ROOT / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    assert not [j for j in jobs if j["name"] == "signal_outcomes" or j.get("module") == "collector.outcomes"]
    registry = (ROOT / "core" / "config" / "settings_registry.yaml").read_text(encoding="utf-8")
    assert "collector.outcomes" not in registry and "core/collector/outcomes.py" not in registry


def mk(minute, o, h, l, c):
    return Bar(ENTRY_AT + timedelta(minutes=minute), o, h, l, c)


def flat(n, price=100.0, first=0):
    return [mk(first + i, price, price + 0.1, price - 0.1, price) for i in range(n)]


def long_ev(bars, exit_at=EXIT_AT):
    return evaluate("CE", 100.0, 99.0, ENTRY_AT, bars, exit_at)       # risk 1.0


def test_long_hits_1r_then_1_5r_then_runs_to_time_exit():
    bars = [mk(0, 100, 100.5, 99.8, 100.4), mk(3, 100.4, 101.0, 100.3, 100.9), mk(5, 100.9, 101.6, 100.8, 101.5)]
    bars += flat(270 - 6, 101.2, first=6)
    r = long_ev(bars)
    assert r["status"] == "COMPLETE" and r["first_event"] == "R1" and r["minutes_to_first"] == 3
    assert (r["hit_1r"], r["hit_1_5r"]) == (1, 1) and r["r15_minutes"] == 5
    assert r["r_at_1r"] == 1.0 and r["r_at_1_5r"] == 1.5
    assert r["mfe_r"] == 1.6 and r["mae_r"] == 0.2


def test_stop_first_and_tie_rule_same_bar():
    r = long_ev([mk(0, 100, 100.2, 99.9, 100.1), mk(1, 100.1, 102.0, 98.9, 101)])
    assert r["first_event"] == "STOP" and r["stop_minutes"] == 1 and r["hit_1r"] == 0 and r["hit_1_5r"] == 0
    assert r["r_at_1r"] == -1.0 and r["r_at_1_5r"] == -1.0
    assert r["mfe_r"] == 0.2 and r["mae_r"] == 1.1 and r["status"] == "COMPLETE"


def test_short_pe_is_direction_aware():
    bars = [mk(0, 100, 100.3, 99.5, 99.6), mk(2, 99.6, 99.7, 98.4, 98.6)] + flat(10, 98.8, first=3)
    r = evaluate("PE", 100.0, 101.0, ENTRY_AT, bars, ENTRY_AT + timedelta(minutes=13))
    assert r["first_event"] == "R1" and r["r1_minutes"] == 2 and r["hit_1_5r"] == 1 and r["status"] == "COMPLETE"
    assert r["mae_r"] == 0.3 and r["mfe_r"] == 1.6
    stopped = evaluate("PE", 100.0, 101.0, ENTRY_AT, [mk(0, 100, 101.2, 99.9, 101)], EXIT_AT)
    assert stopped["first_event"] == "STOP" and stopped["r_at_1r"] == -1.0


def test_time_exit_uses_last_close_in_r():
    bars = flat(269, 100.0) + [mk(269, 100.0, 100.4, 99.9, 100.5)]
    r = long_ev(bars)
    assert r["status"] == "COMPLETE" and r["first_event"] == "TIME" and r["minutes_to_first"] == 270
    assert r["r_at_1r"] == 0.5 and r["r_at_1_5r"] == 0.5 and r["hit_1r"] == 0


def test_open_when_bars_end_early_and_no_data_and_invalid_risk():
    assert long_ev(flat(30))["status"] == "OPEN"
    assert long_ev([])["status"] == "NO_DATA"
    assert long_ev([mk(-5, 100, 100, 100, 100)])["status"] == "NO_DATA"
    bad = evaluate("CE", 100.0, 100.5, ENTRY_AT, flat(5), EXIT_AT)
    assert bad["status"] == "INVALID_RISK" and bad["r_at_1r"] is None
    assert evaluate("CE", 100.0, 100.0, ENTRY_AT, flat(5), EXIT_AT)["status"] == "INVALID_RISK"


# T-375 (audit N-004): a malformed input may raise or leave the outcome unscored, never score an R result.
def scored(result) -> bool:
    return result["status"] in ("COMPLETE", "OPEN") and any(result.get(k) is not None for k in ("r_at_1r", "r_at_1_5r", "mae_r", "mfe_r"))


def finite_or_none(result) -> bool:
    return all(v is None or isinstance(v, (str, bool)) or (isinstance(v, (int, float)) and math.isfinite(v)) for v in result.values())


def walk_bars(n=270, price=100.0):
    return [mk(i, price, price + 0.2, price - 0.2, price) for i in range(n)]


def _loss_side_finite(side, field, value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value in (-1, 0)
            and ((side == "CE" and field == "stop") or (side == "PE" and field == "entry")))


BAD_RISK = [pytest.param(side, field, value, id=f"{side}-{field}-{vid}")
            for side in ("CE", "PE") for field in ("entry", "stop") for value, vid in zip(ALL_BAD, ALL_IDS)
            if not _loss_side_finite(side, field, value)]


def test_control_clean_walk_scores():
    r = evaluate("CE", 100.0, 99.0, ENTRY_AT, walk_bars(), EXIT_AT)
    assert r["status"] == "COMPLETE" and finite_or_none(r)


@pytest.mark.parametrize(("side", "field", "value"), BAD_RISK)
def test_bad_entry_or_stop_is_invalid_risk_or_raises(side, field, value):
    entry, stop = (100.0, 99.0) if side == "CE" else (100.0, 101.0)
    entry, stop = (value, stop) if field == "entry" else (entry, value)
    try:
        r = evaluate(side, entry, stop, ENTRY_AT, walk_bars(), EXIT_AT)
    except Exception:    # noqa: BLE001
        return
    assert r["status"] == "INVALID_RISK" and not scored(r), (side, field, value, r["status"])


@pytest.mark.parametrize("side", [None, "ce", "BUY", "", 1])
def test_unknown_side_is_invalid_risk_never_scored(side):
    try:
        r = evaluate(side, 100.0, 99.0, ENTRY_AT, walk_bars(), EXIT_AT)
    except Exception:    # noqa: BLE001
        return
    assert r["status"] == "INVALID_RISK" and not scored(r)


@pytest.mark.parametrize("value", ALL_BAD, ids=ALL_IDS)
@pytest.mark.parametrize("field", ["o", "h", "l", "c"])
def test_bad_bar_value_never_yields_a_non_finite_result(field, value):
    bars = walk_bars()
    bars[5] = bars[5]._replace(**{field: value})
    try:
        r = evaluate("CE", 100.0, 99.0, ENTRY_AT, bars, EXIT_AT)
    except Exception:    # noqa: BLE001
        return
    assert finite_or_none(r), (field, value)


@pytest.mark.parametrize("value", [None, NAN, "14:30", 0])
def test_bad_exit_time_raises_or_scores_nothing(value):
    try:
        r = evaluate("CE", 100.0, 99.0, ENTRY_AT, walk_bars(), value)
    except Exception:    # noqa: BLE001
        return
    assert not scored(r)
