"""T-3397 (owner 12 Nov 2026: use the new Kite reads smartly): the charges check, the hedged pair's margin and your Kite
alerts, read from market-data by the trades service and said in plain words (trades.kite_calcs).

Fails on the old code: there was no trades.kite_calcs, no /api/trades/personal/kite-charges or /kite-alerts route
(404) and a hedge group had no ``margin`` block. Every value is SIMULATED (shaped on market-data's answers,
market_data/kite_charges.py, basket_margin.py, account_api.py); market-data is an httpx MockTransport; no Kite, no
network, no orders, no sleeps."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import market_data_client
from trades import hedges, kite_calcs
from trades.kite_calcs import BasketMargins, alerts_list, basket_legs, charges_check, kite_calcs_router
from trades.tests.test_t3356_hedges import _book
from trades.trades_view import TradesView

CODE = re.compile(r"\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")   # no internal code on screen


def _ok_row(sym, side, qty, kite, ours, stt_gap=0.0):
    diff = round(ours - kite, 2)
    return {"exchange": "NFO", "tradingsymbol": sym, "transaction_type": side, "product": "NRML", "quantity": qty,
            "average_price": 100.0, "status": "OK", "kite": {"total": kite, "stt": 10.0},
            "model": {"total": ours, "stt": 10.0 + stt_gap},
            "diff": {"total": diff, "stt": stt_gap, "brokerage": 0.0, "gst": round(diff - stt_gap, 2)}}


CHARGES = {"orders": [_ok_row("NIFTY26JAN25000PE", "BUY", 75, 60.10, 60.10),
                      _ok_row("BANKNIFTY26JANFUT", "SELL", 35, 120.00, 131.50, stt_gap=11.0),
                      {"exchange": "MCX", "tradingsymbol": "CRUDEOIL26JANFUT", "transaction_type": "BUY", "product": "NRML",
                       "quantity": 1, "average_price": 6000.0, "status": "UNMODELLED", "kite": {"total": 55.0}},
                      {"exchange": "NFO", "tradingsymbol": "X", "transaction_type": "BUY", "product": "NRML",
                       "quantity": 1, "average_price": 1.0, "status": "UNMATCHED"}],
           "summary": {"priced": 2, "unmodelled": 1, "unmatched": 1, "kite_total": 180.10, "model_total": 191.60,
                       "diff": 11.5, "diff_pct": 6.39},
           "source": "KITE_CHARGES_CALCULATION", "fetched_at": "2026-11-12T15:40:00+05:30"}


def test_the_charges_check_says_the_totals_the_biggest_difference_and_the_left_out_orders_plainly():
    card = charges_check(CHARGES)
    assert card["state"] == "ok" and card["day"] == "2026-11-12"
    assert card["headline"] == "Kite charged ₹180.10 on 2 orders; our model said ₹191.60, ₹11.50 more than Kite"
    assert card["biggest"]["name"] == "SELL 35 Bank NIFTY JAN FUT"   # T-3915: the display name, not the trading code and card["biggest"]["diff"] == 11.5
    assert "mostly STT" in card["biggest"]["line"]
    assert card["notes"] == ["1 order our model cannot price (Kite priced it); left out of the totals",
                             "1 order Kite's answer did not match; left out of the totals"]
    assert [r["word"] for r in card["rows"]] == ["matches", "differs", "our model cannot price it",
                                                 "Kite's answer did not match this order"]
    shown = json.dumps([card["headline"], card["biggest"]["line"], card["notes"], [r["word"] for r in card["rows"]]])
    assert not CODE.search(shown)
    assert charges_check({"orders": [], "summary": {}})["headline"] == "No fills today: nothing to check"


ALERTS = {"provider": "KITE", "read": "alerts", "as_of": "2026-11-12T10:00:00+00:00", "data": [
    {"uuid": "550e8400-e29b-41d4-a716-446655440000", "name": "SIM NIFTY above", "status": "enabled", "type": "simple",
     "lhs_tradingsymbol": "NIFTY 50", "lhs_attribute": "LastTradedPrice", "operator": ">=", "rhs_type": "constant",
     "rhs_constant": 26000, "alert_count": 2, "updated_at": "2026-11-12 10:05:00"},
    {"uuid": "650e8400-e29b-41d4-a716-446655440000", "name": "SIM SBIN below", "status": "disabled", "type": "simple",
     "disabled_reason": "expired", "lhs_tradingsymbol": "SBIN", "lhs_attribute": "LastTradedPrice", "operator": "<=",
     "rhs_type": "constant", "rhs_constant": 780.5, "alert_count": 0},
    {"uuid": "750e8400-e29b-41d4-a716-446655440000", "name": "SIM gone", "status": "deleted", "alert_count": 5}]}
HISTORY = {"data": [{"uuid": "550e8400-e29b-41d4-a716-446655440000", "created_at": "2026-11-11 14:02:10"},
                    {"uuid": "550e8400-e29b-41d4-a716-446655440000", "created_at": "2026-11-12 09:31:44"}]}


class MarketData:
    """market-data on an httpx MockTransport: path -> (status, body); records each path asked."""

    def __init__(self, answers):
        self.answers, self.paths, self.params = answers, [], []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        self.params.append(request.url.params.multi_items())
        status, body = self.answers.get(request.url.path, (404, {"detail": "Not Found"}))
        return httpx.Response(status, json=body)


def _client(answers):
    md = MarketData(answers)
    app = FastAPI()
    app.include_router(kite_calcs_router(clock=lambda: 0.0, transport=httpx.MockTransport(md)))
    return TestClient(app), md


def test_the_routes_read_market_data_once_a_minute_and_say_your_alerts_plainly():
    uuid = ALERTS["data"][0]["uuid"]
    http, md = _client({kite_calcs.CHARGES_PATH: (200, CHARGES), kite_calcs.ALERTS_PATH: (200, ALERTS),
                        f"{kite_calcs.ALERTS_PATH}/{uuid}/history": (200, HISTORY)})
    charges = http.get(kite_calcs.CHARGES_ROUTE)
    assert charges.status_code == 200 and charges.json()["kite_total"] == 180.10        # old code: 404
    alerts = http.get(kite_calcs.ALERTS_ROUTE).json()
    assert [r["name"] for r in alerts["rows"]] == ["SIM NIFTY above", "SIM SBIN below"]   # deleted left out
    first, second = alerts["rows"]
    assert first["condition"] == "NIFTY 50 last price at or above 26,000.00" and first["status"] == "on"
    assert first["last_triggered"] == "2026-11-12 09:31:44" and first["times"] == 2
    assert second["status"] == "off" and second["why_off"] == "expired" and second["last_triggered"] is None
    assert alerts["headline"] == "2 alerts on Kite, 1 on"
    # only the triggered alert's history is read; both answers are kept (the clock does not move)
    http.get(kite_calcs.CHARGES_ROUTE), http.get(kite_calcs.ALERTS_ROUTE)
    assert md.paths == [kite_calcs.CHARGES_PATH, kite_calcs.ALERTS_PATH, f"{kite_calcs.ALERTS_PATH}/{uuid}/history"]


def test_t3605_a_history_is_read_again_only_when_the_alert_triggered_again():
    """T-3605 (slow list 14 Nov 2026: p50 259 ms, p95 347 ms, budget 300). Old code: every read past the 60 s keep asked
    market-data (Kite) for each triggered alert's history again, one call after the other. Counting calls per read."""
    import copy
    uuid = ALERTS["data"][0]["uuid"]
    history = f"{kite_calcs.ALERTS_PATH}/{uuid}/history"
    now = [0.0]
    md = MarketData({kite_calcs.ALERTS_PATH: (200, ALERTS), history: (200, HISTORY)})
    app = FastAPI()
    app.include_router(kite_calcs_router(clock=lambda: now[0], transport=httpx.MockTransport(md)))
    http = TestClient(app)
    for _ in range(3):                                  # three reads, each past the keep
        assert http.get(kite_calcs.ALERTS_ROUTE).json()["rows"][0]["last_triggered"] == "2026-11-12 09:31:44"
        now[0] += kite_calcs.CACHE_SECONDS
    assert md.paths.count(kite_calcs.ALERTS_PATH) == 3
    assert md.paths.count(history) == 1                 # old code: 3 (one per read)
    again = copy.deepcopy(ALERTS)
    again["data"][0]["alert_count"] = 3                 # it triggered again: its history is read once more
    md.answers[kite_calcs.ALERTS_PATH] = (200, again)
    http.get(kite_calcs.ALERTS_ROUTE)
    assert md.paths.count(history) == 2


