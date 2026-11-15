"""T-2889 (live 5 Nov 2026 09:46, GET /monitor?view=desk): 9 stock (EQUITY) cards showed no 'alert price vs now' and
'Unknown: no live price' although each row carried a live Kite equity_quote (PGIL 1367.9, KITE_WEBSOCKET); the 3 stock
option cards did show their chase (HINDPETRO PAST_ENTRY 10.90 vs 10.75 +1.4%).

Root cause: the readers of a card's live price knew only the option quotes. ``plain_facts._live`` read item["liquidity"]
(the option gate quote) else item["quote_display"], never item["equity_quote"] (liquidity.equity_quote, the price the
EQUITY gate judges), so plain.ch was null and Q4 said 'no live price'; and the one chase rule (risk_gate premium_chase,
risk.yaml entry.max_premium_chase_percent) was not in risk.yaml idea_gate.checks.EQUITY, so a stock card past the limit
was never greyed 'already ran' (desk_action.chase_reason reads that check). Now both use the stock card's equity_quote
and the one rule. Each test fails on the old code. SIMULATED cards, temp SQLite, the Insight read stubbed."""
from __future__ import annotations

from datetime import timedelta

from ideas.ideas import desk_action, liquidity, plain_facts
from ideas.ideas.chase import PAST
from ideas.tests.test_t362_fail_closed import NOW, app, card, seed  # noqa: F401 (fixture)

LIM = {"min_rr": 1.5, "chase_pct": 5.0, "quote_age_s": 60.0, "min_bt_trades": None, "min_bt_exp": None}


def stock_item(ltp, age_s=5) -> dict:
    return {"category": "STOCK_IDEA", "status": "PENDING_APPROVAL", "event_at": (NOW["t"] - timedelta(minutes=2)).isoformat(),
            "payload": {"idea_id": "pgil-sim", "event_type": "NEW_IDEA", "price": 1349.0, "kind": "EQUITY", "side": "BUY",
                        "symbol": "PGILSIM", "detail": {"stop": 1320.0, "targets": [1400.0, 1440.0]}},
            "equity_quote": {"ltp": ltp, "as_of": (NOW["t"] - timedelta(seconds=age_s)).isoformat(),
                             "source": "KITE_WEBSOCKET"}}


def test_a_stock_card_with_a_live_equity_quote_has_its_chase_fact_and_a_known_on_time_answer():
    block = plain_facts.plain_block(stock_item(1367.9), LIM, NOW["t"])
    ch = block["chase"]                                       # old: None (no live price read)
    assert ch["state"] == PAST and ch["price"] == 1367.9 and ch["entry"] == 1349.0 and ch["pct"] == 1.4
    on_time = next(q for q in block["questions"] if q["id"] == "on_time")
    assert on_time["colour"] != plain_facts.GREY, on_time     # old: 'Unknown: no live price'
    assert plain_facts.compact(block)["ch"][0] == PAST        # the Ideas list form (plain.ch)


def test_an_old_or_missing_equity_quote_is_never_a_fresh_figure():
    assert plain_facts.plain_block(stock_item(1367.9, age_s=300), LIM, NOW["t"])["chase"]["state"] == "STALE"
    none = stock_item(1367.9)
    none["equity_quote"] = {"reason": "no live price was returned for it"}
    assert plain_facts.plain_block(none, LIM, NOW["t"])["chase"] is None


def price(monkeypatch, ltp):
    async def quotes(symbols, client_factory=None):
        return {liquidity.equity_symbol(s): ({"ltp": ltp, "as_of": (NOW["t"] - timedelta(seconds=5)).isoformat(),
                                              "source": "TEST"}, None) for s in symbols}
    monkeypatch.setattr(liquidity, "equity_quotes", quotes)


def test_a_stock_card_past_the_chase_limit_is_judged_by_the_one_chase_rule_and_greyed(app, monkeypatch):
    client, store, _ = app
    price(monkeypatch, 105.6)                                 # +5.6% over the entry 100: past the 5% chase limit
    seed(store, "ran", category="STOCK_IDEA", kind="EQUITY", entry=100.0, stop=97.0, targets=(108.0, 112.0))
    shown = card(client, "ran")
    checks = {c["name"]: c for c in shown["risk_gate"]["checks"]}
    assert checks["premium_chase"]["status"] == "FAIL", checks   # old: no premium_chase check on a stock card
    assert checks["premium_chase"]["limit"] == 5.0
    reason = desk_action.chase_reason(shown, desk_action.levels_of(shown))
    assert reason == "Price already ran: alert price 100.00, now 105.60 (+5.6%); chase limit 5%"
    out = desk_action.verdict(shown, "items")
    assert out.get("not_actionable") == "Price already ran", out


def test_a_stock_card_inside_the_chase_limit_passes_it(app, monkeypatch):
    client, store, _ = app
    price(monkeypatch, 101.0)
    seed(store, "ok", category="STOCK_IDEA", kind="EQUITY", entry=100.0, stop=97.0, targets=(108.0, 112.0))
    checks = {c["name"]: c for c in card(client, "ok")["risk_gate"]["checks"]}
    assert checks["premium_chase"]["status"] == "PASS"
