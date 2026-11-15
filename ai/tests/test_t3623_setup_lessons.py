"""T-3623 round 2 (owner 15 Nov 2026): lessons of more setups, their read and the scorecard. Old code had only the pullback
touches: no trade lesson, no setup read, no scorecard comparing the base model, the adapters and the numbers per setup.
Checked: only entry-moment fields reach a lesson (exit fields changed -> the same facts), development span only with an
embargo, one lesson per setup / name / session, the templated target passes its own checks, an invented figure is a
hallucination, and the held-back split is refused without a validation win or for a second read."""
from __future__ import annotations

import json

from aiad.intelligence import pullback_store, setup_lessons, setup_read, setup_scorecard


def trade(session="2019-03-05", at="10:45", family="TRIAL_NIFTY_ORB60", side="CE", net=120.0, interval="5minute", **kw):
    row = {"family": family, "symbol": "NIFTY", "side": side, "session": session, "entry_at": f"{session}T{at}:00+05:30",
           "interval": interval, "entry": 100.0, "stop": 80.0, "t1": 140.0, "expiry": "2019-03-14", "strike": 11000.0, "iv": 0.15,
           "underlying_invalidation": None, "market_trend": "RANGE", "market_vol": "NORMAL_VOL", "alignment": "ALIGNED",
           "atr_percentile": 0.42, "vol_bucket": "VOL2", "sector": None, "layer": "MODELLED", "premium_basis": "MODELLED",
           "fill_basis": "SLOT_PRICE", "net_rupees": net, "gross_rupees": net + 50, "cost_rupees": 50.0, "outcome": "NEITHER",
           "exit_reason": "PLAN_EXIT", "first_touch_at": f"{session}T15:30:00+05:30", "time_to_t1_minutes": None,
           "horizon_complete": True, "horizon_end": session, "horizon_sessions": 1, "label_horizon": "SAME_DAY_PLAN_EXIT",
           "managed_exit": {"net_rupees": net, "plan_exit_at": f"{session}T15:30:00+05:30"}}
    row.update(kw)
    return json.dumps(row)


def test_only_entry_moment_fields_reach_a_lesson():
    a = setup_lessons.build([trade(net=500.0)])[0]
    b = setup_lessons.build([trade(net=-500.0, exit_reason="STOP", first_touch_at="x", cost_rupees=999.0)])[0]
    assert set(a["entry"]) == set(setup_lessons.ENTRY_FIELDS)
    assert a["entry"] == b["entry"] and a["outcome"]["works"] and not b["outcome"]["works"]
    base = {"n": 10, "works": 4, "p": 0.4}
    assert setup_read.facts_of(a, base) == setup_read.facts_of(b, base)


def test_development_span_embargo_and_one_lesson_per_session():
    rows = [trade("2021-12-29"), trade("2024-04-26"), trade("2024-05-02"), trade("2022-06-01", interval="minute"),
            trade("2022-06-01", interval="5minute", at="10:50"), trade("2019-01-02", family="BREAKOUT")]
    lessons = setup_lessons.build(rows)
    assert [(r["date"], r["split"], r["entry"]["interval"]) for r in lessons] == [("2022-06-01", "validation", "5minute")]
    assert setup_lessons.split_of(setup_lessons.date(2021, 12, 27)) == "train"
    assert setup_lessons.split_of(setup_lessons.date(2024, 4, 25)) == "held_back"
    assert setup_lessons.audit(lessons)["passed"]


def test_the_audit_names_a_field_beyond_the_entry_moment():
    lesson = setup_lessons.build([trade()])[0]
    lesson["entry"]["net_rupees"] = 1.0
    report = setup_lessons.audit([lesson])
    assert not report["passed"] and "beyond the entry moment" in report["leaks"][0]


def test_the_target_passes_its_checks_and_an_invented_figure_is_a_hallucination():
    lesson = setup_lessons.build([trade()])[0]
    facts = setup_read.facts_of(lesson, {"n": 10, "works": 4, "p": 0.4})
    assert facts["time_left"]["session_minutes_left"] == 285 and facts["base_rate"]["ended_above_costs_pct"] == 40
    assert setup_read.check(setup_read.target(lesson, facts), facts) == []
    bad = {"read": "WORKS", "confidence": "high", "why": [{"text": "It held 73 % of the time.", "cites": ["base_rate"]}]}
    errors = setup_read.check(bad, facts)
    assert errors and any(m in errors[0] for m in pullback_store.HALLUCINATION_MARKS)
    item = {"text": setup_scorecard.text.TextContext(purpose="setup_read", prompt="p", evidence=facts, format="json"),
            "check": lambda v: setup_read.check(v, facts)}
    assert setup_scorecard.judge(item, json.dumps(bad))["hallucinated"] is True
    assert setup_scorecard.judge(item, json.dumps(setup_read.target(lesson, facts)))["state"] == "READY"


