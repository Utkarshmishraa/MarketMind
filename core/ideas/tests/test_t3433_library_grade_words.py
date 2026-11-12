"""T-3433 C3 / C5 (method audit 13 Nov 2026): the Backtest page's grade of a library rule says it is graded on its own net after costs, with
its edge over plain buying and its gross edge against its cost a trade beside it. Old code: "graded on its edge over plain buying" and no
cost words. Fixed data."""
from __future__ import annotations

from backtest import research_rules as rr
from ideas import backtest_view_parts as parts


def test_the_backtest_page_grade_says_raw_net_with_the_control_edge_and_gross_against_cost_beside_it():
    line = {"tier": rr.NO_EDGE, "edge_over_control_pct": 0.12, "reasons": ["not t>=2"],
            "cost_words": rr.cost_words({"gross_mean": 0.05, "cost_mean": 0.06}, "futures")}
    research = {"state": "OK", "rules": [{"name": "FLAG_POLE", "state": "OK", "sides": "both", "tiers": {"bull": line}}]}
    got = parts.library_tier("FLAG_POLE", research, "BUY")
    assert got["basis"].startswith("graded by the research library on its own result after costs")
    assert "+0.12% a trade over plain buying" in got["basis"] and "gross +0.050 % a trade, cost 0.060 %" in got["basis"]
    assert "eaten by costs" in got["basis"]
