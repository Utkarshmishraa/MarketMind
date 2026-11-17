"""T-4013 (owner 17 Nov 2026): a true "today after charges" figure per account beside the P&L from entry: today's move
(Kite's M2M, else the one worked out from your fills) less today's charges of that account. totals() serves it for the
book and for a tracked account (each its own charges, never the other's); a part not known gives no figure and a reason
naming that part, never a guess; before the day's first positions read no figure. Fails on the old code (no
after_charges; a tracked account had no charges). Pure; no Kite."""
from __future__ import annotations

import pytest

from shared.contracts import kite_session
from trades import view_parts

ROLES = (kite_session.KiteAccount("primary", "Owner", "tracked"), kite_session.KiteAccount("second", "Mother", "book"))
KITE = {"body": {"net": [{"m2m": 900.0, "account_id": "second"}], "book_session": "2026-11-17"}}


def _body(day_net: dict) -> dict:
    return {"day": {"date": "2026-11-17", "view": {"session": "2026-11-17", "words": "Today", "is_today": True},
                    "day_net": day_net}, "items": []}


@pytest.fixture(autouse=True)
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def test_book_after_charges_is_the_m2m_less_todays_charges():
    today = view_parts.totals(_body({"value": 1200.0, "charges": 40.0, "m2m": {"gross": 650.0}}), [])["today"]
    assert today["after_charges"] == 610.0 and today["after_charges_reason"] is None
    assert today["net"] == 1200.0                                 # the P&L from entry is unchanged, never mixed


def test_a_tracked_account_uses_its_own_charges_never_the_books():
    body = _body({"value": 1200.0, "charges": 40.0, "m2m": {"gross": 650.0},
                  "tracked": [{"account": "primary", "value": -300.0, "charges": 25.5, "m2m": {"gross": -200.0}}]})
    a = view_parts.totals(body, [], "primary")["today"]
    assert a["charges"] == 25.5 and a["after_charges"] == -225.5
    assert view_parts.totals(body, [], "second")["today"]["after_charges"] == 610.0


def test_charges_not_known_gives_no_figure_and_says_which_part():
    today = view_parts.totals(_body({"value": None, "charges": None, "reason": "NIFTY call: charges unknown",
                                     "m2m": {"gross": 650.0}}), [])["today"]
    assert today["after_charges"] is None
    assert today["after_charges_reason"] == "today's charges are not known (NIFTY call: charges unknown)"


def test_move_not_known_gives_no_figure_and_says_which_part():
    today = view_parts.totals(_body({"value": 5.0, "charges": 40.0, "m2m": {"gross": None, "reason": "a: figure unknown"}}),
                              [])["today"]
    assert today["after_charges"] is None
    assert today["after_charges_reason"] == "today's move is not known (a: figure unknown)"


def test_no_positions_read_today_no_figure():
    today = view_parts.totals(_body({"value": None, "charges": 40.0, "m2m": {"gross": 650.0}, "state": "NO_READ_TODAY",
                                     "reason": "no positions read yet on 2026-11-17"}), [])["today"]
    assert today["after_charges"] is None and today["after_charges_reason"] == "no positions read yet on 2026-11-17"


def test_kites_own_m2m_is_the_move_when_read():
    today = view_parts.totals(_body({"value": 1.0, "charges": 100.0, "m2m": {"gross": 650.0}}), [], kite_read=KITE)["today"]
    assert today["m2m_source"] == "kite" and today["after_charges"] == 800.0
