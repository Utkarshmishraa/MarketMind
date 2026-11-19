"""T-4070: the basket of Strategy ideas: a saved plan inside MarketMind (no broker contact, no order code). The owner adds an
idea once; while it waits it is re-priced on the live book with the time of the quotes, says when it no longer holds, is
followed as a PAPER position, and gives the contract names to enter in Kite by hand. Fixed clock, fixture chain of
test_t3612, mocked market-data. Old behaviour: no basket at all (every import fails)."""
from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import strategy_basket_router as router
from ideas.ideas.store import IdeaStore
from ideas.ideas.strategy_ideas import basket, card as card_mod, post, propose as pp
from ideas.tests import test_t3612_multileg_alert as t3612
from shared.contracts import strategy_math as sm

NOW = t3612.NOW


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _post(store, name="BULL_CALL_DEBIT") -> str:
    idea = t3612._attached(name)
    with store.connect() as conn:
        out = post.report(conn, idea, card_mod.card(idea), NOW)
    return out["alert_id"]


def _books(shift=0.0, age=2.0):
    return {s: pp.Book(b.bid + shift, b.ask + shift, NOW - timedelta(seconds=age)) for s, b in t3612.BOOKS.items()}


def _list(store, books, now=NOW, margin=None):
    with store.connect() as conn:
        return basket.listing(conn, now, lambda symbols: {s: books[s] for s in symbols if s in books}, stale_after=60.0,
                              margin=margin)


def test_an_idea_is_added_once_and_removed_without_deleting_the_row(store):
    alert_id = _post(store)
    with store.connect() as conn:
        first = basket.add(conn, alert_id, NOW)
        again = basket.add(conn, alert_id, NOW)
    assert first["basket_id"] == again["basket_id"] and again["already"] is True
    with store.connect() as conn:
        assert [e["alert_id"] for e in basket.waiting(conn)] == [alert_id]
        basket.remove(conn, first["basket_id"], NOW)
        assert basket.waiting(conn) == []
        with pytest.raises(basket.BasketError):
            basket.remove(conn, first["basket_id"], NOW)
        assert conn.execute("SELECT status FROM strategy_basket").fetchone()[0] == "REMOVED"
        assert basket.add(conn, alert_id, NOW)["already"] is False          # back in the basket
        with pytest.raises(basket.BasketError):
            basket.add(conn, "no-such-alert", NOW)


def test_while_it_waits_it_is_repriced_with_its_quote_time_and_followed_as_paper(store):
    alert_id = _post(store)
    with store.connect() as conn:
        basket.add(conn, alert_id, NOW)
    same = _list(store, _books(), margin=lambda legs: {"state": "ok", "final": 31000.0})["items"][0]
    assert same["holds"] == {"state": "HOLDS", "reasons": []}
    assert same["now"]["net_rupees"] == same["plan"]["net_rupees"] and same["now"]["margin"]["final"] == 31000.0
    assert same["now"]["priced_at"] and same["now"]["price_label"] == "live bid and ask"
    assert same["paper"]["label"] == "PAPER" and same["paper"]["pnl"] < 0   # a sale pays the spread: a small paper loss at once
    shifted = _list(store, _books(shift=15.0))["items"][0]                  # every premium 15 higher: a spread's net is unchanged
    assert shifted["now"]["net_rupees"] == same["now"]["net_rupees"]
    short_leg = t3612._attached("BULL_CALL_DEBIT")["legs"][1]["tradingsymbol"]
    books = _books()
    books[short_leg] = pp.Book(books[short_leg].bid + 5.0, books[short_leg].ask + 5.0, books[short_leg].at)
    cheaper = _list(store, books)["items"][0]                               # the sold call pays 5 more a unit: the debit is lower
    assert cheaper["now"]["net_rupees"] == pytest.approx(same["now"]["net_rupees"] - 5.0 * 75)
    assert cheaper["plan"]["net_rupees"] == same["plan"]["net_rupees"]       # the plan keeps what it was when you added it


