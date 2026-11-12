"""T-3391 (owner 12 Nov 2026 18:30): two Kite accounts by ROLE. The second account (the mother's) is the main book and
the primary account (the owner's, with its history rows) is tracked. Trades lists the book's legs first, labels the
tracked ones, and every day figure (day net, open P&L, the week) is the book's alone: the tracked account's net is
beside it, never added. Mocked server, fixed clock; no Kite."""
from __future__ import annotations

import pytest

from shared.contracts import kite_session
from trades import view_parts
from trades.tests.test_t3313_kite_accounts import at, open_legs, poll, row, tracker  # noqa: F401 - fixture

ROLES = (kite_session.KiteAccount("primary", "Owner", "tracked"), kite_session.KiteAccount("second", "Mother", "book"))


@pytest.fixture
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def test_t3391_the_book_is_listed_first_and_only_the_tracked_account_is_labelled(tracker, roles):
    tracker, upstream = tracker
    upstream.books = {"primary": [row(symbol="INFY26NOVFUT")], "second": [row(symbol="TCS26NOVFUT")]}
    poll(tracker, upstream, at(10, 0))
    items = tracker.positions(at(10, 0, 5), "open")["items"]
    assert [i["tradingsymbol"] for i in items] == ["TCS26NOVFUT", "INFY26NOVFUT"]      # the book's leg first
    assert "account" not in items[0]
    assert items[1]["account"] == {"id": "primary", "label": "Owner", "role": "tracked"}


def test_t3391_no_mixed_totals_the_day_is_the_books_alone(tracker, roles):
    tracker, upstream = tracker
    upstream.books = {"primary": [], "second": [row(symbol="TCS26NOVFUT", qty=750, avg=800.0, ltp=810.0)]}
    poll(tracker, upstream, at(10, 0))
    alone = tracker.positions(at(10, 0, 5), "open")
    book_net = alone["day"]["day_net"]["value"]

    upstream.books["primary"] = [row(symbol="INFY26NOVFUT", qty=1500, avg=700.0, ltp=760.0)]   # the tracked account
    poll(tracker, upstream, at(10, 1))
    body = tracker.positions(at(10, 1, 5), "open")
    net = body["day"]["day_net"]
    assert net["value"] == book_net and net["scope"] == "BOOK" and net["scope_label"] == "Mother"
    assert [(a["account"], a["label"]) for a in net["tracked"]] == [("primary", "Owner")]
    # T-3419: each account's own totals block; the book's is the default, the tracked one's its own net
    book = view_parts.totals(body, [])
    assert book["today"]["net"] == book_net and book["account"]["label"] == "Mother"
    tracked = view_parts.totals(body, [], "primary")
    assert tracked["today"]["net"] == net["tracked"][0]["value"] and tracked["account"]["label"] == "Owner"


def test_t3391_open_pnl_is_the_books_alone(roles):
    body = {"day": {"date": "2026-11-12", "day_net": {"value": 10.0, "tracked": []}},
            "items": [{"status": "OPEN", "pnl": 100.0},
                      {"status": "OPEN", "pnl": 9000.0, "account": {"id": "primary", "label": "Owner", "role": "tracked"}}]}
    assert view_parts.totals(body, [])["today"]["open"] == 100.0          # old code: 9100 (the two accounts mixed)


def test_t3391_the_week_leaves_a_tracked_accounts_closed_legs_out(roles):
    positions = {"day": {"date": "2026-11-12", "day_net": {"value": 10.0, "tracked": []}}, "items": []}
    closed = [view_parts.closed_row({"id": "b", "position_key": "second|NFO|TCS26NOVFUT|NRML",
                                     "net_since_entry": 100.0, "exit_at": "2026-11-12T10:00:00+05:30"}),
              view_parts.closed_row({"id": "t", "position_key": "NFO|INFY26NOVFUT|NRML",
                                     "net_since_entry": 5000.0, "exit_at": "2026-11-12T10:00:00+05:30"})]
    assert "account" not in closed[0] and closed[1]["account"]["role"] == "tracked"
    week = view_parts.totals(positions, closed)["week"]
    assert week["net"] == 100.0 and week["trades"] == 1


def test_t3391_one_account_is_unchanged():
    assert len(kite_session.ACCOUNTS) == 1 and kite_session.book_account().id == "primary"
    from trades.personal_config import tracked_tag
    assert tracked_tag("NFO|X|NRML") is None and tracked_tag("second|NFO|X|NRML") is None   # nothing labelled
