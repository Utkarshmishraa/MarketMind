"""T-1530: the event kinds that are a stop exit, one set for every service. The idea engine raises them for an idea
(orchestrator/ideas/lifecycle.py) and the Tracker for a linked trade (trade_tracker/personal_trades.py):
TRAILING_STOP_HIT = the stop that was hit had been moved by the MIA trailing rule, STOP_HIT = the stop as first set.
Readers (evidence, alerts, review, research tools) import them from here; tests/ops/test_t1530_one_set_per_concept.py
fails on a second copy. Pure constants, no imports."""
from __future__ import annotations

STOP_HIT_KINDS = frozenset({"STOP_HIT", "TRAILING_STOP_HIT"})
# T-1653: the event kinds that end an idea (an exit at target, stop, trailing stop, time or expiry). Read by the idea
# store, review, messages, alert review and the replay tools; a staged target (TARGET_n_HIT) closes only when final.
TERMINAL_EVENT_KINDS = frozenset({"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT"})
