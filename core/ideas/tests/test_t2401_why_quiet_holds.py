"""T-2401 (live 30 Oct): 'Why no alert' (GET /ideas/why-quiet) said "STAGED_BREAKOUT 25 alerted" while most of those
cards were held: it read only idea_notify_log, where a routed card counts as shown whatever hold its card carries. It
now reads each idea's entry card in the idea store too. Ideas and times are SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from ideas import why_quiet as wq


def test_card_holds_names_each_rule_in_the_store_order():
    def card(idea_id, status, **flags):
        return {"idea_id": idea_id, "status": status, "backtest_held": 0, **flags}
    cards = [card("cap", "ALERT_ONLY"),
             card("bt", "HELD_BACKTEST"),
             card("bt-flag", "ALERT_ONLY", backtest_held=1),
             card("missed", "ALERT_ONLY"),
             card("thin", "PENDING_APPROVAL"), card("noquote", "LAPSED"), card("fine", "APPROVED"),
             card("reopened", "ALERT_ONLY"), card("reopened", "PENDING_APPROVAL")]
    holds = wq.card_holds(cards, {"thin": "THIN", "noquote": "NO_QUOTE", "fine": "OK"})
    assert holds == {"cap": "information_only", "bt": "backtest_hold", "bt-flag": "backtest_hold",
                     "missed": "information_only", "thin": "liquidity", "noquote": "quote_pending"}
