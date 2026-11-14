"""T-3233 (owner 8 Nov 2026: "we should not target 100 % accuracy from these results but should look for an edge"; "put the edge ones in
the approved list too"): every live My strategy row carries its grade with its record, on the alert, the Desk's group line and the card;
the grade is one of the research library's tiers (backtest.research_rules, the one grader) and is re-read each night from the forward
record by the library's walk-forward rule. Old code: no row had a grade, an alert said nothing of an edge, the forward record had no t or
halves and nothing joined it to the backtest. Mocked data; nothing reads the network."""
from __future__ import annotations

import yaml

from backtest import research_rules as rr
from ideas import my_strategies_day as day
from ideas.alerts import signal_groups as sg
from ideas.ideas import my_strategies as my
from ideas.paper_ledger import PaperLedger
from ideas.tests.test_t3144_my_strategies import REAL, ledger_row, settings, strategy_raw

EDGE = {"late-day-index-calls", "strong-running-trend", "banknifty-breakdown-dema-15"}   # T-3237: its day choice beat moved sessions


def graded(tmp_path, grade=rr.NO_EDGE, line="+0.1 R on 10 trades, t 0.5"):
    return settings(tmp_path, strategy_raw(grade=grade, grade_line=line))


def forward(values, family="MY_TEST"):
    rows = [ledger_row(v, 100 * v, session=f"2026-11-{10 + i // 5:02d}", exit_at=f"2026-11-{10 + i // 5:02d}T10:{i % 60:02d}:00+05:30",
                       family=family) for i, v in enumerate(values)]
    return my.forward_results(rows).get(family)


# ── the file ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_every_live_row_states_a_library_tier_with_its_record_and_none_is_switched_off():
    loaded = my.load(REAL)
    assert loaded.problems == () and loaded.enabled and len(loaded.live()) == 22   # owner 12 Nov: dema-10-20-60-breakout off live (research)
    for s in loaded.live():
        assert s.grade in rr.TIERS and s.grade_line, s.id
    assert {s.id for s in loaded.live() if s.grade == rr.SMALL_EDGE} == EDGE
    assert {s.grade for s in loaded.live() if s.id not in EDGE} == {rr.NO_EDGE}   # labelled, still live (improve, never switch off)
    assert "luck" not in loaded.line   # each row's grade now says whether it beat the luck test


def test_one_grader_the_words_cover_exactly_the_library_tiers():
    assert set(my.GRADES) == set(rr.TIERS)


def test_a_small_edge_on_an_option_row_rests_on_the_index_move_not_the_modelled_premium():
    by = {s.id: s for s in my.load(REAL).live()}
    for key in EDGE:
        assert "on the index move after costs" in by[key].grade_line and "upper bound" in by[key].grade_line
    assert "NIFTY and BANKNIFTY only" in by["strong-running-trend"].grade_line   # it fires wider than where the edge was measured
    assert "upper bound, so it cannot make an edge by itself" in by["nifty-trend-puts-same-day"].grade_line


def test_a_wrong_grade_or_a_grade_without_its_record_leaves_that_row_out_and_says_why(tmp_path):
    bad = settings(tmp_path, strategy_raw(grade="EDGY", grade_line="x"), strategy_raw(family="MY_TWO", grade=rr.SMALL_EDGE))
    assert bad.strategies == () and len(bad.problems) == 2
    assert "grade" in bad.problems[0] and "grade_line" in bad.problems[1]


# ── the alert, the Desk, the card ──────────────────────────────────────────────────────────────────────────────────
def test_the_alert_says_the_grade_with_its_record_right_after_the_setup_name(tmp_path):
    s = graded(tmp_path, grade=rr.SMALL_EDGE, line="+0.09 % a night on 630, t 2.9").strategies[0]
    lines = my.alert_lines(my.detail_of(s, "My line"))
    assert lines[:3] == ["My line", "Strategy: Test cross", "Small edge: +0.09 % a night on 630, t 2.9"]
    no = graded(tmp_path, line="-0.2 R on 200, t -3").strategies[0]
    assert "No edge yet: -0.2 R on 200, t -3" in my.alert_lines(my.detail_of(no, "My line"))


def test_the_group_line_names_each_setup_with_its_grade_word(tmp_path):
    s = graded(tmp_path, grade=rr.SMALL_EDGE, line="x").strategies[0]
    detail = {**my.detail_of(s, "L"), "weight": "Mostly the market's overnight rise"}
    assert sg.setup_of({"detail": {my.DETAIL_KEY: detail}})["weight"] == "Small edge · Mostly the market's overnight rise"
    old = {"family": "MY_OLD", "name": "Old", "weight": "One month only"}   # an idea stamped before grades
    assert sg.setup_of({"detail": {my.DETAIL_KEY: old}})["weight"] == "One month only"


