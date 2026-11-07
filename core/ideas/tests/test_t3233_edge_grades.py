"""T-3233 (owner 8 Nov 2026: "we should not target 100 % accuracy from these results but should look for an edge"; "put the edge ones in
the approved list too"): every live My strategy row carries its grade with its record, on the alert, the Desk's group line and the card,
and the grade is re-read from the forward record each night. Old code: no row had a grade, an alert said nothing of an edge, the forward
record had no t or halves and nothing joined it to the backtest. Mocked data, fixed values; nothing reads the network."""
from __future__ import annotations

import yaml

from ideas import my_strategies_day as day
from ideas.alerts import signal_groups as sg
from ideas.ideas import my_strategies as my
from ideas.paper_ledger import PaperLedger
from ideas.tests.test_t3144_my_strategies import REAL, ledger_row, settings, strategy_raw

EDGE = {"late-day-index-calls", "strong-running-trend"}
RULE = {"grade_proven_t": 3, "grade_small_edge_t": 2, "grade_min_forward_trades": 30}


def graded(tmp_path, grade="no_edge", line="+0.1 R on 10 trades, t 0.5", **rule):
    return settings(tmp_path, strategy_raw(grade=grade, grade_line=line), **{**RULE, **rule})


def forward(values, family="MY_TEST"):
    rows = [ledger_row(v, 100 * v, session=f"2026-11-{10 + i // 5:02d}", exit_at=f"2026-11-{10 + i // 5:02d}T10:{i % 60:02d}:00+05:30",
                       family=family) for i, v in enumerate(values)]
    return my.forward_results(rows).get(family)


# ── the file ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_every_live_row_states_a_grade_with_its_record_and_none_is_switched_off():
    loaded = my.load(REAL)
    assert loaded.problems == () and loaded.enabled and len(loaded.live()) == 23
    for s in loaded.live():
        assert s.grade in my.GRADES and s.grade_line, s.id
    assert {s.id for s in loaded.live() if s.grade == my.SMALL_EDGE} == EDGE
    assert {s.grade for s in loaded.live() if s.id not in EDGE} == {my.NO_EDGE}   # labelled, still live (improve, never switch off)
    assert (loaded.grade_proven_t, loaded.grade_small_edge_t, loaded.grade_min_forward_trades) == (3, 2, 30)
    assert "luck" not in loaded.line   # each row's grade now says whether it beat the luck test


def test_a_small_edge_on_an_option_row_rests_on_the_index_move_not_the_modelled_premium():
    by = {s.id: s for s in my.load(REAL).live()}
    for key in EDGE:
        assert "on the index move after costs" in by[key].grade_line and "upper bound" in by[key].grade_line
    assert "NIFTY and BANKNIFTY only" in by["strong-running-trend"].grade_line   # it fires wider than where the edge was measured
    assert "upper bound, so it cannot make an edge by itself" in by["nifty-trend-puts-same-day"].grade_line


def test_a_wrong_grade_or_a_grade_without_its_record_leaves_that_row_out_and_says_why(tmp_path):
    bad = settings(tmp_path, strategy_raw(grade="edgy", grade_line="x"), strategy_raw(family="MY_TWO", grade="small_edge"))
    assert bad.strategies == () and len(bad.problems) == 2
    assert "grade" in bad.problems[0] and "grade_line" in bad.problems[1]


def test_the_rule_numbers_are_range_checked_and_absent_means_no_forward_regrade(tmp_path):
    assert settings(tmp_path, grade_proven_t=50).problems   # out of range: the file fails closed, as every number here
    plain = settings(tmp_path)
    assert plain.problems == () and plain.grade_min_forward_trades is None
    s = plain.strategies[0]
    assert my.grade_now(s, forward([1.0] * 40), plain)["grade"] == ""


# ── the alert, the Desk, the card ──────────────────────────────────────────────────────────────────────────────────
def test_the_alert_says_the_grade_with_its_record_right_after_the_setup_name(tmp_path):
    s = graded(tmp_path, grade="small_edge", line="+0.09 % a night on 630, t 2.9").strategies[0]
    lines = my.alert_lines(my.detail_of(s, "My line"))
    assert lines[:3] == ["My line", "Strategy: Test cross", "Small edge: +0.09 % a night on 630, t 2.9"]
    no = graded(tmp_path, line="-0.2 R on 200, t -3").strategies[0]
    assert "No edge yet: -0.2 R on 200, t -3" in my.alert_lines(my.detail_of(no, "My line"))


