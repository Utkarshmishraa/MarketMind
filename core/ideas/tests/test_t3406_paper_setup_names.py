"""T-3406 (T-3404 review 12 Nov 2026): Research › Paper grouped My strategy trades under their register id ('My stock ema
9 20 45 hold 2 sessions'). The paper-today read now serves ``family_names`` {family: the setup's own name} for the
families on the card, from config/my_strategies.yaml. SIMULATED rows; no Kite, no network."""
from __future__ import annotations

from ideas.ideas.router import paper_today_view
from ideas.tests.test_t3068_paper_today import COSTS, NOW, TODAY, idea
from ideas.ideas import paper_today as pt

MINE = "MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS"


def test_the_read_names_each_my_strategy_family_on_the_card():
    """Old code: no family_names; the page could only show the id with its underscores dropped."""
    items = [idea(idea_id="a", family=MINE), idea(idea_id="b", family="BREAKOUT")]
    names = {MINE: "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions", "MY_OTHER": "Not on the card"}
    out = pt.build_body(items, {}, TODAY, COSTS, None, NOW, True, TODAY, names=names)
    assert out["family_names"] == {MINE: "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions"}
    assert pt.build_body(items, {}, TODAY, COSTS, None, NOW, True, TODAY)["family_names"] == {}


def test_the_setup_names_come_from_the_my_strategies_file():
    names = paper_today_view._setup_names()
    assert names[MINE] == "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions"
    assert all(family.startswith("MY_") and name for family, name in names.items())
