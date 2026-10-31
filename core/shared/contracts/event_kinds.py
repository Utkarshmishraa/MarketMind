"""T-1530: the event kinds that are a stop exit, one set for every service. The idea engine raises them for an idea
(ideas/ideas/lifecycle.py) and the Tracker for a linked trade (trades/personal_trades.py):
TRAILING_STOP_HIT = the stop that was hit had been moved by the MIA trailing rule, STOP_HIT = the stop as first set.
Readers (evidence, alerts, review, research tools) import them from here; tests/ops/test_t1530_one_set_per_concept.py
fails on a second copy. Pure constants and one pure rule, no imports."""
from __future__ import annotations

STOP_HIT_KINDS = frozenset({"STOP_HIT", "TRAILING_STOP_HIT"})
# T-1653: the event kinds that end an idea (an exit at target, stop, trailing stop, time or expiry). Read by the idea
# store, review, messages, alert review and the replay tools; a staged target (TARGET_n_HIT) closes only when final.
TERMINAL_EVENT_KINDS = frozenset({"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"})


def closes_idea(kind: str, final: object = False) -> bool:
    """T-1653: the one rule for "this event ends the idea": a terminal kind, or a staged target (TARGET_n_HIT) the
    engine marked ``final`` (its detail). Every reader (store, review, messages, evidence, outcomes, simulate, replay
    tools) calls this instead of spelling the rule again."""
    return kind in TERMINAL_EVENT_KINDS or (kind.startswith("TARGET_") and kind.endswith("_HIT") and bool(final))
