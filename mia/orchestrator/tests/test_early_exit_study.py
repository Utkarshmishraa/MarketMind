"""T-331: the early-exit study's mechanics on SIMULATED data (no replay cache, no Kite). The study reports; it never tunes."""
from __future__ import annotations

from datetime import timedelta

import pytest

from orchestrator.ideas import early_exit as ee
from orchestrator.ideas.series import Bar
from orchestrator.tests.test_monitor_links import at, make_idea
from replay_lab.tools import early_exit_study as study

CFG = ee.load_config()


def minutes(start: str, closes: list[float], volume_step: float = 0.0) -> list[Bar]:
    out, previous = [], closes[0]
    for i, close in enumerate(closes):
        out.append(Bar(at(start) + timedelta(minutes=i), previous, max(previous, close) + 0.02, min(previous, close) - 0.02,
                       close, 100 + volume_step * i))
        previous = close
    return out


def test_wilson_interval():
    assert study.wilson(0, 0) is None
    low, high = study.wilson(5, 10)
    assert 0.23 < low < 0.25 and 0.75 < high < 0.77
    assert study.wilson(0, 10)[0] == 0.0 and study.wilson(10, 10)[1] == 1.0


def test_aggregate_5m_uses_the_right_ohlcv():
    rows = study.aggregate_5m(minutes("10:00", [10, 11, 9, 10, 10.5, 12, 8]))
    assert [b.ts for b in rows] == [at("10:00"), at("10:05")]
    assert rows[0].open == 10 and rows[0].close == 10.5 and rows[0].high == pytest.approx(11.02) and rows[0].volume == 500


def test_price_at_only_sees_closed_minutes():
    bars = minutes("10:00", [10, 11, 12])
    assert study.price_at(bars, at("10:02")) == 11 and study.price_at(bars, at("10:00")) is None


def test_classify_stopped_target_and_other():
    stopped = make_idea("S", "X1", 1)
    stopped.emit("STOP_HIT", at("10:40"), 8.0, reason="STOP")
    hit = make_idea("T", "X2", 2)
    hit.emit("TARGET_1_HIT", at("10:30"), 11.0, final=False)
    hit.emit("STOP_HIT", at("11:00"), 10.0, reason="STOP")
    assert study.classify(stopped)["group"] == "STOPPED" and study.classify(stopped)["exit_price"] == 8.0
    assert study.classify(hit)["group"] == "TARGET" and study.classify(hit)["end"] == at("10:30")
    assert study.classify(make_idea("O", "X3", 3))["group"] == "OTHER"


def test_walk_warns_before_the_stop_on_a_grinding_loss_and_stays_quiet_on_a_clean_winner():
    quiet = lambda now: False   # noqa: E731
    idea = make_idea("S", "X1", 1)
    loser = minutes("10:00", [10 - 0.05 * i for i in range(40)], volume_step=8)
    found = study.walk(idea, loser, [], [], at("10:40"), CFG, quiet)
    assert found["any"] is not None and found["any"]["at"] < at("10:40") and found["any"]["price"] > idea.stop
    assert found["baseline"] is not None and found["baseline"]["r_now"] <= -0.5
    winner = minutes("10:00", [10 + 0.03 * i for i in range(40)], volume_step=1)
    clean = study.walk(idea, winner, [], [], at("10:40"), CFG, quiet)
    assert clean["any"] is None and clean["baseline"] is None


def test_walk_never_looks_ahead():
    idea = make_idea("S", "X1", 1)
    early = study.walk(idea, minutes("10:00", [10.0] * 15 + [6.0] * 25), [], [], at("10:14"), CFG, lambda now: False)
    assert early["any"] is None   # the collapse at 10:15 is invisible to a walk that ends at 10:14


def test_score_counts_savings_false_alarms_and_the_baseline():
    stopped_warn = {"group": "STOPPED", "risk": 2.0, "exit_price": 8.0, "target1": None,
                    "walk": {"causes": {ee.MOMENTUM: {}}, "any": {"price": 9.0}, "baseline": {"price": 9.0}}}
    stopped_miss = {"group": "STOPPED", "risk": 2.0, "exit_price": 8.0, "target1": None,
                    "walk": {"causes": {}, "any": None, "baseline": None}}
    target_false = {"group": "TARGET", "risk": 2.0, "exit_price": 11.0, "target1": 11.0,
                    "walk": {"causes": {ee.VWAP_EMA: {}}, "any": {"price": 9.6}, "baseline": None}}
    target_clean = {"group": "TARGET", "risk": 2.0, "exit_price": 11.0, "target1": 11.0,
                    "walk": {"causes": {}, "any": None, "baseline": None}}
    other = {"group": "OTHER", "risk": 1, "exit_price": None, "target1": None, "walk": {"causes": {}, "any": None, "baseline": None}}
    result = study.score([stopped_warn, stopped_miss, target_false, target_clean, other])
    w = result["warning"]
    assert result["n"] == {"STOPPED": 2, "TARGET": 2, "OTHER": 1}
    assert (w["stopped_warned"], w["target_warned"], w["precision"], w["flagged"]) == (1, 1, 0.5, 2)
    assert w["r_saved_total"] == 0.5 and w["r_given_up_total"] == 0.7 and w["net_r"] == -0.2
    assert result["baseline"]["target_warned"] == 0 and result["baseline"]["net_r"] == 0.5
    assert result["by_cause"][ee.MOMENTUM]["stopped_warned"] == 1 and result["by_cause"][ee.VWAP_EMA]["target_warned"] == 1
    text = study.report(result, {"when": "2026-10-06", "data": "SIMULATED", "sessions": ["2026-10-01"], "symbols": 1,
                                 "config": "test", "skipped": "0"})
    assert "Wilson" in text and "Net R" in text and "no threshold, stop or rule was tuned" in text
