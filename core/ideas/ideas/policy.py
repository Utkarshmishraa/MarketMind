"""Daily notification budget: which triggered ideas may enter the approval inbox.

Decided in time order within each session, so an idea's eligibility never depends on later ideas.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from ideas.ideas import paper_trials
from ideas.ideas.lifecycle import Idea


def fno_count_limits(params: dict) -> bool:
    """User decision 8 Oct 2026 (config/ideas.yaml notifications.fno_count_limits: false): F&O ideas have NO count limit
    (session cap, 15-minute window, one per sector, options per session); every gate still decides.
    T-3092 (owner 6 Nov 2026): a missing key means off; a count never blocks by default."""
    return bool(params["notifications"].get("fno_count_limits", False))


def equity_count_limits(params: dict) -> bool:
    """User decision 9 Oct 2026 (config/ideas.yaml notifications.equity_count_limits: false): STOCK ideas have NO
    per-side session count cap; every gate still decides. T-3092 (owner 6 Nov 2026): a missing key means off;
    equity_per_side_per_session applies only when the key is true."""
    return bool(params["notifications"].get("equity_count_limits", False))
# Lifecycle updates of a notified idea (targets, STOP_TRAILED stop moves, exits) are never budgeted on their own:
# they reach the inbox exactly when the idea's entry did, so a user is never told a stop for a trade they were not
# told about, and never left without the stop move for one they were.


def apply_notification_budget(ideas: list[Idea], params: dict, held_ideas: set[str] | None = None) -> None:
    """``held_ideas`` (T-225 enforce only): ideas the backtest gate holds take no slot; they are routed (as
    HELD_BACKTEST) when they qualify. None / empty = exactly as before."""
    budget = params["notifications"]
    limits = fno_count_limits(params)
    equity_limits = equity_count_limits(params)
    sessions: dict = defaultdict(list)
    for idea in ideas:
        sessions[idea.opened_session].append(idea)
    for items in sessions.values():
        used: Counter = Counter()
        for idea in sorted(items, key=lambda i: (i.entry_at, -(i.score or 0), i.symbol)):
            if paper_trials.is_trial(idea.family):
                # T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): a forward paper trial's idea takes no slot
                # and stays notify false, so what is stored and measured for it never changes. T-3110 (owner 6 Nov 2026):
                # IdeaStore.save_ideas raises its PAPER TRIAL alert from this mark; never approvable, never Ready.
                idea.notify = False
                idea.silent_reasons["*"] = paper_trials.silent_reason(idea.family)
                continue
            if idea.kind == "OPTION":
                key, cap = "OPTION", (budget["options_per_session"] if limits else float("inf"))
            else:
                key, cap = idea.side, (budget["equity_per_side_per_session"] if equity_limits else float("inf"))
            if held_ideas and idea.idea_id in held_ideas:
                idea.notify = True
                continue
            idea.notify = used[key] < cap
            if idea.notify:
                used[key] += 1
                idea.silent_reasons.pop("*", None)
            else:   # why (read-only visibility); the decision itself is unchanged
                idea.silent_reasons["*"] = {"reason": "session_budget", "cap": cap}