def test_the_card_carries_the_grade_and_the_forward_line(tmp_path, monkeypatch):
    from ideas.backtest_view import my_view as view   # T-3273: the prepared Backtest view builds the My strategies tab
    monkeypatch.setenv(my.CONFIG_ENV, str(REAL))
    body = view(PaperLedger(tmp_path / "none.sqlite3"), {})
    one = next(r for r in body["strategies"] if r["id"] == "late-day-index-calls")
    assert one["grade"] == rr.SMALL_EDGE and one["grade_label"].startswith("Small edge: on the index move")
    assert one["grade_forward"] == f"Going forward: 0 trades with a recorded quote; {rr.MIN_N} are needed before that record can move the grade."
    assert all(r["grade_label"] for r in body["strategies"])


def test_the_grade_changes_no_order_or_rank():
    from ideas.ideas import idea_rank
    assert not {"grade", "grade_line", "grade_word"} & set(idea_rank.INPUTS)


# ── forward record and the nightly re-read ─────────────────────────────────────────────────────────────────────────
def test_the_forward_record_has_its_t_and_its_two_halves_in_time_order():
    f = forward([-1.0, -1.0, 1.0, 1.0, 1.0, 1.0])
    assert f["trades"] == 6 and f["halves"] == [-0.333, 1.0] and abs(f["t"] - 0.79) < 0.01
    assert forward([0.5])["t"] is None and forward([0.5])["halves"] is None


def test_too_few_forward_trades_leave_the_backtest_grade_and_say_how_many_are_needed(tmp_path):
    rule = graded(tmp_path, grade=rr.SMALL_EDGE)
    g = my.grade_now(rule.strategies[0], forward([-1.0] * (rr.MIN_N - 1)))
    assert g["grade"] == rr.SMALL_EDGE and not g["moved"] and f"{rr.MIN_N - 1} trades" in g["forward"]


def test_a_forward_record_at_or_below_zero_lowers_the_grade_one_tier_without_switching_it_off(tmp_path):
    rule = graded(tmp_path, grade=rr.SMALL_EDGE)
    g = my.grade_now(rule.strategies[0], forward([-1.0, -0.5, -0.8, 0.2] * 10))
    assert g["grade"] == rr.NO_EDGE and g["moved"] and g["label"].startswith("No edge yet: ") and "one grade lower" in g["forward"]
    assert rule.strategies[0].enabled
    proven = graded(tmp_path, grade=rr.PROVEN)
    assert my.grade_now(proven.strategies[0], forward([0.0] * rr.MIN_N))["grade"] == rr.SMALL_EDGE   # one step, as the library


def test_a_good_forward_record_never_raises_a_grade_by_itself(tmp_path):
    no = graded(tmp_path)
    g = my.grade_now(no.strategies[0], forward([0.6, 0.4, 0.8, -0.2, 0.5] * 8))
    assert g["grade"] == rr.NO_EDGE and not g["moved"] and "does not move it" in g["forward"]


def test_the_night_job_stores_each_setups_grade_from_the_whole_record(tmp_path):
    rule = graded(tmp_path, grade=rr.SMALL_EDGE)
    rows = [ledger_row(-1.0, -100, session=f"2026-11-{10 + i // 10:02d}", exit_at=f"t{i:03d}") for i in range(rr.MIN_N + 5)]
    out = day.grades(rule, rows)
    assert out["MY_TEST"]["grade"] == rr.NO_EDGE and out["MY_TEST"]["moved"] is True


def test_the_night_job_reads_no_row_before_the_ledger_exists(tmp_path):
    assert day.ledger_rows(PaperLedger(tmp_path / "ledger.sqlite3")) == []


def test_the_real_rows_keep_their_grade_on_an_empty_record():
    loaded = my.load(REAL)
    out = day.grades(loaded, [])
    assert {k for k, g in out.items() if g["grade"] == rr.SMALL_EDGE} == {s.family for s in loaded.live() if s.id in EDGE}
    assert not any(g["moved"] for g in out.values())


def test_every_live_row_of_the_file_and_no_research_row_is_graded():
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    assert all(("grade" in r) == (r["status"] == "live") for r in data["strategies"])


def test_strong_running_trend_watches_every_index_and_says_where_its_edge_was_measured():
    """Owner 8 Nov 2026: its small edge was measured on NIFTY and BANKNIFTY only. Owner 13 Nov 2026 (T-3471): it watches
    every index, and the note says where the edge was not measured."""
    import yaml
    from pathlib import Path
    rows = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "my_strategies.yaml").read_text(encoding="utf-8"))
    row = next(r for r in rows["strategies"] if r["id"] == "strong-running-trend")
    assert sorted(row["watchlist"]) == sorted(["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"])
    assert row["grade"] == "SMALL EDGE"
    assert "FINNIFTY and MIDCPNIFTY lost" in row["live_note"] and "not tested" in row["live_note"]
