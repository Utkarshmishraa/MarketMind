"""T-3045 Ask MarketMind about a contract the owner holds. Live 6 Nov: 'IDFCFIRSTB26NOV77CE ... exit or hold?' read the
contract's name as a share's, so every fact said 'not available'. Old code: no contract was found, no position, contract
or underlying facts were read. SIMULATED data, fixed clock; no model, no Kite, no orders."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from ideas import ask_contract
from ideas import ask_evidence_router as router_mod
from ideas.clock import IST
from shared.contracts import option_facts

DAY = "2026-11-06"
IN_SESSION = datetime(2026, 11, 6, 10, 10, tzinfo=IST)
AFTER_CLOSE = datetime(2026, 11, 6, 20, 0, tzinfo=IST)
TODAY = date(2026, 11, 6)
SYMBOL = "SIMSTOCK26NOV77CE"
OWNER = {ask_contract.OWNER_READ_HEADER: "1"}
CFG = {"model": {"risk_free_rate": 0.065, "iv_min_pct": 1.0, "iv_max_pct": 300.0}, "iv_history": {"min_days": 3},
       "costs": option_facts.load_config()["costs"]}
ROW = {"id": "p1", "source": "PERSONAL", "tradingsymbol": SYMBOL, "underlying": "SIMSTOCK", "display_name": "SIMSTOCK NOV 77 CE",
       "status": "OPEN", "side": "BUY", "quantity": 9000, "lots": 1, "lot_size": 9000, "product": "NRML", "strike": 77.0,
       "option_type": "CE", "expiry": "2026-11-23", "avg_price": 2.48, "ltp": 1.6, "pnl": -7920.0, "pnl_pct": -35.48,
       "instrument_token": 111, "opened_at": "2026-11-05T08:55:20+00:00",
       "levels": {"stop": 1.95, "current_stop": 1.95, "targets": [3.12, 3.35, 3.59], "trailing_stop": None,
                  "underlying_invalidation": 76.93, "source": {"idea_id": "sim-idea", "text": "from the 14:07 signal"}},
       "level_sources": {"in_force": {"stop": 1.95, "label": "the rule stop"},
                         "mia": {"initial_stop": 1.95, "trailed": False}},
       "level_hits": {"targets_hit": 0, "stop": {"at": "2026-11-06T03:46:16+00:00", "level": 1.95, "traded": 1.64}},
       "risk": {"rupees_to_stop": 5400.0}, "user_plan": None,
       "verdict": {"headline": "SIMULATED Exit words of the card", "rules_broken": [{"text": "SIMULATED carried overnight"}]},
       "carry_outcomes": [{"session": DAY, "facts": {"pnl_today": -7200.0}}]}
PRICES = {"items": [{"id": "p1", "ltp": 1.57, "price_at": "2026-11-06T04:36:39+00:00", "pnl": -8190.0,
                     "price_label": "last trade 10:06:39 · Kite stream (no trade since)"}]}
QUOTE = {"source": "KITE_LIVE", "timestamp": "2026-11-06T10:09:00+05:30", "tradingsymbol": SYMBOL, "expiry": "2026-11-23",
         "lot_size": 9000, "leg": {"lastPrice": 1.57, "bidprice": 1.55, "askPrice": 1.6, "totalTradedVolume": 90000,
                                   "openInterest": 450000}}
STOCK = {"last_price": 75.93, "timestamp": "2026-11-06T10:07:35+05:30", "last_trade_time": "2026-11-06T10:07:33+05:30",
         "ohlc": {"close": 77.8}, "feed": "KITE_WEBSOCKET", "stream": {"state": "LIVE", "label": "live · Kite stream"}}
EVENT = {"state": "EVENT_IN_WINDOW", "events": [{"kind": "RESULTS", "date": "2026-11-14", "label": "Financial results",
                                                 "source_url": "http://sim.invalid"}]}
FAMILY = {"families": {"SIMFAM": {"label": "SIMULATED family", "edge": {"verdict": "NOT_MEASURED", "n": 12}}}}


class Ideas:
    def ideas(self, status=None, limit=200, session=None, events="full"):
        return []

    def idea(self, idea_id, events="full"):
        return {"idea_id": idea_id, "family": "SIMFAM"}


class Ban:
    def load_for(self, day):
        return {"as_of_date": DAY, "names": [], "count": 0}


async def not_served(symbol):
    return {"symbol": symbol, "available": False, "reason": "CHAIN_NOT_SERVED"}


async def family_fn():
    return FAMILY


async def news_fn(symbol):
    return {"results": [{"title": f"SIMULATED {symbol} story", "publishedAt": "2026-11-06T04:00:00+00:00", "sourceName": "w"}]}


async def nifty_fn():
    return {"as_of": "2026-11-06T04:30:00+00:00", "summary": {"bias": "BEARISH", "text": "down", "regime": "DOWN"}}


def client(calls=None, now=IN_SESSION, rows=(ROW,), **kw) -> TestClient:
    async def positions_fn():
        if calls is not None:
            calls.append("positions")
        return {"items": list(rows)}, PRICES

    async def quote_fn(contract):
        return (QUOTE, None) if contract["tradingsymbol"] == SYMBOL else (None, "no quote")

    async def stock_fn(symbol):
        return STOCK

    async def iv_fn(symbol, day):
        return [40.0, 50.0, 60.0, 70.0]

    async def events_fn(symbol, expiry):
        return EVENT
    args = {"context_fn": not_served, "family_fn": family_fn, "news_fn": news_fn, "nifty_fn": nifty_fn, "today_fn": lambda: DAY,
            "positions_fn": positions_fn, "contract_quote_fn": quote_fn, "stock_quote_fn": stock_fn, "iv_history_fn": iv_fn,
            "events_fn": events_fn, "known_root_fn": lambda root: root in ("SIMSTOCK", "M&M"), "now_fn": lambda: now,
            "model_cfg": CFG, **kw}
    app = FastAPI()
    app.include_router(router_mod.build_router(Ideas(), Ban(), **args))
    return TestClient(app)


def evidence(c, headers=None, **params):
    return c.get("/api/ideas/ask/evidence", params=params, headers=headers or {}).json()


@pytest.mark.parametrize("question, symbol, tradingsymbol, underlying, kind, exchange", [
    ("IDFCFIRSTB26NOV77CE what should about this, exit or hold?", None, "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
    ("how is NIFTY26NOV24800CE?", None, "NIFTY26NOV24800CE", "NIFTY", "OPTION", "NFO"),
    ("NIFTY26N1724500CE decay?", None, "NIFTY26N1724500CE", "NIFTY", "OPTION", "NFO"),
    ("M&M26NOV3150CE now", None, "M&M26NOV3150CE", "M&M", "OPTION", "NFO"),
    ("and banknifty26novfut?", None, "BANKNIFTY26NOVFUT", "BANKNIFTY", "FUTURE", "NFO"),
    ("SENSEX26N1280000PE today", None, "SENSEX26N1280000PE", "SENSEX", "OPTION", "BFO"),
    ("hold it?", "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
    ("how about idfcfirstb26nov77ce", None, "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
    ("what about idfcfirstb 77 ce today", None, "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
    ("IDFCFIRSTB NOV 77 CE", None, "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
    ("NIFTY 17th w NOV 24500 CE", None, "NIFTY26N1724500CE", "NIFTY", "OPTION", "NFO"),
    ("is 77 ce ok?", "IDFCFIRSTB", "IDFCFIRSTB26NOV77CE", "IDFCFIRSTB", "OPTION", "NFO"),
])
def test_a_contract_is_found_with_its_underlying(question, symbol, tradingsymbol, underlying, kind, exchange):
    found = ask_contract.find_contract(symbol, question, TODAY, lambda root: root in ("IDFCFIRSTB", "NIFTY"))
    assert found["tradingsymbol"] == tradingsymbol and found["underlying"] == underlying
    assert found["kind"] == kind and found["exchange"] == exchange


@pytest.mark.parametrize("question, symbol", [("How is TATASTEEL doing?", "TATASTEEL"), ("How is the market?", None),
                                              ("what about 77 ce", None), ("NEW 77 CE plan", None)])
def test_a_share_a_word_or_a_bare_strike_is_not_a_contract(question, symbol):
    assert ask_contract.find_contract(symbol, question, TODAY, lambda root: False) is None


def test_a_plain_form_says_its_month_was_assumed_and_a_position_settles_it():
    found = ask_contract.find_contract(None, "SIMSTOCK 77 CE", TODAY, lambda root: True)
    assert found["month_assumed"] is True
    assert ask_contract.match_position([{**ROW, "tradingsymbol": "SIMSTOCK26DEC77CE"}], found)["tradingsymbol"] == "SIMSTOCK26DEC77CE"
    assert ask_contract.match_position([{**ROW, "tradingsymbol": "SIMSTOCK26NOV80CE", "strike": 80.0}], found) is None
    assert ask_contract.next_month_symbol(found, TODAY) == "SIMSTOCK26DEC77CE"


def test_a_held_contract_brings_the_position_the_contract_and_the_underlying_facts():
    body = evidence(client(), OWNER, symbol=SYMBOL)
    assert body["symbol"] == "SIMSTOCK" and body["contract"] == SYMBOL
    items = body["items"]
    own = items["position"]
    assert own["held"] is True and own["entry"] == 2.48 and own["quantity"] == 9000
    assert own["last"] == 1.57 and own["pnl_rupees"] == -8190.0 and own["pnl_pct"] == -36.69   # the newest price
    assert own["stop_in_force"] == 1.95 and own["stop_state"] == "traded through"
    assert own["stop_touched_at"] == "2026-11-06T03:46:16+00:00" and own["price_when_stop_touched"] == 1.64
    assert own["plan_notes"] == ["SIMULATED carried overnight"] and "Exit words" not in str(own)
    assert own["targets"] == [3.12, 3.35, 3.59] and own["sessions_held"] == 1 and own["pnl_today_rupees"] == -7200.0
    deal = items["contract"]
    assert deal["expiry"] == "2026-11-23" and deal["last"] == 1.57 and deal["last_at"] == QUOTE["timestamp"]
    assert deal["sessions_left"] == shared.session.trading_sessions_to_expiry(TODAY, date(2026, 11, 23),
                                                                              holidays=option_facts.holidays())
    assert (deal["bid"], deal["ask"], deal["spread_points"]) == (1.55, 1.6, 0.05) and deal["spread_pct"] == 3.17
    assert deal["iv_pct"] > 0 and deal["decay_points_per_day"] < 0 and 0 < deal["delta"] < 1
    assert deal["open_interest"] == 450000 and "change in open interest" in deal["not_read"]
    assert deal["iv_percentile"] is not None and deal["iv_history_sessions"] == 4
    # the underlying, by the paths a stock uses
    assert items["price"]["last"] == 75.93 and items["price"]["change"] == -1.87 and items["price"]["change_pct"] == -2.4
    assert items["news"]["stories"][0]["title"] == "SIMULATED SIMSTOCK story"
    assert items["ban_list"]["in_ban"] is False
    assert items["market_trend"]["bias"] == "BEARISH" and "NIFTY" in items["market_trend"]["scope"]
    assert items["trend"]["available"] is False             # the market's trend is never shown as this share's
    assert items["backtest"]["family"] == "SIMULATED family"   # the family of the signal behind the owner's levels
    assert items["events"]["results_before_expiry"] is True and items["events"]["results_date"] == "2026-11-14"
    assert "source_url" not in items["events"]["events"][0]


def test_unknown_results_are_never_no_results():
    unknown = {"state": "NO_EVENT_FOUND", "events": [],
               "coverage": [{"kind": "RESULTS", "state": "UNAVAILABLE", "reason": "the download is stale"}]}
    part = ask_contract.events_part(unknown, date(2026, 11, 23))
    assert "results_before_expiry" not in part and part["not_read"] == ["the results date"]
    known = ask_contract.events_part({"state": "NO_EVENT_FOUND", "events": [], "coverage": []}, date(2026, 11, 23))
    assert known["results_before_expiry"] is False
    assert ask_contract.events_part({"state": "UNAVAILABLE", "detail": "event data unavailable: x"}, None)["available"] is False


def test_what_must_happen_is_labelled_arithmetic():
    items = evidence(client(), OWNER, symbol=SYMBOL)["items"]
    sums = items["arithmetic"]
    assert "arithmetic" in sums["label"] and "not advice" in sums["label"]
    assert sums["break_even_at_expiry"] == 79.48 and sums["premium_basis"] == "your entry"
    assert sums["break_even_move"] == round(79.48 - 75.93, 2)
    assert sums["underlying_now"] < sums["stop_underlying_level"] < sums["entry_underlying_level"]
    deal = items["contract"]
    model = ask_contract.greeks(spot=75.93, strike=77.0, side="CE", last=1.57, expiry=date(2026, 11, 23), now=IN_SESSION, cfg=CFG,
                                underlying="SIMSTOCK")
    back = option_facts.bs_price(sums["entry_underlying_level"], 77.0, model["years"], model["vol"], model["rate"], "CE")
    assert back == pytest.approx(2.48, abs=0.01) and deal["iv_pct"] == model["iv_pct"]


def test_both_paths_carry_their_known_costs_and_no_choice():
    paths = evidence(client(), OWNER, symbol=SYMBOL)["items"]["paths"]
    day, close = paths["one_more_session"], paths["closing_now"]
    following = shared.session.next_session(TODAY, option_facts.holidays())
    assert day["next_session"] == following.isoformat() and day["calendar_days"] == (following - TODAY).days
    assert day["decay_rupees"] == pytest.approx(day["decay_points"] * 9000) and day["decay_rupees"] < 0
    assert "MODELLED" in day["basis"] and "gaps" in day["note"]
    assert close["price"] == 1.55 and close["cost_against_last_rupees"] == 180.0
    assert close["gross_result_rupees"] == pytest.approx((1.55 - 2.48) * 9000)
    assert close["net_result_rupees"] == pytest.approx(close["gross_result_rupees"] - close["charges_rupees"])
    assert close["charges_rupees"] > 0 and "not a recommendation" in paths["label"]


def test_a_sold_leg_gains_the_decay_and_closes_at_the_ask():
    row = {**ROW, "side": "SELL"}
    paths = evidence(client(rows=(row,)), OWNER, symbol=SYMBOL)["items"]["paths"]
    assert paths["one_more_session"]["decay_rupees"] > 0 and paths["closing_now"]["price"] == 1.6


@pytest.mark.parametrize("headers", [{}, {ask_contract.OWNER_READ_HEADER: "0"}])
def test_anyone_but_the_owner_gets_no_position_fact(headers):
    calls = []
    c = client(calls, ask_fn=None)
    sent = []

    async def ask_fn(request):
        sent.append(request)
        return {"available": True, "sentences": []}
    c = client(calls, ask_fn=ask_fn)
    card = evidence(c, headers, symbol=SYMBOL)
    posted = c.post("/api/ideas/ask", json={"question": f"{SYMBOL} hold?"}, headers=headers).json()
    assert calls == []                                       # the position is not even read
    for body in (card, posted["facts"], sent[0]["facts"]):
        items = body["items"]
        assert items["position"] == {"available": False, "private": True, "reason": ask_contract.PRIVATE_LINE}
        text = str({k: v for k, v in items.items() if k != "position"})
        for private in ("2.48", "your entry", "-8190", "sim-idea", "9275", "net_result", "gross_result", "stop_underlying"):
            assert private not in text
        assert items["backtest"]["available"] is False       # never the family of the owner's signal
        assert items["contract"]["last"] == 1.57 and items["arithmetic"]["premium_basis"] == "the last price"
        assert items["paths"]["closing_now"]["quantity_used"] == 9000   # a lot, from the quote


def test_the_ask_relay_marks_an_owner_only_by_the_web_servers_header():
    sent = []

    async def ask_fn(request):
        sent.append(request)
        return {"available": True, "sentences": []}
    body = client(ask_fn=ask_fn).post("/api/ideas/ask", json={"question": "simstock 77 ce: hold a day more?"}, headers=OWNER).json()
    assert body["facts"]["contract"] == SYMBOL and body["facts"]["items"]["position"]["held"] is True
    assert sent[0]["symbol"] == "SIMSTOCK" and sent[0]["facts"]["items"]["position"]["entry"] == 2.48


def test_the_owner_not_holding_it_is_told_so_and_the_arithmetic_uses_the_last_price():
    items = evidence(client(rows=()), OWNER, symbol=SYMBOL)["items"]
    assert items["position"]["available"] is True and items["position"]["held"] is False
    assert items["arithmetic"]["break_even_at_expiry"] == round(77 + 1.57, 2)


def test_off_market_every_figure_is_the_last_value_labelled_with_the_close():
    body = evidence(client(now=AFTER_CLOSE), OWNER, symbol=SYMBOL)
    assert body["market"]["open"] is False and body["data_mode"].startswith("LAST GOOD")
    close = shared.session.quiet_since(AFTER_CLOSE).astimezone(IST)
    assert close.isoformat(timespec="minutes") == body["market"]["closed_since"]
    assert body["items"]["contract"]["last_at"] == QUOTE["timestamp"]    # the value keeps its own time
    assert "market" not in evidence(client(), OWNER, symbol=SYMBOL)


def test_a_stock_with_no_served_chain_has_its_price_and_a_share_stays_a_share():
    body = evidence(client(), {}, symbol="SIMSTOCK")
    assert body["items"]["price"]["last"] == 75.93 and body["items"]["price"]["live"] is True
    assert "contract" not in body and "position" not in body["items"]


def test_a_position_that_cannot_be_read_and_a_missing_quote_say_so_without_inventing():
    async def broken():
        raise RuntimeError("down")

    async def no_quote(contract):
        return None, "no live quote"
    items = evidence(client(positions_fn=broken, contract_quote_fn=no_quote), OWNER, symbol=SYMBOL)["items"]
    assert items["position"]["available"] is False and "your positions" in items["position"]["reason"]
    assert "last" not in items["contract"] and "last price" in items["contract"]["not_read"]
    assert items["paths"]["available"] is False and items["arithmetic"]["available"] is False


def test_a_slow_trades_service_is_cut_at_its_deadline(monkeypatch):
    monkeypatch.setattr(router_mod, "ASK_CONTRACT_PART_S", 0.1)

    async def hang():
        await asyncio.sleep(5)
    items = evidence(client(positions_fn=hang), OWNER, symbol=SYMBOL)["items"]
    assert items["position"]["available"] is False and items["contract"]["last"] == 1.57
