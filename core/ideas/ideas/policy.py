"""Daily notification budget: which triggered ideas may enter the approval inbox.

Decided in time order within each session, so an idea's eligibility never depends on later ideas.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from ideas.ideas import paper_trials
from ideas.ideas.lifecycle import STAGED_FAMILIES, Idea


def fno_count_limits(params: dict) -> bool:
    """User decision 8 Oct 2026 (config/ideas.yaml notifications.fno_count_limits: false): F&O ideas have NO count limit
    (session cap, 15-minute window, one per sector, options per session); every gate still decides and duplicate
    options are still de-duplicated. T-3092 (owner 6 Nov 2026): a missing key means off; a count never blocks by default."""
    return bool(params["notifications"].get("fno_count_limits", False))


def equity_count_limits(params: dict) -> bool:
    """User decision 9 Oct 2026 (config/ideas.yaml notifications.equity_count_limits: false): STOCK ideas have NO
    per-side session count cap; min_equity_score and every gate still decide. T-3092 (owner 6 Nov 2026): a missing key
    means off; equity_per_side_per_session applies only when the key is true."""
    return bool(params["notifications"].get("equity_count_limits", False))
# Lifecycle updates of a notified idea (targets, STOP_TRAILED stop moves, exits) are never budgeted on their own:
# they reach the inbox exactly when the idea's entry did, so a user is never told a stop for a trade they were not
# told about, and never left without the stop move for one they were.


def apply_staged_budget(ideas: list[Idea], params: dict, sectors: dict[str, str] | None = None,
                        held_events: set[str] | None = None) -> None:
    """Point-in-time selection of which staged events reach the inbox, spread through the day.

    In time order (ties: stronger breakout first) an event is notified while its session cap, its
    15-minute-window cap (one per stage) and one-per-sector rule allow. Indices are always notified.
    A silenced IDEA also silences that idea's later events; everything stays tracked. APPROACHING notices
    (entry_timing.approaching) are capped like watchlists when the budget names them.
    ``held_events`` (T-225 enforce only): events the backtest gate holds take no slot and are not silenced here;
    they reach the inbox as HELD_BACKTEST. None / empty = the budget exactly as before.
    """
    from ideas.ideas.series import IST
    budget = params["notifications"]
    limits = fno_count_limits(params)
    caps = {"WATCHLIST": budget["staged_watchlists_per_session"], "IDEA": budget["staged_ideas_per_session"]}
    if "staged_approaching_per_session" in budget:
        caps["APPROACHING"] = budget["staged_approaching_per_session"]
    queue = []
    for idea in ideas:
        if idea.family not in STAGED_FAMILIES:
            continue
        for event in idea.events:
            if event.type in caps:
                level, spot = event.detail.get("level"), event.detail.get("spot")
                strength = abs(spot - level) / level if level and spot else 0.0
                queue.append((event.at, -strength, idea.symbol, idea, event))
    used: Counter = Counter()
    windows: set = set()
    sectors_used: set = set()
    for at, _, _, idea, event in sorted(queue, key=lambda row: row[:3]):
        if held_events and event.event_id in held_events:
            continue
        local = at.astimezone(IST)
        session = local.date()
        sector = (sectors or {}).get(idea.symbol, idea.symbol)
        window = (session, event.type, local.hour, local.minute // 15)
        if not limits and idea.kind == "OPTION":
            continue   # user 8 Oct 2026: no count limit for F&O; gates (save_ideas / monitor) still decide
        allowed = idea.symbol == "NIFTY" or (used[(session, event.type)] < caps[event.type] and window not in windows
                                             and (session, event.type, sector) not in sectors_used)
        if allowed:
            used[(session, event.type)] += 1
            windows.add(window)
            sectors_used.add((session, event.type, sector))
            continue
        # why (read-only visibility, 8 Oct): the first rule that refused it; the decision itself is unchanged
        reason = ("session_budget" if used[(session, event.type)] >= caps[event.type] else
                  "window" if window in windows else "sector")
        idea.silent_reasons[event.event_id] = {"reason": reason, "cap": caps[event.type]}
        idea.silent_events.add(event.event_id)
        if event.type == "IDEA":
            for later in idea.events:
                if later.at >= event.at:
                    idea.silent_events.add(later.event_id)
                    idea.silent_reasons.setdefault(later.event_id, {"reason": "follows_silenced_idea", "cap": None})


DUPLICATE_ENTRY_TYPES = ("IDEA", "NEW_IDEA", "ACTIVATED")   # = level_check.ENTRY_TYPES: the events that announce an entry
# T-1315: set on every option idea silence_duplicate_options judged in this pass. The pass cannot see which idea already
# reached the inbox; IdeaStore._contract_owner can (idea_notify_log, in save order) and corrects the owner, but only for
# ideas this rule judged: a caller that never de-duplicates (the replay builders, unit fixtures) is not changed.
DUPLICATE_CHECKED = "duplicate_option_checked"


def _first_notified_entry(idea: Idea):
    """Time of the idea's first entry event that reaches the inbox (not budget-silenced), or None."""
    if not idea.notify:
        return None
    return min((e.at for e in idea.events if e.type in DUPLICATE_ENTRY_TYPES and e.event_id not in idea.silent_events),
               default=None)