def test_the_session_close_comes_from_a_same_session_plan_exit_never_a_clock_rule():
    lone = setup_lessons.build([trade("2019-03-05", managed_exit={})])[0]
    facts = setup_read.facts_of(lone, {"n": 10, "works": 4, "p": 0.4})
    assert facts["time_left"]["available"] is False
    assert setup_read.check(setup_read.target(lone, facts), facts) == []
    other = trade("2019-03-05", family="INTRADAY_44EMA_PULLBACK", managed_exit={"plan_exit_at": "2019-03-05T14:00:00+05:30"})
    joined = [r for r in setup_lessons.build([trade("2019-03-05", managed_exit={}), other]) if r["setup"] == "nifty_open_trials"][0]
    assert setup_read.facts_of(joined, {"n": 1, "works": 0, "p": 0.0})["time_left"]["session_minutes_left"] == 195


def _lessons(tmp_path):
    rows = [trade(f"20{y}-0{m}-0{d}", net=(1 if (y + m + d) % 2 else -1) * 100.0) for y in (19, 22) for m in (3, 4, 5) for d in (4, 5, 6)]
    path = tmp_path / "lessons.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in setup_lessons.build(rows)), encoding="utf-8")
    return setup_lessons.read(path), path


def test_the_scorecard_runs_resumes_and_refuses_held_back_without_a_win(tmp_path):
    lessons, path = _lessons(tmp_path)
    rows = [i for i in setup_scorecard.items(lessons, "validation") if i["setup"] != setup_scorecard.PULLBACK]
    asked = []
    fails = json.dumps({"read": "FAILS", "confidence": "low", "why": [{"text": "Nothing sets it apart.", "cites": ["base_rate"]}]})
    out = tmp_path / "card"
    out.mkdir()
    setup_scorecard.run(rows[:3], out / "base.validation.jsonl", lambda ctx: asked.append(1) or fails)
    runs = setup_scorecard.run(rows, out / "base.validation.jsonl", lambda ctx: asked.append(1) or fails)
    assert len(asked) == len(rows) and len(runs) == len(rows) and all(r["state"] == "READY" for r in runs)
    card = setup_scorecard.report(lessons, out, "validation", "base")["table"]["nifty_open_trials"]
    assert card["base"]["accuracy"] == card["fails every time"]["accuracy"] and card["base"]["hallucinations"] == 0
    code = setup_scorecard.main(["--off-market", "run", "--reader", "tuned", "--endpoint", "http://127.0.0.1:9", "--model", "x",
                                 "--lessons", str(path), "--out", str(out), "--split", "held_back", "--base-reader", "base"])
    assert code == 3 and not (out / "tuned.held_back.jsonl").exists()


def test_the_sample_is_fixed_and_equal_per_setup(tmp_path):
    lessons, _ = _lessons(tmp_path)
    rows = setup_scorecard.items(lessons, "validation")
    a, b = setup_scorecard.sample(rows, 10), setup_scorecard.sample(list(reversed(rows)), 10)
    assert [i["id"] for i in a] == [i["id"] for i in b] and len(a) == 10
    assert {s: sum(1 for i in a if i["setup"] == s) for s in {i["setup"] for i in a}} == {"nifty_open_trials": 5, setup_scorecard.PULLBACK: 5}
    assert [i["id"] for i in setup_scorecard.sample(rows, 10, seed=1)] != [i["id"] for i in a]


def test_the_win_rule():
    base = {"accuracy": 0.6, "brier": 0.24, "hallucinations": 2}
    assert setup_scorecard.beats({"accuracy": 0.62, "brier": 0.23, "hallucinations": 2}, base)[0]
    assert not setup_scorecard.beats({"accuracy": 0.62, "brier": 0.25, "hallucinations": 0}, base)[0]
    assert not setup_scorecard.beats({"accuracy": 0.62, "brier": 0.2, "hallucinations": 3}, base)[0]
    assert not setup_scorecard.beats({"accuracy": 0.6, "brier": 0.2, "hallucinations": 0}, base)[0]
