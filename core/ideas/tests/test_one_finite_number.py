"""One 'finite number or None' rule (T-4120 refactor slice): ``shared.contracts.numeric.finite_number``. Fourteen modules kept
a private copy; seven of them let NaN and infinity through as numbers (a NaN would reach a screen or a stored record as 'NaN').
Each module that still names its reader ``_num`` / ``_finite`` answers the same: a real finite number as a float; a bool, a
numeric string, None, NaN or infinity as None."""
from __future__ import annotations

import importlib

import pytest

MODULES = ["ideas.header_facts", "ideas.ideas.paper_today", "ideas.my_strategies_day", "ideas.personal_day_review",
           "ideas.personal_summary_router", "ideas.backtest_view_parts", "ideas.family_evidence", "ideas.ideas.vix_context",
           "ideas.ideas.ws_quotes", "stream_quote", "ideas.ideas.card_risk", "ideas.ideas.idea_status"]


@pytest.mark.parametrize("module", MODULES)
def test_a_reader_gives_a_finite_float_or_nothing(module):
    read = importlib.import_module(module)._num
    assert read(3) == 3.0 and isinstance(read(3), float) and read(-0.5) == -0.5
    for bad in (True, False, "3", None, float("nan"), float("inf"), float("-inf"), [1], {"a": 1}):
        assert read(bad) is None
