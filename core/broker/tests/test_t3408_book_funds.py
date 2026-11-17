"""T-3408 (owner 12 Nov 2026, two Kite keys): the funds behind Room today and the risk budget are read from the MAIN
BOOK's account (account B, kite_limits.yaml role book) on its own key. Old code: always the primary account (A, tracked),
so the book's day room used A's funds.

T-3850 (17 Nov 2026): while B had no session stored, the read silently used Account A's funds under the main book's
name. Now the book's funds are ONLY ever B's: B not logged in says "Account B (main) not logged in: cash not read",
and A's funds are read only when asked for by name (``?account=primary``), labelled as A's.
T-3851: a stale stored token of B (Kite rejects it) is the same "not logged in" for B's cash, said in words, never
A's money in its place. SIMULATED answers; no Kite, no real credentials."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import gateway_reads, kite_session
from shared.contracts.kite_session import KiteAccount
from src.controllers import broker_controller
from src.services import broker_positions as bp
from src.services import kite_auth_service as auth
from src.services import margins_service as ms

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
BODY = {"available": {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0}}


@pytest.fixture
def reads(monkeypatch):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setattr(ms, "_off_market", lambda: False)
    held = {"primary": ("keyA", "tokA"), "second": ("keyB", "tokB")}
    rejected: set[str] = set()
    monkeypatch.setattr(auth, "credentials", lambda account=None: held.get(account or "primary", ("", "")))
    asked = []

    def headers(account=None):
        key, token = held.get(account or "primary", ("", ""))
        if not key or not token:
            raise bp.KiteUnconfigured("not configured")
        return {"Authorization": f"token SIM:{account or 'primary'}"}

    def get_json(client, path, hdrs, account=None):
        asked.append((path, account))
        if (account or "primary") in rejected:
            raise bp.KiteSessionInvalid("token rejected")
        return BODY
    monkeypatch.setattr(bp, "_headers", headers)
    monkeypatch.setattr(bp, "_get_json", get_json)
    ms.clear_cache()
    yield held, asked, rejected
    ms.clear_cache()


def route(query: str = ""):
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app).get("/kite/margins" + query)


def test_t3408_the_books_funds_are_read_on_the_books_key_and_named(reads):
    _, asked, _ = reads
    out = ms._read(object())
    assert out["opening_balance"] == 100000.0
    assert ("/user/margins/equity", "second") in asked                     # old code: (path, None), the primary
    assert out["account"] == {"id": "second", "letter": "b", "label": "Account B (main)", "role": "book"}


def test_t3850_with_the_book_not_logged_in_its_cash_is_not_read_and_never_account_a(reads):
    held, asked, _ = reads
    del held["second"]
    with pytest.raises(ms.MarginsError) as error:
        ms._read(object())
    assert error.value.code == ms.SESSION_INVALID and error.value.account == "second"
    assert asked == []                                                     # old code: read A's funds as the book's
    response = route()
    assert response.status_code == 503
    body = response.json()
    assert body["detail"] == "SESSION_INVALID" and body["account"]["label"] == "Account B (main)"
    assert body["reason"] == "Account B (main) not logged in: cash not read."
    assert "opening_balance" not in body


def test_t3850_account_a_funds_are_read_only_when_asked_and_labelled_as_a(reads):
    held, asked, _ = reads
    del held["second"]
    response = route("?account=primary")
    assert response.status_code == 200
    body = response.json()
    assert body["account"]["label"] == "Account A" and body["account"]["role"] == "tracked"
    assert asked == [("/user/margins/equity", None)]
    assert route("?account=zzz").status_code == 404


def test_t3851_a_stale_stored_token_of_the_book_says_b_is_not_logged_in(reads):
    _, asked, rejected = reads
    rejected.add("second")                                                 # B's yesterday token, still stored
    response = route()
    assert response.status_code == 503 and response.headers.get(kite_session.UNAVAILABLE_HEADER)
    assert response.json()["reason"] == "Account B (main) not logged in: cash not read."
    assert asked == [("/user/margins/equity", "second")]                   # A's money never read in its place
    a = route("?account=primary")                                          # A logged in: its own cash, labelled
    assert a.status_code == 200 and a.json()["account"]["id"] == "primary"


def test_t3850_each_account_holds_its_own_answer(reads):
    _, asked, _ = reads
    clock = [0.0]
    book = ms.margins(object(), now=lambda: clock[0])
    a = ms.margins(object(), now=lambda: clock[0], account="primary")
    assert book["account"]["id"] == "second" and a["account"]["id"] == "primary"
    assert ms.margins(object(), now=lambda: clock[0])["account"]["id"] == "second"   # from its own held answer
    assert asked == [("/user/margins/equity", "second"), ("/user/margins/equity", None)]
