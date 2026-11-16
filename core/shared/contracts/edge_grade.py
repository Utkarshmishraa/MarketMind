"""Review C F-7 (17 Nov 2026): the one vocabulary of evidence grades, shared by the research library
(backtest.research_rules.tier_of gives PROVEN / SMALL EDGE / NO EDGE after its checks) and an idea card's backtest chip
(ideas.ideas.desk_action, a live-pass module that may not import backtest: T-3377). SMALL EDGE means the library's checks
passed (n >= 30, t >= 2, both halves and most neighbours positive, a false-discovery q <= 0.10); it is never given by
``card_grade``, which grades a figure none of those checks ran on. Pure; a label, never a gate (D-013).
"""
from __future__ import annotations

PROVEN, SMALL_EDGE, NO_EDGE = "PROVEN", "SMALL EDGE", "NO EDGE"
POSITIVE_SO_FAR, NOT_TESTED = "POSITIVE SO FAR", "NOT TESTED"   # a positive figure no check judged / no figure


def card_grade(certified: bool, expectancy: float | None) -> str:
    """The grade word of a figure the library's checks did not run on (an idea card's backtest cell): PROVEN only when
    certification passed every test, POSITIVE SO FAR when the expectancy after costs is above zero, NO EDGE at or below
    zero, NOT TESTED without a figure."""
    if expectancy is None:
        return NOT_TESTED
    if certified:
        return PROVEN
    return POSITIVE_SO_FAR if expectancy > 0 else NO_EDGE
