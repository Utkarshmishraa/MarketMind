"""T-2447 (owner 30 Oct: Backtest answer first): the page answer names the exit its figures judge (T-2421), from the one
switch (backtest_gate.judged_exit_words), so the summary can say "judged on the managed exit" next to the figures.
SIMULATED cells and trades on a fixed calendar (the T-2362 harness); no clock, no network."""
from __future__ import annotations

from orchestrator import backtest_summary as bs
from orchestrator.ideas import backtest_gate
from orchestrator.tests.test_t2362_backtest_families_kept import _setup


def test_the_page_answer_names_the_judged_exit(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(backtest_gate, "judged_exit_words", lambda: "managed exit")
    body = bs.page_summary()
    assert body["state"] == "OK"
    assert body["judged_exit"] == "managed exit", "old answer did not say which exit the figures judge"


def test_the_words_come_from_the_one_switch(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(backtest_gate, "judged_exit_words", lambda: "T1 or stop")
    assert bs.page_summary()["judged_exit"] == "T1 or stop"