def silence_duplicate_options(ideas: list[Idea], held_ideas: set[str] | None = None) -> None:
    """One notified option entry per underlying, option type and session: the earliest notified ENTRY wins.
    ``held_ideas`` (T-225 enforce only): ideas the backtest gate holds compete only among themselves, so a held idea
    never silences a later eligible one. None / empty = exactly as before.

    Alert-flow audit 9 Oct 2026: the owner is the idea whose first ENTRY (IDEA / NEW_IDEA / ACTIVATED) reached the
    inbox first. An APPROACHING or WATCHLIST notice, an idea whose own entry was kept out of the inbox, or an idea with
    no entry at all never owns the slot (the old rule took the first event of any type, so an APPROACHING notice that
    never broke silenced a real entry of another family for the whole session). Only the duplicate's events at or after
    the owner's entry are silenced: a notice it already showed earlier is never taken back."""
    first: dict = {}
    held_first: dict = {}
    options = [i for i in ideas if i.kind == "OPTION" and i.contract and i.events]
    for idea in options:
        setattr(idea, DUPLICATE_CHECKED, True)
    entries = {i.idea_id: _first_notified_entry(i) for i in options}
    for idea in sorted((i for i in options if entries[i.idea_id] is not None), key=lambda i: entries[i.idea_id]):
        key = (idea.symbol, idea.contract["option_type"], idea.opened_session)
        (held_first if held_ideas and idea.idea_id in held_ideas else first).setdefault(key, idea)
    for idea in options:
        key = (idea.symbol, idea.contract["option_type"], idea.opened_session)
        owner = (held_first if held_ideas and idea.idea_id in held_ideas else first).get(key)
        if owner is None or owner is idea or owner.family == idea.family:
            continue
        since = entries[owner.idea_id]
        for e in idea.events:
            if e.at >= since:
                idea.silent_events.add(e.event_id)
                idea.silent_reasons.setdefault(e.event_id, {"reason": "duplicate_option", "cap": None,
                                                            "owner": owner.idea_id})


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
                # T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): a forward paper trial's idea is shown
                # as Being tested on paper and never alerts: it takes no slot and is never notified
                idea.notify = False
                idea.silent_reasons["*"] = paper_trials.silent_reason(idea.family)
                continue
            if idea.kind == "OPTION":
                key, cap, qualifies = "OPTION", (budget["options_per_session"] if limits else float("inf")), True
            else:
                key, cap = idea.side, (budget["equity_per_side_per_session"] if equity_limits else float("inf"))
                qualifies = (idea.score or 0) >= budget["min_equity_score"]
            if held_ideas and idea.idea_id in held_ideas:
                idea.notify = qualifies
                if not qualifies:
                    idea.silent_reasons["*"] = {"reason": "min_score", "cap": None}
                continue
            idea.notify = qualifies and used[key] < cap
            if idea.notify:
                used[key] += 1
                idea.silent_reasons.pop("*", None)
            else:   # why (read-only visibility); the decision itself is unchanged
                idea.silent_reasons["*"] = ({"reason": "session_budget", "cap": cap} if qualifies
                                            else {"reason": "min_score", "cap": None})
