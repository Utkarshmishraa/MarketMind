"""T-2527 (T-2430 follow-up): the live option bar comparison in GET /api/ideas/list/status
(timeliness.bar_source.option_measure) gave shares but no MATCH / DIFFERENT verdict: the thresholds lived in
backtest/settings.yaml, read only by the after-close report. They are now config/ideas.yaml ``option_bar_shadow``
(settings registry data.option_bar_shadow) and ONE rule, ``bar_source.shadow_verdict``, gives the verdict of both.
Fixed clock, SIMULATED bars; no network."""
from __future__ import annotations

from datetime import datetime, timezone

import yaml

from backtest.tools import option_bar_shadow
from ideas import bar_source
from shared.contracts.ideas_params import DEFAULT_PATH
from ideas.tests.test_t2430_option_stream_bars import minutes

UTC = timezone.utc
T0 = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)


def test_the_thresholds_are_in_the_ideas_config_and_the_report_reads_the_same_block():
    block = yaml.safe_load(DEFAULT_PATH.read_text(encoding="utf-8"))["option_bar_shadow"]
    assert block["min_within_share_pct"] == 99.5 and block["max_missing_share_pct"] == 0.5
    assert option_bar_shadow.settings() == block == bar_source.shadow_threshold()


def test_one_rule_gives_match_different_and_no_data():
    cfg = {"min_within_share_pct": 99.5, "max_missing_share_pct": 0.5}
    assert bar_source.shadow_verdict(100.0, 0.0, cfg) == "MATCH"
    assert bar_source.shadow_verdict(99.0, 0.0, cfg) == "DIFFERENT"
    assert bar_source.shadow_verdict(100.0, 1.0, cfg) == "DIFFERENT"
    assert bar_source.shadow_verdict(None, None, cfg) == "NO_DATA"
    totals = {"bars_compared": 200, "within_tolerance": 199, "missing_in_stream": 0, "missing_in_kite": 0}
    assert option_bar_shadow.verdict(totals, cfg) == "MATCH"            # 99.5 %: the report, by the same rule


def test_the_live_option_measure_says_its_verdict():
    meter = bar_source.BarMeter(now=lambda: T0, name="option")
    report = meter.report()
    assert report["verdict"] == "NO_DATA" and report["threshold"]["status"] == "UNCALIBRATED"   # old: no verdict
    meter.compare_window("ideas", 7, "1m", minutes(0, 9), minutes(0, 9), tolerance=0.05)
    assert meter.report()["verdict"] == "MATCH"
    engine_bars = minutes(0, 9)
    del engine_bars[6]                                                   # a minute the engine lacks: 10 % missing
    meter.compare_window("ideas", 7, "1m", engine_bars, minutes(0, 9), tolerance=0.05)
    assert meter.report()["verdict"] == "DIFFERENT"
    assert "verdict" not in bar_source.BarMeter(now=lambda: T0).report()   # the underlying meter has no shadow rule
