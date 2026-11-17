"""T-3848 (live 17 Nov 2026: "Check against Kite · match" was one combined check of both accounts, shown identically
and unlabelled under A, B and Both). The check now names the accounts it adds together (the Kite read's
accounts_read: id, letter, label, role; never a key), so the page can say it is one check of both together under any
choice. Fails on the old code (no ``covers``). Pure; no Kite. The per-account check itself is a follow-up."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.contracts import kite_session
from trades import kite_check

ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))
AT = datetime(2026, 11, 17, 5, 41, tzinfo=timezone.utc).isoformat()


@pytest.fixture(autouse=True)
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def _check(accounts_read):
    body = {"net": [{"tradingsymbol": "NIFTY25NOVFUT", "quantity": 0, "pnl": 100.0, "last_price": 25000.0}],
            **({"accounts_read": accounts_read} if accounts_read is not None else {})}
    positions = {"as_of": AT, "items": [], "day": {"date": "2026-11-17", "kite_book": {"booked": 100.0}}}
    return kite_check.check({"body": body, "at": AT}, positions)


def test_a_check_of_two_accounts_names_both():
    out = _check(["second", "primary"])
    assert out["state"] == "match"
    assert [(a["id"], a["label"], a["role"]) for a in out["covers"]] == [
        ("second", "Account B (main)", "book"), ("primary", "Account A", "tracked")]
    assert all(set(a) == {"id", "letter", "label", "role"} for a in out["covers"])   # never a key or token


def test_a_read_naming_no_account_is_the_primary_alone():
    assert [a["id"] for a in _check(None)["covers"]] == ["primary"]
