"""C6 / X-red2: the alert-quality gate fails CLOSED when volumeRatio, trend, pctChange or price is missing.

Old behaviour: missing volumeRatio defaulted to 1.0, an empty trend counted as aligned and a missing pctChange as 0,
so a BUY with no evidence for those inputs was "passed".
"""
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services import signal_calibration_service as scs  # noqa: E402
from src.services import ticker_intelligence_service as tis  # noqa: E402
from src.services import wealth_db  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_db(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    wealth_db._migrated = False
    scs._PARAM_CACHE = None
    scs._tables_initialized = False


def _full_tech():
    return {
        "trend": "BULLISH",
        "price": {"current": 100.0, "pctChange": 0.5, "dayHigh": 101.0, "dayLow": 99.0},
        "avgVolume20d": 2_000_000,
        "dataPoints": 60,
        "indicators": {"atr": 1.0, "volumeRatio": 2.0},
    }


def test_complete_inputs_still_pass():
    gate = tis._evaluate_alert_gate("BUY", 0.90, _full_tech(), "WATCH")
    assert gate["gateStatus"] == "passed"
    assert "inputs_missing" not in gate["reasons"]


def _drop(tech, path):
    node = tech
    for key in path[:-1]:
        node = node[key]
    node.pop(path[-1])
    return tech


def _none(tech, path):
    node = tech
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = None
    return tech


@pytest.mark.parametrize("path", [("indicators", "volumeRatio"), ("trend",), ("price", "pctChange"),
                                  ("price", "current")])
@pytest.mark.parametrize("mutate", [_drop, _none])
def test_missing_input_rejects_buy(path, mutate):
    gate = tis._evaluate_alert_gate("BUY", 0.90, mutate(_full_tech(), path), "WATCH")
    assert gate["gateStatus"] == "rejected"
    assert "inputs_missing" in gate["reasons"]


@pytest.mark.parametrize("signal", ["BUY", "BREAKOUT", "SELL", "BREAKDOWN"])
def test_empty_tech_never_alerts(signal):
    gate = tis._evaluate_alert_gate(signal, 0.95, {}, "")
    assert gate["gateStatus"] == "rejected"          # not passed, not downgraded to a WATCH alert
    assert "inputs_missing" in gate["reasons"]


def test_unknown_trend_is_missing():
    tech = _full_tech()
    tech["trend"] = "UNKNOWN"
    gate = tis._evaluate_alert_gate("BUY", 0.90, tech, "WATCH")
    assert gate["gateStatus"] == "rejected" and "inputs_missing" in gate["reasons"]


def test_zero_volume_ratio_is_a_value_not_a_default_of_one():
    tech = _full_tech()
    tech["indicators"]["volumeRatio"] = 0.0
    gate = tis._evaluate_alert_gate("BREAKOUT", 0.95, tech, "")
    assert gate["volumeRatio"] == 0.0
    assert "inputs_missing" not in gate["reasons"]
    assert "volume_below_threshold" in gate["reasons"]
