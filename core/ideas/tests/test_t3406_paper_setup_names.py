"""T-3406 (T-3404 review 12 Nov 2026): Research › Paper grouped My strategy trades under their register id ('My stock ema
9 20 45 hold 2 sessions'). The paper-today read now serves ``family_names`` {family: the setup's own name} for the
families on the card, from config/my_strategies.yaml.

Owner 16 Nov 2026: a retired My strategy id (MY_DEMA_10_20_15_BREAKDOWN, no longer in the file) had no name, so the web
kept its own fallback. Now EVERY family on the card is named: the configured name (My strategy setups, lane scenarios,
the family register), else the name the stored idea carries, else one derived from the id. Old code: the retired id
and BREAKOUT were missing from family_names. SIMULATED rows; no Kite, no network."""
from __future__ import annotations

from ideas.ideas.router import paper_today_view
from ideas.tests.test_t3068_paper_today import COSTS, NOW, TODAY, idea
from ideas.ideas import paper_today as pt

MINE = "MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS"
RETIRED = "MY_DEMA_10_20_15_BREAKDOWN"


def test_the_read_names_every_family_on_the_card():
    items = [idea(idea_id="a", family=MINE), idea(idea_id="b", family="BREAKOUT"), idea(idea_id="c", family=RETIRED),
             idea(idea_id="d", family="MY_RETIRED_KEPT", my_strategy={"name": "Kept stored name"})]
    names = {MINE: "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions", "MY_OTHER": "Not on the card"}
    out = pt.build_body(items, {}, TODAY, COSTS, None, NOW, True, TODAY, names=names)
    on_card = {r["family"] for r in out["rows"]}
    assert set(out["family_names"]) == on_card and RETIRED in on_card                 # old code: RETIRED missing
    assert out["family_names"][MINE] == "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions"
    assert out["family_names"][RETIRED] == "DEMA 10/20, 15 min breakdown (my strategy)"
    assert out["family_names"]["BREAKOUT"] == "Breakout"
    assert out["family_names"]["MY_RETIRED_KEPT"] == "Kept stored name"               # the stored definition's name
    assert "MY_OTHER" not in out["family_names"]


def test_derived_names_are_plain_words_never_the_register_id():
    assert pt.derived_name("SCENARIO_S2A") == "Scenario S2A (lane)"
    assert pt.derived_name("INTRADAY_44EMA_PULLBACK") == "Intraday 44EMA pullback"
    assert pt.derived_name("MY_LATE_DAY_CALLS") == "Late day calls (my strategy)"


def test_the_setup_names_come_from_the_stored_definitions():
    names = paper_today_view._setup_names()
    assert names[MINE] == "Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions"
    assert names["STAGED_BREAKOUT"] == "Staged option breakout (CE)"                  # config/family_basis.yaml
    assert names["SCENARIO_B1"].startswith("Bullish trend continuation")            # ideas.yaml option_lane
    assert all(name for name in names.values())
