"""T-2348 (D-001 revised, owner 30 Oct 2026): every card's default plan is flat by the plan exit. An ACTIVE option idea
still open at the plan exit (early_exit.yaml time_stop.last_exit_ist, INDEX.close via market_schedule: 15:15 since
3 Aug 2026) closes there with TIME_EXIT reason PLAN_EXIT at the close of the last bar ending by it. Carrying overnight
is the trader's own choice, never the card's plan. Before the fix the idea stayed ACTIVE into the next session."""
from datetime import date, datetime, time, timedelta

import market_schedule
from orchestrator.ideas import lifecycle
from orchestrator.ideas.lifecycle import PLAN_EXIT_REASON, step_option
from orchestrator.ideas.messages import render
from orchestrator.ideas.params import load_params, plan_exit_spec
from orchestrator.ideas.series import IST, Bar
from orchestrator.tests.test_ideas_engine import option_idea

PARAMS = load_params()
DAY, NEXT = date(2026, 10, 1), date(2026, 10, 5)   # Thu 1 Oct; Fri 2 Oct is a holiday (Gandhi Jayanti)


def _bar(day: date, hh: int, mm: int, o, h, l, c, span=5) -> Bar:
    return Bar(datetime.combine(day, time(hh, mm), IST), o, h, l, c, 1)


def _cut(day: date = DAY) -> datetime:
    return datetime.combine(day, market_schedule.resolve_time(plan_exit_spec(), day), IST)


def test_the_plan_exit_is_the_one_schedule_time_not_a_literal():
    assert PARAMS["plan_exit"] == {"flat_by_close": True, "spec": plan_exit_spec()}
    assert PARAMS["staged"]["plan_exit"] == PARAMS["plan_exit"]   # the staged engine reads the same block
    assert market_schedule.is_anchor(plan_exit_spec())
    assert lifecycle.plan_exit_time(PARAMS, DAY) == time(15, 15)          # INDEX.close since 3 Aug 2026
    assert lifecycle.plan_exit_time(PARAMS, date(2026, 7, 1)) == time(15, 30)   # the era before: the schedule decides


def test_open_idea_closes_at_the_close_of_the_bar_ending_at_the_plan_exit():
    idea = option_idea()                                    # entry 51, stop 42, T1 60, entered 10:50
    cut = _cut()
    last = Bar(cut - timedelta(minutes=5), 52.0, 53.0, 50.0, 52.5, 1)
    assert step_option(idea, _bar(DAY, 14, 0, 51, 52, 50, 51.5), 5, PARAMS) == []
    events = step_option(idea, last, 5, PARAMS)
    assert [e.type for e in events] == ["TIME_EXIT"] and idea.status == "CLOSED"
    ev = events[0]
    assert ev.detail["reason"] == PLAN_EXIT_REASON and ev.price == 52.5 and ev.at == cut
    assert ev.detail["plan_exit_at"] == cut.isoformat()


def test_no_bar_in_the_last_slot_closes_at_the_last_close_before_the_plan_exit():
    idea = option_idea()
    step_option(idea, _bar(DAY, 15, 0, 51, 52, 50, 50.5), 5, PARAMS)   # ends 15:05
    events = step_option(idea, _bar(DAY, 15, 20, 49, 49.5, 47, 48), 5, PARAMS)   # after the plan exit: never stepped
    assert events[0].type == "TIME_EXIT" and events[0].price == 50.5 and events[0].at == _cut()


def test_never_carried_into_the_next_session():
    idea = option_idea()
    step_option(idea, _bar(DAY, 13, 0, 51, 52, 50, 51.0), 5, PARAMS)
    events = step_option(idea, _bar(NEXT, 9, 15, 40, 41, 39, 40), 5, PARAMS)   # a gap below the stop next morning
    assert events[0].type == "TIME_EXIT" and events[0].price == 51.0         # flat yesterday, not the gap fill
    assert events[0].at == _cut()


def test_a_stop_or_target_before_the_plan_exit_is_unchanged():
    idea = option_idea()
    events = step_option(idea, _bar(DAY, 11, 0, 50, 51, 41, 41.5), 5, PARAMS)
    assert events[0].type == "STOP_HIT"


def test_carry_off_keeps_the_old_behaviour_and_the_trader_carry_choice_wins():
    carry = {**PARAMS, "plan_exit": {**PARAMS["plan_exit"], "flat_by_close": False}}
    idea = option_idea()
    step_option(idea, Bar(_cut() - timedelta(minutes=5), 52, 53, 50, 52.5, 1), 5, carry)
    assert idea.status == "ACTIVE"
    chosen = option_idea()
    chosen.exit_state["carry"] = True                      # the trader's own plan carries
    step_option(chosen, Bar(_cut() - timedelta(minutes=5), 52, 53, 50, 52.5, 1), 5, PARAMS)
    assert chosen.status == "ACTIVE"


def test_the_card_says_flat_by_the_plan_exit():
    idea = option_idea()
    events = step_option(idea, Bar(_cut() - timedelta(minutes=5), 52, 53, 50, 52.5, 1), 5, PARAMS)
    text = render(idea, events[0])
    assert "plan exit" in text.lower() and "carry" in text.lower()


def test_the_plan_exit_is_resolved_once_per_idea_not_per_bar(monkeypatch):
    calls = []
    real = market_schedule.resolve_time
    monkeypatch.setattr(market_schedule, "resolve_time", lambda *a, **k: calls.append(a) or real(*a, **k))
    idea = option_idea()
    for minute in range(0, 120, 5):   # 24 bars from 11:00
        step_option(idea, Bar(datetime(2026, 10, 1, 11, 0, tzinfo=IST) + timedelta(minutes=minute), 51, 52, 50, 51, 1),
                    5, PARAMS)
    assert idea.status == "ACTIVE" and len(calls) == 1


def test_the_card_time_facts_say_flat_by_the_plan_exit_even_for_a_monthly_contract():
    from market_contracts import option_facts
    rule = option_facts.plan_exit_rule(product=None, expiry=date(2026, 11, 24), today=DAY,
                                       horizon=option_facts.CARD_PLAN)
    assert rule["applies"] is True and "flat by the plan exit" in rule["reason"]
    # the trader's own carried position (NRML, a later expiry) is his choice: no plan exit (T-2100 unchanged)
    own = option_facts.plan_exit_rule(product="NRML", expiry=date(2026, 11, 24), today=DAY)
    assert own["applies"] is False