def test_a_kite_that_cannot_answer_is_said_not_read_with_the_reason_in_plain_words():
    http, _ = _client({kite_calcs.CHARGES_PATH: (503, {"detail": "SESSION_INVALID"}),
                       kite_calcs.ALERTS_PATH: (503, {"detail": "kite down"})})
    charges = http.get(kite_calcs.CHARGES_ROUTE).json()
    assert charges["state"] == "not_read" and charges["reason"] == "Kite is not logged in"
    assert http.get(kite_calcs.ALERTS_ROUTE).json()["reason"] == "market-data answered HTTP 503"
    assert alerts_list([])["headline"] == "No alert set on Kite"


def _items():
    items = _book()
    for i in items:   # the view rows carry the leg's exchange and product (trades.personal_views._view)
        i.update(exchange="NFO", product="NRML")
    return items


def test_the_pair_legs_are_asked_as_one_basket_and_legs_of_two_accounts_are_not_asked():
    items = _items()
    by_id = {i["id"]: i for i in items}
    nifty = next(g for g in hedges.annotate(items) if g["underlying"] == "NIFTY")
    assert basket_legs(nifty, by_id) == (["NFO:NIFTY26JANFUT:BUY:75:NRML", "NFO:NIFTY26JAN25000PE:BUY:75:NRML"], None)
    by_id["nf"] = {**by_id["nf"], "account": {"id": "mother", "label": "Mother"}}
    legs, why = basket_legs(nifty, by_id)   # T-3853: a tracked account's own pair is asked on its key; a mix is not
    assert legs is None and "two Kite accounts" in why
    by_id["nf"] = {**by_id["nf"], "account": None, "product": None}
    assert basket_legs(nifty, by_id)[0] is None


