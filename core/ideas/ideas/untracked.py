"""The paper trial ideas no live pass will advance again, made terminal with an honest reason (T-1113, T-1886, T-2694).

A trial idea (paper_trials.PAPER_FAMILIES: the forward paper trials and the 44 EMA paper ideas) is followed in the session
that opened it only. Every other idea ends through its own rules: every other open stock or option idea of an earlier
session walks its own stored levels (IdeaStore.own_levels_open, T-3221 / T-3223), so nothing here touches them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas import paper_trials
from ideas.ideas.idea_rows import ENTRY_PENDING_STATUSES, idea_from_stored
from ideas.ideas.lifecycle import TRACKING_ENDED, Idea
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import session_close_at

TRIAL_FAMILIES = paper_trials.PAPER_FAMILIES
UNTRACKED_SWEEP_S = 900.0      # T-1886: the worker ends untracked ideas at most this often (also off-market, no Kite)
UNTRACKED_END_EVENTS = frozenset({"IDEA_EXPIRED", TRACKING_ENDED})
TRIAL_TRACKING_ENDED_REASON = ("tracking ended at its session close: a paper trial idea is followed only in the session "
                               "that opened it, so no later stop, target or exit is known")
# T-2694: the label of a plan exit the bar engine did not record in time (ideas still ACTIVE past the plan exit)
PLAN_EXIT_LATE_REASON = ("recorded late by the plan-exit sweep: the idea was still open after its plan exit, so the "
                         "exit is stated at the plan exit time and price, not when it was seen")
PLAN_EXIT_NO_PRICE_REASON = ("the plan exit passed while the idea was still open and no premium bar by the plan exit is "
                             "held, so the exit price is not known")


def pass_session(now: datetime, schedule: shared.session.Schedule) -> date | None:
    """The session the next live pass observes: today on a trading day, else the next session; None = unknown."""
    today = now.astimezone(IST).date()
    trading = schedule.is_trading_day(today)
    if trading is None:
        return None
    return today if trading else shared.session.next_session(today, schedule=schedule)


def plan_exit_price(bars: list[Bar], minutes: int, after: datetime, cut: datetime) -> float | None:
    """T-2694: the premium at the plan exit, as the bar engine takes it (lifecycle.plan_exit): the close of the last
    bar that ended by ``cut`` and after the entry ``after``. None when no such bar is held (never invented)."""
    held = [b for b in bars if after < b.ts + timedelta(minutes=minutes) <= cut]
    return float(max(held, key=lambda b: b.ts).close) if held else None


def overdue_plan_exit(row: dict, now: datetime, params: dict, premium_bars) -> Idea | None:
    """T-2694: an ACTIVE trial idea whose entry session's plan exit has passed, once that session's exit window is over
    (F&O close + UNTRACKED_SWEEP_S), is closed with a LABELLED LATE TIME_EXIT (reason PLAN_EXIT, ``late_close``) at the
    plan exit, at the close of the last premium bar that ended by it. No premium bar held: TRACKING_ENDED at the plan
    exit, no price invented. None when the rule does not apply (yet)."""
    from ideas.ideas.lifecycle import PLAN_EXIT_REASON, plan_exit_time
    from ideas.ideas.simulate import fo_close_at
    if row.get("kind") != "OPTION" or row.get("family") not in TRIAL_FAMILIES:
        return None
    try:
        idea = idea_from_stored(row)
        day = idea.entry_at.astimezone(IST).date()
        cut_t = plan_exit_time(params, day)
        window_end = fo_close_at(day) + timedelta(seconds=UNTRACKED_SWEEP_S)
    except (KeyError, TypeError, ValueError):
        return None   # unknown schedule or record: nothing is ended on a guess
    if cut_t is None or now.astimezone(IST) < window_end:
        return None
    cut = datetime.combine(day, cut_t, IST)
    if idea.events and cut < idea.events[-1].at:
        return None   # never end an idea before its own last event
    bars, minutes = premium_bars(row) if premium_bars else ([], 1)
    price = plan_exit_price(bars, minutes, idea.entry_at, cut)
    idea.status = "CLOSED"
    late = {"reason": PLAN_EXIT_LATE_REASON, "closed_at": now.astimezone(IST).isoformat()}
    if price is None:
        idea.emit(TRACKING_ENDED, cut, None, reason=PLAN_EXIT_NO_PRICE_REASON, plan_exit_at=cut.isoformat(),
                  late_close=late)
    else:
        idea.emit("TIME_EXIT", cut, price, return_pct=idea.move_pct(price), horizon=idea.horizon,
                  reason=PLAN_EXIT_REASON, targets_hit=idea.targets_hit, plan_exit_at=cut.isoformat(),
                  basis="the close of the last premium bar that ended by the plan exit (late: plan-exit sweep)",
                  late_close=late)
    return idea


def ended_untracked_ideas(store, now: datetime, schedule: shared.session.Schedule | None = None,
                          params: dict | None = None, premium_bars=None) -> list[Idea]:
    """The trial ideas no live pass will advance again, made terminal:

    * one still waiting for its entry expires (IDEA_EXPIRED) at the close of the session that created it;
    * one that ENTERED (ACTIVE) ends (CLOSED, TRACKING_ENDED, no price) at that close once a later session starts;
    * with ``params`` (the live worker passes them), an ACTIVE one past its plan exit first gets a labelled late
      TIME_EXIT (``overdue_plan_exit``; ``premium_bars(row) -> (bars, minutes)`` gives its premium bars).
    Nothing is ended when the schedule cannot answer for a day (fail closed). No exit price is invented."""
    schedule = schedule or shared.session.load()
    local = now.astimezone(IST)
    session = pass_session(now, schedule)
    ended: list[Idea] = []

    def end(row: dict, status: str, kind: str, at: datetime, reason: str) -> None:
        try:
            idea = idea_from_stored(row)
        except (KeyError, TypeError, ValueError):
            return
        if idea.events and at < idea.events[-1].at:
            return   # never end an idea before its own last event
        idea.status = status
        idea.emit(kind, at, None, reason=reason)
        ended.append(idea)

    for status in sorted(ENTRY_PENDING_STATUSES | {"ACTIVE"}):
        for row in store.ideas(status=status, limit=5000, events="full"):
            if row.get("family") not in TRIAL_FAMILIES:
                continue
            if status == "ACTIVE" and params is not None:
                closed = overdue_plan_exit(row, now, params, premium_bars)
                if closed is not None:
                    ended.append(closed)
                    continue
            try:
                opened = date.fromisoformat(row["opened_session"])
                close = session_close_at(opened)
            except (KeyError, TypeError, ValueError):
                continue  # an unknown session schedule cannot safely invent an end time
            if local < close or any(e.get("type") in UNTRACKED_END_EVENTS for e in row.get("events") or []):
                continue
            if status != "ACTIVE":
                end(row, "EXPIRED", "IDEA_EXPIRED", close, "session ended before the trial's entry")
            elif session is not None and opened < session:
                end(row, "CLOSED", TRACKING_ENDED, close, TRIAL_TRACKING_ENDED_REASON)
    return ended
