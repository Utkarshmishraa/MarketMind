"""T-1530: the event kinds that are a stop exit, one set for every service. The idea engine raises them for an idea
(orchestrator/ideas/lifecycle.py) and the Tracker for a linked trade (trade_tracker/personal_trades.py):
TRAILING_STOP_HIT = the stop that was hit had been moved by the MIA trailing rule, STOP_HIT = the stop as first set.
Readers (evidence, alerts, review, research tools) import it from here; tests/ops/test_t1530_one_set_per_concept.py
fails on a second copy. Pure constants, no imports."""
from __future__ import annotations

STOP_HIT_KINDS = frozenset({"STOP_HIT", "TRAILING_STOP_HIT"})
