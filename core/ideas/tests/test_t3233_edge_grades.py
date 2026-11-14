"""T-3233 (owner 8 Nov 2026: "we should not target 100 % accuracy from these results but should look for an edge"; "put the edge ones in
the approved list too"): every live My strategy row carries its grade with its record, on the alert, the Desk's group line and the card;
the grade is one of the research library's tiers (backtest.research_rules, the one grader) joined to the forward record by the library's
walk-forward rule. T-3588 (14 Nov 2026): that grade is the library's own night tier (my_strategies.library_grade, what the priority list
ranks on); the hand-typed grade of config/my_strategies.yaml is retired and a row that still carries one is refused. Mocked data; nothing
reads the network. Fails on the old code: the file carried grades, detail_of took no library grade and the night stored the typed one."""
from __future__ import annotations

import yaml

from backtest import research_rules as rr
from ideas import my_strategies_day as day
from ideas.alerts import signal_groups as sg
from ideas.ideas import my_strategies as my, priority_list
from ideas.paper_ledger import PaperLedger
from ideas.tests.test_t3144_my_strategies import REAL, ledger_row, settings, strategy_raw


def library(tiers: dict[str, str], t: float = 2.9, n: int = 630, mean: float = 0.09) -> dict:
    """A research library view (backtest.research_rules.view shape) grading each family with its tier."""
    return {"state": "OK", "session": "2026-11-13", "rules": [
        {"name": fam, "state": "OK", "tiers": {"day": {"tier": tier, "primary": {"n": n, "mean": mean, "t": t}, "forward": {}}}, "lines": {}}
        for fam, tier in tiers.items()]}


def graded(tier: str, fwd: dict | None = None, family: str = "MY_TEST") -> dict:
    return my.library_grade(my.nightly_of(family, library({family: tier})), fwd)


def forward(values, family="MY_TEST"):
    rows = [ledger_row(v, 100 * v, session=f"2026-11-{10 + i // 5:02d}", exit_at=f"2026-11-{10 + i // 5:02d}T10:{i % 60:02d}:00+05:30",
                       family=family) for i, v in enumerate(values)]
    return my.forward_results(rows).get(family)


# ── the file: no grade of its own ───────────────────────────────────────────────────────────────────────────────────
def test_the_setups_file_carries_no_grade_and_every_live_row_stays_live():
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    assert not any(my.RETIRED_KEYS & set(r) for r in data["strategies"])
    loaded = my.load(REAL)
    assert loaded.problems == () and loaded.enabled and len(loaded.live()) == 22   # owner 12 Nov: dema-10-20-60-breakout off live (research)
    assert "luck" not in loaded.line


def test_one_grader_the_words_cover_exactly_the_library_tiers():
    assert set(my.GRADES) == set(rr.TIERS)


def test_a_row_with_a_typed_grade_is_refused_and_says_why(tmp_path):
    bad = settings(tmp_path, strategy_raw(grade=rr.SMALL_EDGE), strategy_raw(family="MY_TWO", grade_line="x"))
    assert bad.strategies == () and len(bad.problems) == 2
    assert all("research library grades each setup" in p for p in bad.problems)


# ── the alert, the Desk, the card ──────────────────────────────────────────────────────────────────────────────────
def test_the_alert_says_the_library_grade_with_its_record_right_after_the_setup_name(tmp_path):
    s = settings(tmp_path).strategies[0]
    lines = my.alert_lines(my.detail_of(s, "My line", graded(rr.SMALL_EDGE)))
    assert lines[:2] == ["My line", "Strategy: Test cross"]
    assert lines[2] == "Small edge: research library (2026-11-13): 630 signals, +0.090 % a trade after costs, t 2.9"
    assert "No edge yet: research library" in my.alert_lines(my.detail_of(s, "My line", graded(rr.NO_EDGE)))[2]
    assert my.alert_lines(my.detail_of(s, "My line"))[2:] == []   # not scored by the library: no grade line, never an assumed one


def test_the_group_line_names_each_setup_with_its_grade_word(tmp_path):
    s = settings(tmp_path).strategies[0]
    detail = {**my.detail_of(s, "L", graded(rr.SMALL_EDGE)), "weight": "Mostly the market's overnight rise"}
    assert sg.setup_of({"detail": {my.DETAIL_KEY: detail}})["weight"] == "Small edge · Mostly the market's overnight rise"
    old = {"family": "MY_OLD", "name": "Old", "weight": "One month only"}   # an idea stamped before grades
    assert sg.setup_of({"detail": {my.DETAIL_KEY: old}})["weight"] == "One month only"


