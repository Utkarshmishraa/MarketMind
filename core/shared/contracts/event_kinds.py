"""T-1530: the event kinds that are a stop exit, one set for every service. The idea engine raises them for an idea
(ideas/ideas/lifecycle.py) and the Tracker for a linked trade (trades/personal_trades.py):
TRAILING_STOP_HIT = the stop that was hit had been moved by the core trailing rule, STOP_HIT = the stop as first set.
Readers (evidence, alerts, review, research tools) import them from here; tests/ops/test_t1530_one_set_per_concept.py
fails on a second copy. Pure constants and one pure rule, no imports."""
from __future__ import annotations

STOP_HIT_KINDS = frozenset({"STOP_HIT", "TRAILING_STOP_HIT"})
# T-1653: the event kinds that end an idea (an exit at target, stop, trailing stop, time or expiry). Read by the idea
# store, review, messages, alert review and the replay tools; a staged target (TARGET_n_HIT) closes only when final.
TERMINAL_EVENT_KINDS = frozenset({"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"})


def target_number(kind: object) -> int | None:
    """T-2921: n of a numbered target hit (TARGET_<n>_HIT, n >= 1, extended targets T4+ included), else None. The one
    parse of the numbered kind: the alert tiers, the notification kinds and the Desk checks read it from here."""
    text = str(kind or "").upper()
    if text.startswith("TARGET_") and text.endswith("_HIT") and text[7:-4].isdigit() and int(text[7:-4]) >= 1:
        return int(text[7:-4])
    return None


# T-2921: the configured kind an extended target hit (T4+, trades/target_extension.py) is tiered and resolved like
TIER_TARGET_KIND = "TARGET_1_HIT"


def tier_kind(kind: object) -> str:
    """T-2921: the kind an alert is tiered by: a numbered target hit is TARGET_1_HIT (the alert tiers list T1-T3; an
    extended T4+ hit was INFO), every other kind is itself (upper case)."""
    return TIER_TARGET_KIND if target_number(kind) is not None else str(kind or "").upper()


def closes_idea(kind: str, final: object = False) -> bool:
    """T-1653: the one rule for "this event ends the idea": a terminal kind, or a staged target (TARGET_n_HIT) the
    engine marked ``final`` (its detail). Every reader (store, review, messages, evidence, outcomes, simulate, replay
    tools) calls this instead of spelling the rule again."""
    return kind in TERMINAL_EVENT_KINDS or (kind.startswith("TARGET_") and kind.endswith("_HIT") and bool(final))
