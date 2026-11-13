"""T-3391 (owner 12 Nov 2026 18:30): the app runs on whichever Kite key is logged in, so a login of either registered
account (another account's session file sits beside the primary one) moves the jobs loop's login stamp and restarts a
job waiting for a login. Only file times are read, never contents. Temp files; no Kite."""
from __future__ import annotations

import os

from jobs import loop
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


def test_t3391_a_login_of_either_account_moves_the_login_stamp(monkeypatch, tmp_path):
    primary = tmp_path / "session.env"
    primary.write_text("x", encoding="utf-8")
    os.utime(primary, ns=(1_000, 1_000))
    assert loop.login_stamp(str(primary)) == 1_000                           # one account: the file's own time
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    second = tmp_path / "session.second.env"
    second.write_text("x", encoding="utf-8")
    os.utime(second, ns=(2_000, 2_000))
    assert loop.login_stamp(str(primary)) == 2_000                           # the book's login counts
    assert loop.login_stamp("") is None
