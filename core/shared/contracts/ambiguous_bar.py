"""The one reading of config/ideas.yaml ``ambiguous_bar_rule``: how a bar touching both the stop and the next target is
counted when nothing finer says which traded first. The live lifecycle (ideas.ideas.lifecycle.ambiguous_rule) and every
backtest outcome path (backtest.outcomes.first_in_bar: the lane replay walk and the execution model) read it here
(workstream A6, 17 Nov 2026). Pure.
"""
from __future__ import annotations

STOP_FIRST = "stop_first"   # used when the key is absent: the conservative rule the user chose (T-053, 5 Oct 2026)
LIVE_RULES = (STOP_FIRST, "open_heuristic")


def configured(params: dict | None = None) -> str:
    """The configured rule (``params``: ideas.yaml as load_params gives it; None reads it). Absent: stop_first; any value
    outside LIVE_RULES raises ValueError."""
    if params is None:
        from shared.contracts.ideas_params import load_params
        params = load_params()
    rule = params.get("ambiguous_bar_rule", STOP_FIRST)
    if rule not in LIVE_RULES:
        raise ValueError(f"Unknown ambiguous_bar_rule: {rule}")
    return rule
