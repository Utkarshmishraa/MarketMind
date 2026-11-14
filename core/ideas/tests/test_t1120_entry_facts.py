"""T-1120 (owner approved 23 Oct 23:10): every option and stock entry card carries the account FACTS for sizing in one
plain line, never a recommendation (D-006, T-882): "1 lot costs ₹X (premium × lot size) · loss at stop ₹Y per lot ·
your Kite cash ₹Z covers N lots · charges per lot ₹C · worst case per lot ₹W"; "unknown: <reason>" only for a fact that
is truly missing.

Root cause: the sizing block was built for PENDING_APPROVAL entry cards only. A HELD_BACKTEST entry card (the 22 Oct
negative-expectancy hold; the Desk shows it and it is approvable with a written reason) got no `sizing` at all, so its
Risk and size said "Lots that fit: UNAVAILABLE (no server sizing)" although the Kite cash was read.

Every row, quote and budget here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import re

from ideas import risk_budget as rb
from ideas.inbox import HELD_BACKTEST
from ideas.tests.test_monitor_links import at, contract
from ideas.tests.test_t566_inbox_diet import gate_record
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401 - the pytest fixture

INBOX = "/api/ideas/inbox"
CASH = 480000.0   # the fixture's SIMULATED Kite live cash
FACTS = re.compile(r"^1 lot costs ₹1,000 \(premium ₹10 × lot size 100\) · loss at stop ₹200 per lot · "
                   r"your Kite cash ₹4,80,000 covers (\d+) lots · charges per lot ₹[\d.,]+ · worst case per lot ₹[\d.,]+$")


def _option_card(store, event_id: str, status: str) -> None:
    payload = {"idea_id": f"idea-{event_id}", "event_type": "IDEA", "kind": "OPTION", "mode": "ALERT", "side": "BUY",
               "symbol": "X", "price": 10.0, "contract": contract("X26OCT100CE", 4242),
               "detail": {"stop": 8.0, "targets": [11.0, 12.0, 13.0], "reasons": ["SIMULATED breakout"]},
               "backtest_gate": gate_record(event_id)}
    store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title="IDEA · X26OCT100CE (SIMULATED)",
                       message="SIMULATED option idea: buy above 10.00, stop 8.00, targets 11 / 12 / 13.",
                       payload=payload, symbol="X", event_at=at("10:00").isoformat(), status=status)


def _facts_of(c, event_id: str) -> dict:
    r = c.get(f"{INBOX}/{event_id}", params={"mode": "live", "fresh": "true"})
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert "sizing" in item, "the entry card carries no sizing block (the Desk says 'no server sizing')"
    return item["sizing"]


def test_a_held_option_card_with_cash_and_lot_size_carries_the_sizing_facts(realistic):  # noqa: F811
    """Old code: a HELD_BACKTEST option entry card had no `sizing` key at all."""
    c, store = realistic
    _option_card(store, "held1", HELD_BACKTEST)
    sizing = _facts_of(c, "held1")
    f = sizing["entry_facts"]
    m = FACTS.match(f["text"])
    assert m, f["text"]
    assert f["unknown"] == {} and f["information_only"] is True
    assert f["one_lot_cost"] == 1000.0 and f["loss_at_stop_per_lot"] == 200.0 and f["kite_cash"] == CASH
    assert f["charges_per_lot"] == sizing["costs_per_lot"] > 0
    assert f["worst_case_per_lot"] == sizing["cash_per_lot"] > 1000.0
    assert f["lots_cash_covers"] == int(m.group(1)) == int(CASH // f["worst_case_per_lot"])
    # facts only: no suggested size, no gate (D-006)
    assert sizing["enforced"] is False and "suggest" not in f["text"].lower()


def test_a_pending_option_card_carries_the_same_one_line(realistic):  # noqa: F811
    """Old code: the pending card had a sizing block but no `entry_facts` line."""
    c, store = realistic
    _option_card(store, "pend1", "PENDING_APPROVAL")
    f = _facts_of(c, "pend1")["entry_facts"]
    assert FACTS.match(f["text"]), f["text"]


def test_missing_facts_say_unknown_with_the_reason():
    budget = {"live_cash": 50000.0, "capital": {"live_cash_as_of": "2026-10-23T10:00:00+05:30"}}
    no_lot = rb.item_sizing(budget, {}, {"kind": "OPTION", "entry": 10.0, "stop": 8.0, "side": "BUY",
                                         "contract": {"exchange": "NFO", "tradingsymbol": "X26OCT100CE"}})
    assert "1 lot costs unknown: lot size missing from the contract" in no_lot["entry_facts"]["text"]
    no_cash = rb.item_sizing({"unavailable": {"live_cash": "Kite session not valid on this machine today"}}, {},
                             {"kind": "OPTION", "entry": 10.0, "stop": 8.0, "side": "BUY",
                              "contract": contract("X26OCT100CE", 1)})
    assert "your Kite cash unknown: Kite session not valid on this machine today" in no_cash["entry_facts"]["text"]


def test_a_stock_card_shows_the_same_facts_per_share():
    s = rb.item_sizing({"live_cash": 50000.0}, {}, {"kind": "EQUITY", "entry": 1000.0, "stop": 990.0, "side": "BUY"})
    f = s["entry_facts"]
    assert f["unit"] == "share" and f["one_lot_cost"] == 1000.0 and f["loss_at_stop_per_lot"] == 10.0
    assert f["charges_per_lot"] is not None and f["worst_case_per_lot"] > 1000.0
    assert f["lots_cash_covers"] == int(50000 // f["worst_case_per_lot"]) == 49
    assert re.match(r"^1 share costs ₹1,000 · loss at stop ₹10 per share · your Kite cash ₹50,000 covers 49 shares "
                    r"at full price · charges per share ₹[\d.]+ · worst case per share ₹1,000$", f["text"]), f["text"]
    short = rb.item_sizing({"live_cash": 50000.0}, {}, {"kind": "EQUITY", "entry": 1000.0, "stop": 1010.0, "side": "SELL"})
    costs = rb.load_costs()   # T-3385: a missing rate is unknown, never 0
    gap = {**costs, "equity_intraday": {k: v for k, v in costs["equity_intraday"].items() if k != "stt_sell_pct"}}
    bare = rb.item_sizing({"live_cash": 50000.0}, {}, {"kind": "EQUITY", "entry": 1000.0, "stop": 990.0, "side": "BUY"},
                          costs=gap)
    assert "charges per share unknown: equity charges unknown (config/costs.yaml equity_intraday misses a rate)" in bare["entry_facts"]["text"]
    # T-2509: a short's lots come from Kite's margin calculation, read for the selected idea only (never per card)
    assert "covers unknown: the margin one lot needs comes from Kite's margin calculation" in short["entry_facts"]["text"]
    assert "worst case per share unknown: a short stock has no price ceiling" in short["entry_facts"]["text"]
