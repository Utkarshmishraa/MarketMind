"""T-3582 (review 14 Nov 2026): Trades shows today's M2M (the move from the previous close, before charges) beside the
positions P&L from entry. The day net already carries ``m2m.gross`` / ``m2m.reason`` (fills_basis.day_net); totals()
passes them on for the book and for a tracked account, a reason (never 0) when the figure is unknown. Pure; no Kite."""
from __future__ import annotations

import pytest

from shared.contracts import kite_session
from trades import fills_basis, view_parts

ROLES = (kite_session.KiteAccount("primary", "Owner", "tracked"), kite_session.KiteAccount("second", "Mother", "book"))


def _body(m2m: dict, tracked: list[dict] | None = None) -> dict:
    return {"day": {"date": "2026-11-13", "view": {"session": "2026-11-13", "words": "Fri 13 Nov", "is_today": False},
                    "day_net": {"value": 1200.0, "charges": 40.0, "m2m": m2m, "tracked": tracked or []}},
            "items": []}


def test_t3582_book_today_carries_the_m2m_from_the_day_net():
    legs = [{"name": "a", "status": "OPEN", "book_gross": 900.0, "open_pnl": 900.0, "realised_today": 0.0,
             "unrealised_today": 350.0, "charges_today": 0.0},
            {"name": "b", "status": "CLOSED", "book_gross": 300.0, "realised_today": 300.0, "unrealised_today": 0.0,
             "charges_today": 40.0}]
    m2m = fills_basis.day_net(legs)["m2m"]
    today = view_parts.totals(_body(m2m), [])["today"]
    assert today["m2m"] == 650.0 and today["m2m_reason"] is None        # old code: no m2m key at all
    assert today["net"] == 1200.0                                        # the headline is unchanged, never mixed


def test_t3582_unknown_m2m_is_none_with_its_reason_never_zero():
    today = view_parts.totals(_body({"gross": None, "reason": "a: figure unknown"}), [])["today"]
    assert today["m2m"] is None and today["m2m_reason"] == "a: figure unknown"
    missing = view_parts.totals(_body({}), [])["today"]
    assert missing["m2m"] is None and missing["m2m_reason"]


@pytest.fixture
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def test_t3582_a_tracked_account_gets_its_own_m2m(roles):
    body = _body({"gross": 10.0}, tracked=[{"account": "primary", "value": 5.0, "m2m": {"gross": -75.5}},])
    assert view_parts.totals(body, [], "primary")["today"]["m2m"] == -75.5
    assert view_parts.totals(body, [])["today"]["m2m"] == 10.0           # the book's own, not the tracked one's
    bare = view_parts.totals(_body({"gross": 10.0}, tracked=[{"account": "primary", "value": 5.0}]), [], "primary")
    assert bare["today"]["m2m"] is None and bare["today"]["m2m_reason"]
