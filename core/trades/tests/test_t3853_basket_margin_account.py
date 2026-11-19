"""T-3853 / T-3940 (17 Nov 2026, both Kite accounts, read-only check): the pair card and Portfolio risk said "Margin
not read: a tracked account's pair: Kite's margin is read for your own account only" for Account A, whose own Kite key
was logged in, and "Margin for the pair ...; the legs alone ..., so the hedge saves Rs 0.00" for Account B's five
single calls (no pair at all).

Root cause: trades.kite_calcs.basket_legs refused every leg that carried an account tag, and market-data's basket
margin could only be asked on its default key; margin_block had one wording, a pair's. Now a tracked account's legs are
asked with ``account=<its id>`` (priced on that account's own key) and legs that are not one hedged pair are worded as
legs. Fails on the old code: the tracked legs are never asked (state not_read) and the single legs read "the pair".
Every value is SIMULATED; market-data is an httpx MockTransport; no Kite, no network, no orders, no sleeps."""
from __future__ import annotations

import httpx
import pytest

from shared.contracts import kite_session, market_data_client
from trades import hedges
from trades import portfolio_risk as pr
from trades.kite_calcs import BasketMargins, basket_account, basket_legs, margin_block
from trades.tests.test_t3397_kite_calcs import MarketData, _items
from trades.tests.test_t3528_portfolio_risk import BOOK, NOW, _Book, _Tracker

A_TAG = {"id": "primary", "label": "Account A", "role": "tracked"}
PAIR = {"initial": 245000.0, "final": 112500.5, "benefit": 132499.5, "legs": [], "fetched_at": "x"}
SINGLE = {"initial": 149230.5, "final": 149230.5, "benefit": 0.0, "legs": [], "fetched_at": "x"}


def _tracked_pair():
    items = [{**i, "account": A_TAG} for i in _items()]
    nifty = next(g for g in hedges.annotate(items) if g["underlying"] == "NIFTY")
    return items, nifty


def _margins(md):
    return BasketMargins(transport=httpx.MockTransport(md), spawn=lambda fn: fn())


def test_basket_margin_account_a_tracked_accounts_pair_is_priced_on_its_own_key():
    items, nifty = _tracked_pair()
    by_id = {i["id"]: i for i in items}
    assert basket_legs(nifty, by_id) == (["NFO:NIFTY26JANFUT:BUY:75:NRML", "NFO:NIFTY26JAN25000PE:BUY:75:NRML"], None)
    assert basket_account(nifty, by_id) == "primary"
    md = MarketData({market_data_client.BASKET_MARGIN_PATH: (200, {**PAIR, "account": "primary"})})
    margins = _margins(md)
    margins.annotate([nifty], items)
    [block] = margins.annotate([nifty], items)
    assert block["margin"]["state"] == "ok" and block["margin"]["margin"] == 112500.5   # old code: not_read
    assert ("account", "primary") in md.params[0]                                        # asked for THAT account
    assert block["margin"]["line"].startswith("Margin for the pair ₹1,12,500.50; the legs alone ₹2,45,000.00")


def test_basket_margin_account_the_main_books_legs_are_asked_as_before():
    items = _items()                                       # no account tag: the main book's legs
    nifty = next(g for g in hedges.annotate(items) if g["underlying"] == "NIFTY")
    assert basket_account(nifty, {i["id"]: i for i in items}) is None
    md = MarketData({market_data_client.BASKET_MARGIN_PATH: (200, PAIR)})
    margins = _margins(md)
    margins.annotate([nifty], items)
    assert margins.annotate([nifty], items)[0]["margin"]["state"] == "ok"
    assert not [v for k, v in md.params[0] if k == "account"]


def test_basket_margin_account_an_answer_priced_on_another_key_is_never_shown_as_this_accounts():
    """A market-data that does not know ``account`` ignores it and answers on its default key (no ``account`` in the
    answer): the tracked account's margin stays not read, with the reason in plain words."""
    items, nifty = _tracked_pair()
    margins = _margins(MarketData({market_data_client.BASKET_MARGIN_PATH: (200, PAIR)}))
    margins.annotate([nifty], items)
    block = margins.annotate([nifty], items)[0]["margin"]
    assert block == {"state": "not_read", "word": "not read",
                     "reason": "this account's margin was not read on its own Kite key"}


def test_basket_margin_account_legs_of_two_accounts_are_one_refusal():
    items, nifty = _tracked_pair()
    by_id = {i["id"]: i for i in items}
    by_id["nf"] = {**by_id["nf"], "account": None}
    legs, why = basket_legs(nifty, by_id)
    assert legs is None and "two Kite accounts" in why


def test_basket_margin_account_single_leg_wording_names_no_pair_and_no_zero_saving():
    line = margin_block(SINGLE, pair=False)["line"]
    assert line == "Margin for these legs ₹1,49,230.50"                 # old: "Margin for the pair ...; the hedge saves ₹0.00"
    saved = margin_block({**SINGLE, "final": 100000.0, "benefit": 49230.5}, pair=False)["line"]
    assert saved == ("Margin for these legs ₹1,00,000.00; each leg alone adds up to ₹1,49,230.50, so holding them "
                     "together saves ₹49,230.50")
    assert "pair" not in margin_block(SINGLE, pair=False)["basis"]


def test_basket_margin_account_portfolio_risk_reads_a_tracked_accounts_margin_and_words_it_as_legs(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "tracked"),
                                                   kite_session.KiteAccount("second", "Account B (main)", "book")))
    md = MarketData({market_data_client.BASKET_MARGIN_PATH: (200, {**SINGLE, "account": "primary"})})
    transport = httpx.MockTransport(md)
    engine = pr.PortfolioRisk(_Tracker(BOOK[:2]), _Book(), transport=transport,
                              margins=BasketMargins(transport=transport, spawn=lambda fn: fn()))
    engine.read(NOW)
    block = engine.read(NOW)["margin"]["primary"]
    assert block["state"] == "ok" and block["margin"] == 149230.5       # old code: not_read, "a tracked account's pair"
    assert block["line"] == "Margin for these legs ₹1,49,230.50" and block["account"]["label"] == "Account A"
    asked = [params for path, params in zip(md.paths, md.params) if path == market_data_client.BASKET_MARGIN_PATH]
    assert asked and all(("account", "primary") in params for params in asked)
