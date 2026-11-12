"""T-3419 (owner 12 Nov 2026 23:00: "Performance showed 0 closed for B with no way to see A; both users' data managed
properly with an A/B option"): every money read takes ``?account=a|b|both``. A or B: that account's rows and figures
only; both: each account's own figures side by side (never one mixed total) and every row named by its account; no
choice: the main book's (Account B). Fixed two-account data, fixed clock; no Kite, no network.

Old code: the Trades view mixed both accounts' rows and gave only the book's totals; Performance and the closed range
had no way to ask for A or both (a letter was refused); the day review summed both accounts' trades."""
from __future__ import annotations



import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from trades import analytics_router
from trades.personal_routes import range_by_account
from trades.tests.test_trades_view import CLOSED_TODAY, NOW, OPEN, FakeTracker, leg
from trades.trades_view import TradesView, scoped, trades_view_router

TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))
A_TAG = {"id": "primary", "label": "Account A", "role": "tracked"}


@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)


def two_account_tracker() -> FakeTracker:
    """B (the book): one open leg (+1500) and its closed legs; A (tracked): one open leg (+9000) and one closed leg."""
    t = FakeTracker()
    a_open = {**OPEN, "id": "oa", "tradingsymbol": "INFY26NOVFUT", "pnl": 9000.0, "account": A_TAG}
    t.body = {**t.body, "items": [t.body["items"][0], a_open, CLOSED_TODAY]}
    t.body["day"] = {**t.body["day"], "day_net": {**t.body["day"]["day_net"], "tracked": [
        {"account": "primary", "label": "Account A", "role": "tracked", "value": -700.0, "state": "LIVE", "stale": False,
         "words": "live"}]}}
    book = [{**x, "position_key": f"second|NFO|{x['tradingsymbol']}|NRML"} for x in t.closed_items]
    a_leg = {**leg(9, "2026-11-06", -1200.0), "position_key": "NFO|INFY26NOVFUT|NRML"}
    t.closed_items = [*book, a_leg]
    return t


def served(choice):
    view = TradesView(two_account_tracker(), clock=lambda: NOW)
    view.build()
    return view.body(None, kite_session.account_scope(choice))


def test_the_choice_resolves_letters_both_and_the_book_default(two):
    scope = kite_session.account_scope
    assert scope(None) == ("second",) and scope("") == ("second",)          # no choice: the main book (B)
    assert scope("a") == ("primary",) and scope("b") == ("second",) and scope("B") == ("second",)
    assert scope("both") == ("primary", "second") and scope("second") == ("second",)
    assert scope("c") == ("second",)                                         # a letter with no row: the book's
    with pytest.raises(ValueError):
        scope("nobody")
    assert kite_session.account_meta("primary") == {"id": "primary", "letter": "a", "label": "Account A", "role": "tracked"}


def test_one_account_machine_reads_b_as_its_one_account():
    assert kite_session.account_scope("b") == ("primary",) and kite_session.account_scope("both") == ("primary",)


def test_b_is_the_books_rows_and_figures_only(two):
    body = served("b")
    parts = body["parts"]
    assert [r["id"] for r in parts["open"]["rows"]] == ["o1"]                  # old: A's open leg listed too
    assert all("account" not in r for r in parts["open"]["rows"] + parts["closed"]["rows"])
    assert "c9" not in {r["id"] for r in parts["closed"]["rows"]}
    t = parts["totals"]
    assert t["account"]["letter"] == "b" and t["today"]["net"] == 3400.0 and t["today"]["open"] == 1500.0
    assert t["week"]["net"] == 1750.0                                          # 2000 - 500 + 250: B's week only
    assert parts["results"]["account"]["letter"] == "b" and parts["results"]["row"]["trades"] == 5
    assert [a["letter"] for a in body["account_choices"]] == ["a", "b"] and body["accounts"][0]["id"] == "second"


def test_a_is_the_tracked_accounts_rows_and_its_own_figures(two):
    parts = served("a")["parts"]
    assert [r["id"] for r in parts["open"]["rows"]] == ["oa"] and [r["id"] for r in parts["closed"]["rows"]] == ["c9"]
    t = parts["totals"]
    assert t["account"]["letter"] == "a"
    assert (t["today"]["net"], t["today"]["open"], t["today"]["trades"], t["today"]["lost"]) == (-700.0, 9000.0, 1, 1)
    assert t["week"]["net"] == -1200.0 and t["week"]["trades"] == 1
    assert parts["results"]["row"]["trades"] == 1 and parts["results"]["row"]["net"] == -1200.0


