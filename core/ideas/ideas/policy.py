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


def live_cap_per_day(params: dict) -> int | None:
    """Owner 9 Dec 2026 ("fewer, better ideas"): the most live ideas one session may raise (ideas.yaml
    notifications.max_live_per_day, a whole number; absent or null: no cap). A bad value is a config error, never a silent no-cap."""
    value = params["notifications"].get("max_live_per_day")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"notifications.max_live_per_day must be a whole number of 1 or more, got {value!r}")
    return value


def apply_notification_budget(ideas: list[Idea], params: dict, edge_gate=None) -> None:
    """``edge_gate``: (family, grade word) -> why this family may not raise a live idea (plain words), None when it may
    (ideas.family_standing.edge_hold); the live pass gives it, a replay does not. Owner 9 Dec 2026: a held idea stays notify false
    (still stored and scored on paper, the reason in idea_notify_log) and takes no slot; past ``max_live_per_day`` live ideas in a
    session the rest are held the same way, the reason said in words."""
    budget = params["notifications"]
    limits = fno_count_limits(params)
    equity_limits = equity_count_limits(params)
    day_cap = live_cap_per_day(params)
    sessions: dict = defaultdict(list)
    for idea in ideas:
        sessions[idea.opened_session].append(idea)
    for items in sessions.values():
        used: Counter = Counter()
        live = 0
        for idea in sorted(items, key=lambda i: (i.entry_at, -(i.score or 0), i.symbol)):
            if paper_trials.is_trial(idea.family):
                # T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): a forward paper trial's idea takes no slot
                # and stays notify false, so what is stored and measured for it never changes. T-3110 (owner 6 Nov 2026):
                # IdeaStore.save_ideas raises its PAPER TRIAL alert from this mark; never approvable, never Ready.
                idea.notify = False
                idea.silent_reasons["*"] = paper_trials.silent_reason(idea.family)
                continue
            if edge_gate is not None and (why := edge_gate(idea.family, "")):
                idea.notify = False
                idea.silent_reasons["*"] = {"reason": "no_edge", "why": why}
                continue
            if idea.kind == "OPTION":
                key, cap = "OPTION", (budget["options_per_session"] if limits else float("inf"))
            else:
                key, cap = idea.side, (budget["equity_per_side_per_session"] if equity_limits else float("inf"))
            idea.notify = used[key] < cap
            if idea.notify and day_cap is not None and live >= day_cap:
                idea.notify = False
                idea.silent_reasons["*"] = {"reason": "daily_live_limit", "cap": day_cap,
                                            "why": f"Today's limit of {day_cap} live ideas is used up; this one ranked below them"}
            elif idea.notify:
                used[key] += 1
                live += 1
                idea.silent_reasons.pop("*", None)
            else:   # why (read-only visibility); the decision itself is unchanged
                idea.silent_reasons["*"] = {"reason": "session_budget", "cap": cap}
