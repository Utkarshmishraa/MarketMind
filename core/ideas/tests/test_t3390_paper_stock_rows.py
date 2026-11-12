"""T-3390 (live 12 Nov 2026, GET /api/ideas/paper-today): 9 BREAKOUT and 4 PULLBACK stock rows closed at TARGET_HIT with
no rupee result (closed priced 0 of them) and 56 open stock rows had no price. Root cause: a cash stock idea has no
contract, so the read had no lot size (gross None), modelled costs only for bought options (cost_basis NOT_MODELLED)
and asked the option quote batch only for contracts (no stock price, and no engine bar close is stored for a stock).
Now a paper stock trade is the backtest's cash size (backtest.yaml equity.notional_rupees) through the one cash tariff,
an open one is valued from the NSE quote batch, and a row that still has no figure says why.

Every idea, price and quote is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta

import option_charges

from ideas import paper_ledger
from ideas.ideas import paper_today as pt
from ideas.ideas.series import IST

NOW = datetime(2026, 11, 12, 14, 0, tzinfo=IST)
TODAY = "2026-11-12"
COSTS = option_charges.load_costs()
NOTIONAL = 100000.0


def stock(status="ACTIVE", **over) -> dict:
    return {"idea_id": f"s-{status}", "status": status, "symbol": "SIMSTOCK", "family": "BREAKOUT", "kind": "EQUITY",
            "side": "BUY", "horizon": "FLASH", "entry": 1000.0, "leg_entry": 1000.0, "entry_at": "2026-11-12 10:00:00+05:30",
            "stop": 960.0, "initial_stop": 960.0, "targets": [1050.0], "targets_hit": 0, "opened_session": TODAY,
            "contract": None, "exit_state": {}, "events": [], **over}


def kite_quote(ltp=1020.0, bid=1019.5, age_s=5.0) -> tuple:
    return ({"last_price": ltp, "timestamp": (NOW - timedelta(seconds=age_s)).strftime("%Y-%m-%d %H:%M:%S"),
             "depth": {"buy": [{"price": bid, "quantity": 10}], "sell": [{"price": ltp + 0.5, "quantity": 5}]}}, None)


def body(items, stocks=None, quiet=False, notional=NOTIONAL, costs=COSTS):
    return pt.build_body(items, {}, TODAY, costs, None, NOW, quiet, TODAY, None, stocks or {}, notional, 60.0)


def test_a_closed_stock_target_row_has_its_rupees_after_the_cash_tariff():
    hit = {"type": "TARGET_HIT", "at": "2026-11-12T13:15:00+05:30", "price": 1050.0}
    out = body([stock("CLOSED", events=[hit])])
    res = out["rows"][0]["result"]
    assert res["quantity"] == 100 and res["product"] == "MIS", "1 lakh of a 1,000 stock, closed the day it opened"
    assert res["gross_rupees"] == 5000.0
    charges = option_charges.tariff_charges("EQUITY", "MIS", 100000.0, 105000.0, [100000.0, 105000.0], COSTS, "NSE")
    slip = 205000.0 * COSTS["equity_intraday"]["slippage_pct_per_side"] / 100.0
    assert res["costs_rupees"] == round(charges["total"] + slip, 2) and res["costs_rupees"] > 0
    assert res["net_rupees"] == round(5000.0 - res["costs_rupees"], 2) and res["cost_basis"] == "AFTER_COSTS"
    assert res["net_r"] == round(res["net_rupees"] / (40.0 * 100), 2) and res["reason"] is None
    assert out["closed"]["priced"] == 1 and out["closed"]["net_rupees"] == res["net_rupees"]


def test_a_stock_held_overnight_pays_the_delivery_tariff():
    out = paper_ledger.equity_net(1000.0, 1050.0, 100, "BUY", COSTS, paper_ledger.equity_product(
        "FLASH", "2026-11-11T10:00:00+05:30", "2026-11-12T10:00:00+05:30"), 40.0)
    same_day = paper_ledger.equity_net(1000.0, 1050.0, 100, "BUY", COSTS, "MIS", 40.0)
    assert out["product"] == "CNC" and out["costs_rupees"] > same_day["costs_rupees"], "delivery STT both sides"
    assert paper_ledger.equity_product("INTRADAY", "2026-11-11T10:00:00+05:30", "2026-11-12T10:00:00+05:30") == "MIS"


def test_an_open_stock_row_is_valued_from_its_nse_quote():
    out = body([stock()], {"SIMSTOCK": kite_quote()})
    row = out["rows"][0]
    assert row["price"]["value"] == 1019.5 and row["price"]["basis"] == "BID" and row["price"]["stale"] is False
    assert row["price_reason"] is None
    assert row["open"]["gross_rupees"] == 1950.0 and row["open"]["net_rupees"] is not None
    assert out["open"]["priced"] == 1 and out["open"]["no_price"] == 0
    off = body([stock()], {"SIMSTOCK": kite_quote(age_s=4000.0)}, quiet=True)["rows"][0]["price"]
    assert off["value"] == 1020.0 and off["basis"] == "LAST_TRADE" and off["stale"] is False, "off-market: the close"
    old = body([stock()], {"SIMSTOCK": kite_quote(age_s=4000.0)})["rows"][0]["price"]
    assert old["stale"] is True


def test_a_row_that_cannot_be_priced_says_why():
    none = body([stock()], {"SIMSTOCK": (None, "the stock price is still being fetched")})
    assert none["rows"][0]["price"] is None and none["rows"][0]["price_reason"] == "the stock price is still being fetched"
    assert body([stock()])["rows"][0]["price_reason"] == pt.NO_PRICE_WHY
    hit = {"type": "TARGET_HIT", "at": "2026-11-12T13:15:00+05:30", "price": 1050.0}
    unsized = body([stock("CLOSED", events=[hit])], notional=None)["rows"][0]["result"]
    assert unsized["net_rupees"] is None and unsized["reason"] == pt.NO_SIZE and unsized["gross_r"] == 1.25
    no_costs = body([stock("CLOSED", events=[hit])], costs=None)["rows"][0]["result"]
    assert no_costs["net_rupees"] is None and no_costs["cost_basis"] == pt.COSTS_UNAVAILABLE and no_costs["reason"]


def test_open_stocks_lists_the_open_stock_symbols_once():
    items = [stock(), stock(idea_id="b"), stock("CLOSED"), {**stock(), "kind": "OPTION", "symbol": "OTHER"}]
    assert pt.open_stocks(items) == ["SIMSTOCK"]


def test_the_stock_size_is_the_backtests_cash_size():
    assert paper_ledger.equity_notional() == 100000.0
    assert paper_ledger.equity_quantity(9752.5, 100000.0) == 10 and paper_ledger.equity_quantity(200000.0, 100000.0) == 1
    assert paper_ledger.equity_quantity(None, 100000.0) is None


def test_the_read_asks_the_stock_batch_once_and_keeps_an_off_market_price(monkeypatch):
    import asyncio

    from ideas.ideas.router import paper_today_view as view
    asked = []

    async def fetch(names):
        asked.append(list(names))
        return {n: kite_quote() if n == "SIMSTOCK" else (None, "the stock price is still being fetched") for n in names}

    monkeypatch.setattr(view, "_fetch_stock_quotes", fetch)
    monkeypatch.setattr(view, "_STOCKS_HELD", {"session": None, "quotes": {}})
    first = asyncio.run(view._stock_quotes(["SIMSTOCK", "LATE"], TODAY, True))
    again = asyncio.run(view._stock_quotes(["SIMSTOCK", "LATE"], TODAY, True))
    assert first["SIMSTOCK"][0]["last_price"] == 1020.0 and first["LATE"] == (None, "the stock price is still being fetched")
    assert asked == [["SIMSTOCK", "LATE"], ["LATE"]], "off-market a kept price is never asked again; a missing one is"
    assert again["SIMSTOCK"] == first["SIMSTOCK"]