def test_both_is_each_accounts_figures_side_by_side_never_one_total(two):
    parts = served("both")["parts"]
    assert "today" not in parts["totals"]                                      # no mixed headline
    blocks = parts["totals"]["accounts"]
    assert [(b["account"]["letter"], b["today"]["net"], b["today"]["open"]) for b in blocks] == [
        ("a", -700.0, 9000.0), ("b", 3400.0, 1500.0)]
    assert [(b["account"]["letter"], b["row"]["trades"]) for b in parts["results"]["accounts"]] == [("a", 1), ("b", 5)]
    rows = parts["open"]["rows"]
    assert {(r["id"], r["account"]["letter"]) for r in rows} == {("o1", "b"), ("oa", "a")}   # each card names its account
    assert {r["account"]["letter"] for r in parts["closed"]["rows"]} == {"a", "b"}


def test_a_delta_read_is_cut_to_the_choice_too(two):
    parts = {"totals": {"state": "ok", "by_account": {"primary": {"today": {"net": 1.0}}, "second": {"today": {"net": 2.0}}}}}
    assert scoped(parts, ("primary",))["totals"]["today"]["net"] == 1.0
    assert "open" not in scoped(parts, ("second",))


def test_the_route_takes_the_choice_and_refuses_anything_else(two):
    view = TradesView(two_account_tracker(), clock=lambda: NOW)
    app = FastAPI()
    app.include_router(trades_view_router(view))
    client = TestClient(app)
    a = client.get("/api/trades/personal/view?account=a")
    b = client.get("/api/trades/personal/view")
    assert a.json()["parts"]["totals"]["account"]["letter"] == "a" and b.json()["parts"]["totals"]["account"]["letter"] == "b"
    assert a.headers["etag"] != b.headers["etag"]                             # a cached answer is never another's
    assert client.get("/api/trades/personal/view?account=both").json()["parts"]["totals"]["accounts"]
    assert client.get("/api/trades/personal/view?account=Bad!").status_code == 422
    assert client.get("/api/trades/personal/view?account=nobody").status_code == 422


def test_performance_takes_a_b_and_both(two):
    class Prepared:
        async def get(self, period, basis, account=None):
            return {"period": period, "account": kite_session.account_meta(account), "closed": {"primary": 3, "second": 0}[account]}
    app = FastAPI()
    app.include_router(analytics_router.analytics_router(Prepared()))
    client = TestClient(app)
    assert client.get("/api/trades/analytics").json()["account"]["letter"] == "b"            # default: the book
    a = client.get("/api/trades/analytics?account=a").json()
    assert a["account"]["letter"] == "a" and a["closed"] == 3                                 # old: 422 (no way to see A)
    both = client.get("/api/trades/analytics?account=both").json()
    assert [(r["account"]["letter"], r["closed"]) for r in both["accounts"]] == [("a", 3), ("b", 0)]
    assert [c["letter"] for c in both["account_choices"]] == ["a", "b"]


def test_the_closed_range_is_cut_and_summed_per_account(two):
    body = {"items": [{"id": "1", "position_key": "second|NFO|X|NRML", "net_since_entry": 100.0},
                      {"id": "2", "position_key": "second|NFO|Y|NRML", "net_since_entry": -40.0},
                      {"id": "3", "position_key": "NFO|Z|NRML", "net_since_entry": 5000.0}]}
    b = range_by_account(body, ("second",))
    assert [i["id"] for i in b["items"]] == ["1", "2"]
    assert [(s["account"]["letter"], s["net"], s["won"], s["lost"]) for s in b["accounts"]] == [("b", 60.0, 1, 1)]
    both = range_by_account(body, ("primary", "second"))
    assert [(s["account"]["letter"], s["net"]) for s in both["accounts"]] == [("a", 5000.0), ("b", 60.0)]
    assert {i["id"]: i["account"]["letter"] for i in both["items"]} == {"1": "b", "2": "b", "3": "a"}