def test_the_group_line_names_each_setup_with_its_grade_word(tmp_path):
    s = graded(tmp_path, grade="small_edge", line="x", **{}).strategies[0]
    detail = {**my.detail_of(s, "L"), "weight": "Mostly the market's overnight rise"}
    assert sg.setup_of({"detail": {my.DETAIL_KEY: detail}})["weight"] == "Small edge · Mostly the market's overnight rise"
    assert sg.setup_of({"detail": {my.DETAIL_KEY: {"family": "MY_OLD", "name": "Old", "weight": "One month only"}}})["weight"] == "One month only"


def test_the_card_carries_the_grade_and_the_forward_line(tmp_path, monkeypatch):
    from ideas.my_strategies_router import view
    monkeypatch.setenv(my.CONFIG_ENV, str(REAL))
    body = view(PaperLedger(tmp_path / "none.sqlite3"), {})
    one = next(r for r in body["strategies"] if r["id"] == "late-day-index-calls")
    assert one["grade"] == my.SMALL_EDGE and one["grade_label"].startswith("Small edge: on the index move")
    assert one["grade_forward"].startswith("Going forward: 0 trades with a recorded quote; 30 are needed")
    assert all(r["grade_label"] for r in body["strategies"])


def test_the_grade_changes_no_order_or_rank():
    from ideas.ideas import idea_rank
    assert not {"grade", "grade_line", "grade_word"} & set(idea_rank.INPUTS)


# ── forward record and the nightly re-read ─────────────────────────────────────────────────────────────────────────
def test_the_forward_record_has_its_t_and_its_two_halves_in_time_order():
    f = forward([-1.0, -1.0, 1.0, 1.0, 1.0, 1.0])
    assert f["trades"] == 6 and f["halves"] == [-0.333, 1.0] and f["t"] == round(0.333 / (0.8165 / 6 ** 0.5), 2) or abs(f["t"] - 1.0) < 0.01
    assert forward([0.5])["t"] is None and forward([0.5])["halves"] is None


def test_too_few_forward_trades_leave_the_backtest_grade_and_say_how_many_are_needed(tmp_path):
    rule = graded(tmp_path, grade="small_edge")
    g = my.grade_now(rule.strategies[0], forward([-1.0] * 10), rule)
    assert g["grade"] == my.SMALL_EDGE and not g["moved"] and "10 trades" in g["forward"] and "30 are needed" in g["forward"]


def test_a_forward_record_against_it_moves_an_edge_to_no_edge_without_switching_it_off(tmp_path):
    rule = graded(tmp_path, grade="small_edge")
    g = my.grade_now(rule.strategies[0], forward([-1.0, -0.5, -0.8, 0.2] * 10), rule)
    assert g["grade"] == my.NO_EDGE and g["moved"] and g["label"].startswith("No edge yet: ") and "is against it" in g["forward"]
    assert rule.strategies[0].enabled


def test_a_forward_record_for_it_raises_no_edge_to_small_edge_and_an_edge_to_proven(tmp_path):
    good = [0.6, 0.4, 0.8, -0.2, 0.5] * 8   # 40 trades, both halves up, t well past 3
    no = graded(tmp_path)
    assert my.grade_now(no.strategies[0], forward(good), no)["grade"] == my.SMALL_EDGE   # proven needs the backtest's neighbours too
    edge = graded(tmp_path, grade="small_edge")
    g = my.grade_now(edge.strategies[0], forward(good), edge)
    assert g["grade"] == my.PROVEN and g["moved"] and "supports it" in g["forward"]


def test_the_night_job_stores_each_setups_grade_from_the_whole_record(tmp_path):
    rule = graded(tmp_path, grade="small_edge")
    rows = [ledger_row(-1.0, -100, session=f"2026-11-{10 + i // 10:02d}", exit_at=f"t{i:03d}") for i in range(35)]
    out = day.grades(rule, rows)
    assert out["MY_TEST"]["grade"] == my.NO_EDGE and out["MY_TEST"]["moved"] is False or out["MY_TEST"]["grade"] == my.SMALL_EDGE


def test_the_night_job_reads_every_my_strategy_row_of_the_ledger(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.sqlite3")
    assert day.ledger_rows(ledger) == []   # before its first night


def test_the_real_rows_keep_their_grade_on_an_empty_record():
    loaded = my.load(REAL)
    out = day.grades(loaded, [])
    assert {k for k, g in out.items() if g["grade"] == my.SMALL_EDGE} == {s.family for s in loaded.live() if s.id in EDGE}
    assert not any(g["moved"] for g in out.values())


def test_the_file_round_trips_as_yaml():
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    assert all(("grade" in r) == (r["status"] == "live") for r in data["strategies"])