def test_the_card_carries_the_library_grade_and_the_forward_line(tmp_path, monkeypatch):
    from ideas.backtest_view import my_view as view   # T-3273: the prepared Backtest view builds the My strategies tab
    monkeypatch.setenv(my.CONFIG_ENV, str(REAL))
    monkeypatch.setattr(my.rr, "view", lambda: library({"MY_LATE_DAY_INDEX_CALLS": rr.SMALL_EDGE}))
    body = view(PaperLedger(tmp_path / "none.sqlite3"), {})
    one = next(r for r in body["strategies"] if r["id"] == "late-day-index-calls")
    assert one["grade"] == rr.SMALL_EDGE and one["grade_label"].startswith("Small edge: research library")
    assert one["grade_forward"] == f"Going forward: 0 trades with a recorded quote; {rr.MIN_N} are needed before that record can move the grade."
    other = next(r for r in body["strategies"] if r["id"] == "strong-running-trend")
    assert other["grade"] == "" and other["grade_label"] == ""   # the library has not scored it: not graded (old: the typed SMALL EDGE)


def test_the_grade_changes_no_order_or_rank():
    from ideas.ideas import idea_rank
    assert not {"grade", "grade_line", "grade_word"} & set(idea_rank.INPUTS)


# ── forward record and the nightly re-read ─────────────────────────────────────────────────────────────────────────
def test_the_forward_record_has_its_t_and_its_two_halves_in_time_order():
    f = forward([-1.0, -1.0, 1.0, 1.0, 1.0, 1.0])
    assert f["trades"] == 6 and f["halves"] == [-0.333, 1.0] and abs(f["t"] - 0.79) < 0.01
    assert forward([0.5])["t"] is None and forward([0.5])["halves"] is None


def test_too_few_forward_trades_leave_the_library_grade_and_say_how_many_are_needed():
    g = graded(rr.SMALL_EDGE, forward([-1.0] * (rr.MIN_N - 1)))
    assert g["grade"] == rr.SMALL_EDGE and not g["moved"] and f"{rr.MIN_N - 1} trades" in g["forward"]


def test_a_forward_record_at_or_below_zero_lowers_the_grade_one_tier():
    g = graded(rr.SMALL_EDGE, forward([-1.0, -0.5, -0.8, 0.2] * 10))
    assert g["grade"] == rr.NO_EDGE and g["moved"] and g["label"].startswith("No edge yet: ") and "one grade lower" in g["forward"]
    assert graded(rr.PROVEN, forward([0.0] * rr.MIN_N))["grade"] == rr.SMALL_EDGE   # one step, as the library


def test_a_good_forward_record_never_raises_a_grade_by_itself():
    g = graded(rr.NO_EDGE, forward([0.6, 0.4, 0.8, -0.2, 0.5] * 8))
    assert g["grade"] == rr.NO_EDGE and not g["moved"] and "does not move it" in g["forward"]


def test_the_night_job_stores_each_setups_library_grade_from_the_whole_record(tmp_path):
    rule = settings(tmp_path)
    rows = [ledger_row(-1.0, -100, session=f"2026-11-{10 + i // 10:02d}", exit_at=f"t{i:03d}") for i in range(rr.MIN_N + 5)]
    out = priority_list.library_grades(rule, rows, library({"MY_TEST": rr.SMALL_EDGE}))
    assert out["MY_TEST"]["grade"] == rr.NO_EDGE and out["MY_TEST"]["moved"] is True
    assert not hasattr(day, "grades")   # retired: the night reads the priority list's one grade function


def test_the_night_job_reads_no_row_before_the_ledger_exists(tmp_path):
    assert day.ledger_rows(PaperLedger(tmp_path / "ledger.sqlite3")) == []


def test_strong_running_trend_watches_every_index_and_says_where_its_edge_was_measured():
    """Owner 8 Nov 2026: its small edge was measured on NIFTY and BANKNIFTY only. Owner 13 Nov 2026 (T-3471): it watches
    every index, and the note says where the edge was not measured."""
    rows = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    row = next(r for r in rows["strategies"] if r["id"] == "strong-running-trend")
    assert sorted(row["watchlist"]) == sorted(["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"])
    assert "FINNIFTY and MIDCPNIFTY lost" in row["live_note"] and "not tested" in row["live_note"]
