"""Suite-wide test setup (T-3391): every test starts on the one-account Kite registry (primary, the book), whatever
core/config/kite_limits.yaml ships (owner 12 Nov 2026: two accounts, B the book), so a test's result never depends on
the machine's account rows. A test of two accounts sets its own registry with monkeypatch. Imported by core/conftest.py
and by the conftest of a package whose tests also run on their own (core/broker/tests)."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def one_kite_account(monkeypatch):
    from shared.contracts import kite_session
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount(kite_session.PRIMARY_ACCOUNT, "Account A",
                                                                            kite_session.BOOK),))