def test_it_says_when_it_no_longer_holds_and_never_claims_it_holds_on_a_missing_price(store):
    alert_id = _post(store)
    with store.connect() as conn:
        basket.add(conn, alert_id, NOW)
    books = _books()
    legs = [l["tradingsymbol"] for l in t3612._attached("BULL_CALL_DEBIT")["legs"]]
    books.pop(legs[0])
    gone = _list(store, books)["items"][0]
    assert gone["holds"]["state"] == "UNKNOWN" and legs[0] in gone["holds"]["reasons"][0] and gone["now"] is None
    stale = _list(store, _books(age=600.0))["items"][0]
    assert stale["holds"]["state"] == "UNKNOWN" and "stale" in stale["holds"]["reasons"][0]
    # a debit above the strike width: the structure can no longer earn anything
    inverted = _books()
    long_leg, short_leg = legs
    at = NOW - timedelta(seconds=2)
    inverted[long_leg], inverted[short_leg] = pp.Book(399.0, 400.0, at), pp.Book(50.0, 51.0, at)
    dead = _list(store, inverted)["items"][0]
    assert dead["holds"]["state"] == "NO_LONGER_HOLDS" and "not above zero" in dead["holds"]["reasons"][0]
    later = NOW + timedelta(days=30)
    expired = _list(store, _books(), now=later)["items"][0]
    assert expired["holds"]["state"] == "EXPIRED" and expired["now"] is None


def test_copy_legs_names_the_contracts_and_quantities_to_enter_in_kite_by_hand(store):
    alert_id = _post(store, "IRON_CONDOR")
    with store.connect() as conn:
        basket.add(conn, alert_id, NOW)
    item = _list(store, _books())["items"][0]
    lines = item["copy_legs"]
    assert len(lines) == 4 and all(l.split()[0] in ("BUY", "SELL") and "NFO:NIFTY" in l and l.split()[1] == "75" for l in lines)
    assert "never places" in item["never_an_order"]
    assert any("Max loss" in line for line in basket.words(item))


def test_the_route_adds_lists_and_removes_and_has_no_order_path(store):
    alert_id = _post(store)
    app = FastAPI()
    app.include_router(router.build_router(store, now=lambda: NOW, read_books=lambda s: {k: v for k, v in _books().items() if k in s},
                                           margin=lambda legs: {"state": "ok", "final": 31000.0}))
    client = TestClient(app)
    assert client.post(router.PATH, json={"alert_id": "nope"}).status_code == 400
    added = client.post(router.PATH, json={"alert_id": alert_id}).json()
    body = client.get(router.PATH).json()
    [item] = body["items"]
    assert item["basket_id"] == added["basket_id"] and body["words"][str(item["basket_id"])]
    assert client.post(f"{router.PATH}/{item['basket_id']}/remove").json()["removed"] is True
    assert client.get(router.PATH).json()["items"] == [] and client.post(f"{router.PATH}/999/remove").status_code == 404
    paths = set(client.get("/openapi.json").json()["paths"])
    assert not any(word in p for p in paths for word in ("order", "place", "execute", "kite"))


def test_listing_an_empty_basket_creates_nothing(store):
    """A GET leaves the database as it was (the read-paths guard): the table is made by the first add, not by a read."""
    assert _list(store, _books())["items"] == []
    with store.connect() as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='strategy_basket'").fetchone() is None


def test_the_market_data_readers_are_read_only_and_ask_option_quotes_once():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        return httpx.Response(200, json={"quotes": {"NIFTY26NOV24000CE": {"leg": {"bidprice": 10.0, "askPrice": 11.0},
                                                                          "timestamp": NOW.isoformat()}}})
    books = router.market_books(["NIFTY26NOV24000CE"], httpx.MockTransport(handler))
    assert seen == [("GET", "/api/market/option-quotes", {"ts": "NIFTY26NOV24000CE"})]
    assert books["NIFTY26NOV24000CE"].bid == 10.0 and books["NIFTY26NOV24000CE"].ask == 11.0
    assert router.market_books(["X"], httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")))) == {}