def test_the_pair_margin_is_read_in_the_background_kept_and_said_not_read_when_kite_cannot():
    basket = {"initial": 245000.0, "final": 112500.5, "benefit": 132499.5, "legs": [], "fetched_at": "x"}
    md = MarketData({market_data_client.BASKET_MARGIN_PATH: (200, basket)})
    now, rebuilt, jobs = [0.0], [], []
    margins = BasketMargins(on_new=lambda: rebuilt.append(1), clock=lambda: now[0],
                            transport=httpx.MockTransport(md), spawn=jobs.append)
    items = _items()
    groups = hedges.annotate(items)
    before = json.dumps(groups, sort_keys=True)
    first = margins.annotate(groups, items)
    assert {g["margin"]["state"] for g in first} == {"reading"} and len(jobs) == 2
    assert json.dumps(groups, sort_keys=True) == before                       # trades.hedges' groups are not changed
    for job in jobs:
        job()
    assert len(rebuilt) == 2                                                  # each answer rebuilds the view
    jobs.clear()
    second = margins.annotate(groups, items)
    assert not jobs and second[0]["margin"]["margin"] == 112500.5 and second[0]["margin"]["benefit"] == 132499.5
    assert second[0]["margin"]["line"] == ("Margin for the pair ₹1,12,500.50; the legs alone ₹2,45,000.00, so the "
                                           "hedge saves ₹1,32,499.50")
    assert ("consider_positions", "false") in md.params[0] and [v for k, v in md.params[0] if k == "leg"]
    # after the kept window a new read; Kite now unavailable: said not read, in words
    md.answers[market_data_client.BASKET_MARGIN_PATH] = (503, {"detail": "KITE_BASKET_MARGIN_UNAVAILABLE"})
    now[0] = kite_calcs.MARGIN_SECONDS + 1
    margins.annotate(groups, items)
    for job in jobs:
        job()
    third = margins.annotate(groups, items)
    assert third[0]["margin"] == {"state": "not_read", "word": "not read", "reason": "Kite did not answer"}


class _Tracker:
    def __init__(self, items):
        self.items, self.on_change = items, []

    def positions(self, _now, _status):
        return {"items": self.items, "hedges": hedges.annotate(self.items), "sync": {}, "day": {}}


def test_the_trades_view_serves_each_pair_with_its_margin():
    items = _items()
    jobs = []
    view = TradesView(_Tracker(items), clock=lambda: datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc),
                      margins=BasketMargins(spawn=jobs.append, clock=lambda: 0.0,
                                            transport=httpx.MockTransport(MarketData({}))))
    view.build()
    groups = view.parts["open"]["groups"]
    assert [g["underlying"] for g in groups] == ["BANKNIFTY", "NIFTY"]
    assert all(g["margin"]["state"] == "reading" for g in groups)              # old code: no margin block
    for job in jobs:
        job()
    view.build()
    assert all(g["margin"] == {"state": "not_read", "word": "not read", "reason": "market-data answered HTTP 404"}
               for g in view.parts["open"]["groups"])
