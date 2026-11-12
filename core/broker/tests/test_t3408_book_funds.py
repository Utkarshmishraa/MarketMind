"""T-3408 (owner 12 Nov 2026, two Kite keys): the funds behind Room today and the risk budget are read from the MAIN
BOOK's account (account B, kite_limits.yaml role book) on its own key; while B is not logged in, from the primary
account as before. Old code: always the primary account (A, tracked), so the book's day room used A's funds.
SIMULATED answers; no Kite, no real credentials."""
from __future__ import annotations

import pytest

from shared.contracts import gateway_reads, kite_session
from shared.contracts.kite_session import KiteAccount
from src.services import broker_positions as bp
from src.services import kite_auth_service as auth
from src.services import margins_service as ms

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
BODY = {"available": {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0}}


@pytest.fixture
def reads(monkeypatch):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    held = {"second": ("keyB", "tokB")}
    monkeypatch.setattr(auth, "credentials", lambda account=None: held.get(account or "primary", ("", "")))
    asked = []

    def headers(account=None):
        asked.append(("headers", account))
        return {"Authorization": f"token SIM:{account or 'primary'}"}

    def get_json(client, path, hdrs, account=None):
        asked.append((path, account))
        return BODY
    monkeypatch.setattr(bp, "_headers", headers)
    monkeypatch.setattr(bp, "_get_json", get_json)
    return held, asked


def test_t3408_the_books_funds_are_read_on_the_books_key(reads):
    _, asked = reads
    out = ms._read(object())
    assert out["opening_balance"] == 100000.0
    assert ("/user/margins/equity", "second") in asked                     # old code: (path, None), the primary


def test_t3408_with_the_book_not_logged_in_the_primary_answers_as_before(reads):
    held, asked = reads
    held.clear()
    ms._read(object())
    assert ("/user/margins/equity", None) in asked
