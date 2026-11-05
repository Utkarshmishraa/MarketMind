"""T-2401 (live 30 Oct): 'Why no alert' (GET /ideas/why-quiet) said "STAGED_BREAKOUT 25 alerted" while every CE idea
after the first three was held by the per-side limit and every PE 09:45-10:22 was held against the market trend: it read
only idea_notify_log, where a routed card counts as shown whatever hold its card carries. It now reads each idea's entry
card in the idea store too. Ideas and times are SIMULATED (fixed clock via ``at``); no Kite, no network, no orders. The
store test fails on the code before the change."""
from __future__ import annotations

from ideas import why_quiet as wq
from ideas.tests.test_monitor_links import DAY
from ideas.tests.test_t2014_side_cap_and_direction import _config, _option, _save, store  # noqa: F401


def test_a_capped_idea_is_held_by_the_side_cap_not_alerted(store, monkeypatch):
    _config(monkeypatch)
    _save(store, *[_option(n, side="CE") for n in range(1, 5)])
    [row] = wq.build(store, DAY)["families"]
    assert row["family"] == "STAGED_BREAKOUT"
    assert row["held_by"] == {"side_cap": 1}                               # old: {} and "4 alerted"
    assert row["alerted"] == 3 and row["held"] == 1
    assert row["verdict"] == ("3 alerted; 1 held back (1 same-side limit full, a risk limit that cuts the worst day, "
                              "not a quality filter)")


def test_card_holds_names_each_rule_in_the_store_order():
    def card(idea_id, status, **flags):
        return {"idea_id": idea_id, "status": status, "side_cap": None, "regime_held": None, "conflict_held": None,
                "backtest_held": 0, **flags}
    cards = [card("cap", "ALERT_ONLY", side_cap=1),
             card("regime", "ALERT_ONLY", regime_held=1, side_cap=1),              # the regime rule applied first
             card("bt", "HELD_BACKTEST"),
             card("clash", "ALERT_ONLY", conflict_held=1),
             card("missed", "ALERT_ONLY"),
             card("thin", "PENDING_APPROVAL"), card("noquote", "LAPSED"), card("fine", "APPROVED"),
             card("reopened", "ALERT_ONLY", side_cap=1), card("reopened", "PENDING_APPROVAL")]
    holds = wq.card_holds(cards, {"thin": "THIN", "noquote": "NO_QUOTE", "fine": "OK"})
    assert holds == {"cap": "side_cap", "regime": "regime_against", "bt": "backtest_hold",
                     "clash": "direction_conflict", "missed": "information_only", "thin": "liquidity",
                     "noquote": "quote_pending"}
