"""T-889: an unreadable risk.yaml never releases ideas through the backtest gate. store.backtest_screen and
index_plan_policy fail CLOSED like enforce_mode() (T-878): last known mode enforce, or never read -> hold / info_only;
last known off / shadow -> unchanged (no holds). SIMULATED ideas only."""
from __future__ import annotations

import pytest

from orchestrator.ideas import backtest_gate
from orchestrator.tests.test_backtest_gate import gate_root, idea, live_store  # noqa: F401


def _unreadable(monkeypatch, last_mode):
    def boom():
        raise OSError("risk.yaml unreadable (simulated)")
    monkeypatch.setattr(backtest_gate, "load_settings", boom)
    monkeypatch.setattr(backtest_gate, "_last_mode", last_mode)


@pytest.mark.parametrize("last_mode", [None, "enforce"])
def test_unreadable_config_holds_new_entry_events(tmp_path, gate_root, monkeypatch, last_mode):  # noqa: F811
    _unreadable(monkeypatch, last_mode)
    store = live_store(tmp_path / "live.sqlite3")
    screen = store.backtest_screen([idea("STAGED_BREAKDOWN", "PE", idea_id="u1")])
    assert screen.enforce is True and screen.held_ideas == {"u1"}


def test_unreadable_config_after_shadow_keeps_shadow_routing(tmp_path, gate_root, monkeypatch):  # noqa: F811
    _unreadable(monkeypatch, "shadow")
    store = live_store(tmp_path / "live.sqlite3")
    screen = store.backtest_screen([idea("STAGED_BREAKDOWN", "PE", idea_id="u2")])
    assert screen.enforce is False and not screen.held_ideas


@pytest.mark.parametrize("last_mode,expected", [(None, "info_only"), ("enforce", "info_only"), ("shadow", None)])
def test_index_plan_policy_fails_closed(monkeypatch, last_mode, expected):
    _unreadable(monkeypatch, last_mode)
    assert backtest_gate.index_plan_policy() == expected
