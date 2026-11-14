"""T-3588 (from the T-3358 review, F12): a My strategy lane alert took its grade from config/my_strategies.yaml while the
priority list ranked the same setup on the research library's grade, so one setup could say "Small edge" on its alert
and "No edge yet" on the list. One grade source now: the options lane reads the priority list's own setup_grades
(LaneDeps.grades) for the alert title, its lines and the Desk chip; a setup the library has not scored says Not graded.
Mocked library and settings, no network. Fails on the old code: the lane read Strategy.grade (the typed value)."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from backtest import research_rules as rr
from ideas.ideas import my_strategies as my, priority_list
from ideas.ideas.option_lane import live, runner

DAY = date(2026, 11, 16)


def _mine():
    loaded = my.parse_file()
    pick = tuple(s for s in loaded.live() if s.id in ("banknifty-breakdown-dema-15", "strong-running-trend"))
    return SimpleNamespace(live=lambda: pick, strategies=pick, enabled=True), pick


def test_the_lane_grade_word_is_the_library_grade_never_a_typed_one(monkeypatch):
    monkeypatch.setattr(my, "entry_window", lambda *a: None)
    settings, (bank, strong) = _mine()
    view = {"state": "OK", "session": "2026-11-13", "rules": [
        {"name": bank.family, "state": "OK", "tiers": {"day": {"tier": rr.NO_EDGE, "primary": {"n": 200, "mean": -0.1, "t": -1.0},
                                                                "forward": {}}}, "lines": {}}]}
    grades = priority_list.library_grades(settings, [], view)
    _, words = runner._mine_windows(settings, {}, DAY, grades)
    assert words == {bank.family: "No edge yet", strong.family: my.NOT_GRADED}   # old: both "Small edge" from the yaml
    _, none = runner._mine_windows(settings, {}, DAY, None)
    assert set(none.values()) == {my.NOT_GRADED}                                # a replay or a test: never an assumed grade


def test_the_live_lane_reads_the_priority_lists_grades_and_a_failed_read_still_alerts(monkeypatch):
    svc = SimpleNamespace(params=lambda: {"p": 1})
    monkeypatch.setattr(my, "load", lambda: "SETTINGS")
    monkeypatch.setattr(priority_list, "setup_grades", lambda s: {"MY_X": {"word": "Proven", "grade": rr.PROVEN}} if s == "SETTINGS" else {})
    assert live._configs(svc) == ({"p": 1}, "SETTINGS", {"MY_X": {"word": "Proven", "grade": rr.PROVEN}})

    def broken(_):
        raise OSError("ledger locked")
    monkeypatch.setattr(priority_list, "setup_grades", broken)
    assert live._configs(svc) == ({"p": 1}, "SETTINGS", None)                  # Not graded this close; the alert still goes
