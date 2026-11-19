"""T-4039, the remainder (live 17 Nov 2026: "Check against Kite · match" was ONE check of both Kite accounts, shown
alike under A, B and Both; T-3848 only labelled it "one check of both together"). The combined check also set Kite's
rows of both accounts against the book's booked figure alone, so a sale booked in the other account read as a
difference of the book's.

Now each Kite account has its own check: its own rows of Kite's book against its own legs and its own book figure
(the tracker's ``day.kite_book_by_account``), named, and the Trades view serves A's, B's, or both side by side by the
account choice. An account the last pass did not read is "not compared", never a match. A one-account machine keeps
its one check. Fixed bodies shaped like the tracker's; pure; no Kite."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.contracts import kite_session
from trades import kite_check
from trades.trades_view import TradesView, scoped

ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))
NOW = datetime(2026, 11, 17, 5, 41, tzinfo=timezone.utc)
AT = NOW.isoformat()
A_TAG = {"id": "primary", "letter": "a", "label": "Account A", "role": "tracked"}


@pytest.fixture
def two(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def kite_read(accounts_read=("second", "primary")):
    """Kite's book: B booked +2,000 on a closed call and holds a put at +300; A holds a future at +9,000."""
    return {"at": AT, "error": None, "body": {"book_current": True, "accounts_read": list(accounts_read), "net": [
        {"tradingsymbol": "NIFTY26NOV25000CE", "quantity": 0, "pnl": 2000.0, "last_price": 80.0, "account_id": "second"},
        {"tradingsymbol": "NIFTY26NOV25000PE", "quantity": 150, "pnl": 300.0, "last_price": 110.0, "average_price": 108.0,
         "account_id": "second"},
        {"tradingsymbol": "INFY26NOVFUT", "quantity": 400, "pnl": 9000.0, "last_price": 1522.5, "average_price": 1500.0}]}}


def positions(a_booked=0.0):
    open_b = {"id": "ob", "status": "OPEN", "tradingsymbol": "NIFTY26NOV25000PE", "name": "NIFTY NOV 25000 PE",
              "side": "BUY", "quantity": 150, "avg_price": 108.0, "ltp": 110.0, "booked_today": 0.0}
    open_a = {"id": "oa", "status": "OPEN", "tradingsymbol": "INFY26NOVFUT", "name": "INFY NOV FUT", "side": "BUY",
              "quantity": 400, "avg_price": 1500.0, "ltp": 1522.5, "booked_today": 0.0, "account": A_TAG}
    closed_b = {"id": "cb", "status": "CLOSED", "tradingsymbol": "NIFTY26NOV25000CE", "name": "NIFTY NOV 25000 CE",
                "side": "BUY", "quantity": 0, "max_quantity": 150, "entry_price": 60.0, "realised": 2000.0, "closed_at": AT}
    return {"as_of": AT, "items": [open_b, open_a, closed_b],
            "day": {"date": "2026-11-17", "view": {"session": "2026-11-17", "is_today": True},
                    "kite_book": {"session": "2026-11-17", "booked": 2000.0, "gross": 2300.0},
                    "kite_book_by_account": {"second": {"session": "2026-11-17", "booked": 2000.0, "gross": 2300.0},
                                             "primary": {"session": "2026-11-17", "booked": a_booked, "gross": 9000.0}}}}


def test_each_account_is_checked_against_its_own_rows_and_its_own_book(two):
    b = kite_check.check(kite_read(), positions(), "second")
    a = kite_check.check(kite_read(), positions(), "primary")
    assert (b["state"], b["kite_total"], b["mm_total"]) == ("match", 2300.0, 2300.0)     # B: 2,000 booked + 300 open
    assert (a["state"], a["kite_total"], a["mm_total"]) == ("match", 9000.0, 9000.0)     # A: its future alone
    assert {r["symbol"] for r in b["rows"]} == {"NIFTY26NOV25000CE", "NIFTY26NOV25000PE"}   # never A's future
    assert [r["symbol"] for r in a["rows"]] == ["INFY26NOVFUT"]
    assert [c["label"] for c in b["covers"]] == ["Account B (main)"] and [c["label"] for c in a["covers"]] == ["Account A"]


def test_a_difference_in_one_account_is_that_accounts_alone(two):
    """Old: one combined check, so A's difference turned the one word shown under B as well."""
    read = kite_read()
    read["body"]["net"][2]["pnl"] = 8000.0                                    # Kite's figure for A's future differs
    assert kite_check.check(read, positions(), "primary")["state"] == "differences"
    assert kite_check.check(read, positions(), "second")["state"] == "match"


def test_an_account_the_last_pass_did_not_read_is_not_compared(two):
    out = kite_check.check(kite_read(accounts_read=("second",)), positions(), "primary")
    assert out["state"] == "not_compared" and "not read in the last pass" in out["reason"]
    assert [c["id"] for c in out["covers"]] == ["primary"]
    assert kite_check.check(kite_read(accounts_read=("second",)), positions(), "second")["state"] == "match"


def test_without_an_account_it_is_the_one_check_of_a_one_account_machine():
    read = kite_read()
    for row in read["body"]["net"]:
        row.pop("account_id", None)
    del read["body"]["accounts_read"]
    body = positions()
    body["items"][1].pop("account")
    body["day"]["kite_book"] = {"session": "2026-11-17", "booked": 2000.0, "gross": 11300.0}
    out = kite_check.check(read, body)
    assert (out["state"], out["kite_total"], out["mm_total"]) == ("match", 11300.0, 11300.0)
    assert [c["id"] for c in out["covers"]] == ["primary"]


class _Tracker:
    """The tracker as the view reads it: one positions body, one Kite read, no closed history."""
    on_change: list = []

    def __init__(self):
        self.kite_read = kite_read()

    def positions(self, now, status):
        return positions()

    def _closed_marker(self):
        return ("m", 0)

    def closed_trades(self, first, last):
        return {"items": []}


def test_the_view_serves_the_chosen_accounts_check_and_both_side_by_side(two):
    view = TradesView(_Tracker(), clock=lambda: NOW)
    view.build()
    kite = view.parts["kite"]
    assert set(kite["by_account"]) == {"primary", "second"}                   # old: one check, no accounts
    one = scoped(view.parts, ("second",))["kite"]
    assert one["state"] == "match" and one["kite_total"] == 2300.0 and one["account"]["label"] == "Account B (main)"
    a = scoped(view.parts, ("primary",))["kite"]
    assert a["kite_total"] == 9000.0 and a["account"]["label"] == "Account A"
    both = scoped(view.parts, ("primary", "second"))["kite"]
    assert [(blk["account"]["label"], blk["state"], blk["kite_total"]) for blk in both["accounts"]] == [
        ("Account A", "match", 9000.0), ("Account B (main)", "match", 2300.0)]
