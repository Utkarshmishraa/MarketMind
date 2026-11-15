"""T-3442 (owner 13 Nov 2026: retune, never drop): the pre-registered retune search as research library rows (backtest/tools/retune_search.py,
studies/research_rules_t3442_retune.yaml). The night's budget fix (one unfinished row no longer stops the library) is now the T-3634 schedule
(backtest/research/night_work.py, test_t3634_research_night_work.py).

Fails on the old code: retune_search.py and the registry part did not exist. Mocked day bars and a fixed session; no Kite, no data root.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backtest import research_rules as rr
from backtest.tools import once_confirm as oc
from backtest.tools import retune_search as rs


def _bars(first: date, closes: list[float]) -> list:
    out, day = [], first
    for c in closes:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        out.append(SimpleNamespace(session=day, open=c, high=c * 1.01, low=c * 0.99, close=c, volume=1000))
        day += timedelta(days=1)
    return out


def test_every_preregistered_row_is_one_registry_row_and_checks():
    rows = {r["name"]: r for r in rr.load_registry()["rules"] if r["detector"].startswith("backtest.tools.retune_search:")}
    assert set(rows) == set(rs.SPECS)
    for row in rows.values():
        rr.check_row(row)
        assert row["status"] == rr.STATUS and rr.declared_tries(row)
        assert not row["name"].startswith("MY_"), "a retune row is research, never a live-alert row"
    tries = rs.total_tries()
    assert tries["rows"] == len(rs.SPECS) and tries["total"] == tries["development"] + tries["forward"] + tries["confirmation_max"]
    # a rule row and its control share every line, so each rule line shows its edge over plain entering
    rule, control = rows["RETUNE_XO_EMA_9_20_INDEX"], rows["CONTROL_RETUNE_INDEX"]
    assert rr.control_key(rule) == rr.control_key(control)
    assert {line for line, _ in rr.declared_tries(control)} == {line for line, _ in rr.declared_tries(rule)}


def test_selection_never_scores_past_2021_and_the_confirmation_reads_only_its_picks():
    bars = _bars(date(2021, 6, 1), [100 + (i % 7) for i in range(300)])
    spec = rs.SPECS["CONTROL_RETUNE_INDEX"]
    fn = getattr(rs, "control_retune_index")
    kind = lambda d: "RANGE"   # noqa: E731
    sel = fn(rr.RuleInput("NIFTY 50", bars, params={}, market_type=kind))
    assert sel and max(ev["signal_day"] for ev in sel) <= rs.SELECTION_END
    line = sel[0]["line"]
    conf = fn(rr.RuleInput("NIFTY 50", bars, params={rs.CONFIRM_KEY: [line]}, market_type=kind))
    assert conf and min(ev["signal_day"] for ev in conf) >= rs.OOS_FROM
    assert {ev["line"] for ev in conf} == {line} and {ev["reading"] for ev in conf} == {rr.PRIMARY}
    first = date(2022, 3, 1)
    fwd = fn(rr.RuleInput("NIFTY 50", bars, first_signal=first, readings=rr.PRIMARY, params={}, market_type=kind))
    assert fwd and min(ev["signal_day"] for ev in fwd) >= first.isoformat()
    assert spec["signal"]["signal"] == "control"


def test_a_development_run_with_a_warm_up_still_grades_the_selection_span_only():
    """T-3620: development_input sets first_signal after the row's warm-up (T-3456) with readings "all"; the old phase() took that for a
    forward run and kept every development signal, 2022-24 confirmation span included."""
    bars = _bars(date(2021, 6, 1), [100 + (i % 7) for i in range(300)])
    inp = rr.RuleInput("NIFTY 50", bars, first_signal=date(2021, 7, 1), readings="all", params={}, market_type=lambda d: "RANGE")
    assert rs.phase(inp) == ("selection", None)
    dev = rs.control_retune_index(inp)
    assert dev and max(ev["signal_day"] for ev in dev) <= rs.SELECTION_END
    assert min(ev["signal_day"] for ev in dev) >= "2021-07-01"


def test_the_stop_exits_at_its_level_and_a_gap_through_it_at_the_open():
    up = _bars(date(2021, 1, 4), [100, 100, 100, 100])
    up[2] = SimpleNamespace(session=up[2].session, open=100, high=101, low=97, close=99, volume=1)
    gross, outcome, entry = rs.walk(up, 0, 1, 2.0, 3, [1.0] * 4)
    assert (outcome, entry) == ("STOP", 100) and gross == pytest.approx(-2.0)
    gap = _bars(date(2021, 1, 4), [100, 100, 95, 95])
    gross, outcome, _ = rs.walk(gap, 0, 1, 2.0, 3, [1.0] * 4)
    assert outcome == "STOP_GAP" and gross == pytest.approx(-5.0)
    gross, outcome, _ = rs.walk(_bars(date(2021, 1, 4), [100, 100, 101, 102]), 0, 1, None, 3, [None] * 4)
    assert outcome == "TIME" and gross == pytest.approx(2.0)


def _line(n, mean, t, others):
    return {rr.PRIMARY: {"all": {"n": n, "mean": mean, "t": t}}, **{f"hold {i}": {"all": {"mean": m}} for i, m in enumerate(others)}}


def test_the_pick_rule_is_the_preregistered_one():
    lines = {"a": _line(40, 0.1, 2.5, [0.05, 0.02]), "b": _line(40, 0.2, 3.1, [0.1, -0.01]),   # b: a neighbour loses
             "c": _line(20, 0.3, 4.0, [0.1, 0.1]), "d": _line(50, 0.05, 1.2, [0.01, 0.01]), "e": _line(60, 0.1, 2.9, [0.1, 0.1])}
    assert oc.pick(lines, rs.PREREG["pick"]) == ["e", "a", "d"]


def test_a_rule_is_confirmed_once(tmp_path):
    from backtest.core import holdout_once
    ledger = tmp_path / "holdout_spent.jsonl"
    row = {"name": "RETUNE_XO_EMA_9_20_INDEX"}
    assert oc.confirm(rs.CONFIRMATION, row, None, {}, {}, date(2026, 11, 20), tmp_path, tmp_path / "t.jsonl", ledger)["state"] == "NO_PICK"
    assert not ledger.exists(), "no pick: nothing read, nothing spent"
    holdout_once.record_read(f"{rs.WINDOW}|{row['name']}", rs.OOS_FROM, "T-3442 test", "2026-11-19", "test", "picks", ledger)
    body = oc.confirm(rs.CONFIRMATION, row, None, {}, {"e": _line(60, 0.1, 2.9, [0.1, 0.1])}, date(2026, 11, 20), tmp_path, tmp_path / "t.jsonl", ledger)
    assert body["state"] == "REFUSED" and "2026-11-19" in body["reason"]
    assert len(holdout_once.ledger_rows(ledger)) == 1


def test_my_variants_build_research_rows_and_the_five_session_hold():
    settings, s = rs.variant(rs.SPECS["RETUNE_MY_OWNER_TUNED_NIFTY_CALLS"], "12/26", 30)
    assert s.enabled and s.config["timeframe_minutes"] == 30 and (s.config["ema"]["fast"], s.config["ema"]["slow"]) == (12, 26)
    assert s.hold_sessions == 5 and settings.live() == (s,)
    _, up = rs.variant(rs.SPECS["RETUNE_MY_EMA_9_20_SUPERTREND_UP"], "base")
    _, down = rs.variant(rs.SPECS["RETUNE_MY_EMA_9_20_SUPERTREND_DOWN"], "base")
    assert (up.direction, down.direction) == (1, -1)


def test_my_pattern_and_down_day_grids_run_the_rules_own_signals():
    """The live pass, the down-day filter and a day pattern on mocked bars (forward window): every event is a declared try."""
    from backtest.tests.test_t3244_my_strategy_rules import SESSIONS, UP
    kind = lambda d: "TREND_UP"   # noqa: E731
    inp = rr.RuleInput(UP.symbol, UP.daily, UP.intraday, 5, SESSIONS[178], rr.PRIMARY, {}, None, None, kind)   # the last 12 sessions scored
    for name in ("RETUNE_MY_OWNER_P1_INDEX_CALLS_LATE", "RETUNE_BANKNIFTY_DOWN_DAY", "RETUNE_FLAG_POLE"):
        fn = getattr(rs, name.lower())
        declared = set(map(tuple, fn.tries))
        events = fn(inp)
        assert all((ev["line"], ev["reading"]) in declared for ev in events), name
        assert all(ev["signal_day"] >= inp.first_signal.isoformat() for ev in events), name
    late = rs.retune_my_owner_p1_index_calls_late(inp)
    assert late and {ev["side"] for ev in late} == {1}, "a rising market gives the late-day calls in some setting"
