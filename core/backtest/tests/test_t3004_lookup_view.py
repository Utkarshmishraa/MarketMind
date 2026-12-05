"""T-3004: the jobs loop writes the backtest lookup view; the ideas service reads it fail closed (shared.contracts).

Old code: the ideas service imported backtest.core.lookup in-process (picks, card annotation). Now the jobs side
writes ``backtest/lookup_view.json`` from stats.json and the reader answers the same block from it. SIMULATED stats.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from backtest.core import load_config, lookup
from backtest.core import stats as stats_module
from shared.contracts import backtest_lookup as contract

SUMMARY = {"n": 5, "t1_rate": 0.4, "expectancy_rupees": 12.5, "not_a_card_field": 1}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("MM_BACKTEST_DATA_DIR", str(tmp_path))
    config = load_config()
    path = lookup.stats_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(), "config_version": config["config_version"],
        "evidence_fingerprint": stats_module.current_fingerprint(config), "layers": {"MODELLED|5minute": {"x": 1}},
        "symbols": {"AAA": {"STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": SUMMARY, "holdout": None}}}},
        "universe": {"STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": SUMMARY}}},
        "not_evaluated": {"rows": [{"layer": "MODELLED", "symbol": "AAA", "sessions": 2},
                                   {"layer": "OTHER", "symbol": "AAA"}]}}), encoding="utf-8")
    lookup._written.clear()
    return tmp_path


def test_data_root_prefers_current_name_and_falls_back_to_legacy_name(tmp_path, monkeypatch):
    current = tmp_path / "current"
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("MM_BACKTEST_DATA_DIR", str(current))
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(legacy))
    assert contract.data_root() == current

    monkeypatch.delenv("MM_BACKTEST_DATA_DIR")
    assert contract.data_root() == legacy


def test_the_written_view_answers_what_the_in_process_lookup_answers(root):
    assert lookup.write_view() == contract.view_path(root)
    read = contract.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION")
    assert read["status"] == "OK" and read["primary"] == "MODELLED|5minute"
    assert read == lookup.backtest_for("AAA", "STAGED_BREAKOUT", "CE", "OPTION")
    dev = read["layers"]["MODELLED|5minute"]["symbol"]["development"]
    assert "not_a_card_field" not in dev and dev["n"] == 5
    assert isinstance(dev["baseline"], dict) and dev["baseline"]["n"] == 5   # a legacy summary gets its block
    assert read["not_evaluated"] == [{"layer": "MODELLED", "symbol": "AAA", "sessions": 2}]


def test_the_view_is_rewritten_only_when_its_source_changes(root):
    target = lookup.write_view()
    target.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
    marker = target.stat().st_mtime_ns
    lookup.write_view()
    assert target.stat().st_mtime_ns == marker                              # unchanged source: not rewritten
    stats_path = lookup.stats_path(load_config())
    stats_path.write_text(stats_path.read_text(encoding="utf-8").replace('"AAA"', '"BBB"'), encoding="utf-8")
    lookup.write_view()
    assert contract.backtest_for("BBB", "STAGED_BREAKOUT", "CE")["primary"] == "MODELLED|5minute"


def test_the_reader_fails_closed(root):
    missing = contract.backtest_for("AAA", "STAGED_BREAKOUT", "CE")
    assert missing["status"] == "UNAVAILABLE" and "no backtest lookup file" in missing["reason"]
    target = lookup.write_view()
    target.write_text("{half", encoding="utf-8")
    assert "could not be read" in contract.backtest_for("AAA", "STAGED_BREAKOUT", "CE")["reason"]
    view = lookup.record()
    for bad in ({**view, "schema": 99}, {**view, "inputs_sha256": "other-settings"}):
        target.write_text(json.dumps(bad), encoding="utf-8")
        got = contract.backtest_for("AAA", "STAGED_BREAKOUT", "CE")
        assert got["status"] == "UNAVAILABLE" and "other backtest settings" in got["reason"] and not got["layers"]


def test_no_statistics_reads_unavailable(root):
    lookup.stats_path(load_config()).unlink()
    lookup.write_view()
    got = contract.backtest_for("AAA", "STAGED_BREAKOUT", "CE")
    assert got["status"] == "UNAVAILABLE" and "no backtest statistics yet" in got["reason"]
