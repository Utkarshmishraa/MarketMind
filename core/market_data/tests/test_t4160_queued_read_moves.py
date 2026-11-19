"""T-4160 (19 Nov 2026 accounts batch): a read that waited for its slot on a Kite key behind the call that got the 403 was
answered TOKEN_EXPIRED by the at-once skip (G3 #6), though the other logged-in key could read it. Only the read that met the
403 was handed to the other key. Now the queued read is handed on the same way (one key; never a rejected token's second try).
The wait is simulated at the one place it ends: the key's token is rejected between the read's pick and its send (what a
slot wait behind the 403 does). Mocked transport and limiter, no Kite, no credentials."""
from __future__ import annotations

import asyncio

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers, self.text = status, body, {}, "x"

    def json(self):
        return self._body


OK = Reply(200, {"status": "success", "data": {"ok": True}})


class Kite:
    def __init__(self):
        self.seen = []

    async def get(self, url, params=None, headers=None):
        self.seen.append(headers["Authorization"].rsplit(":", 1)[1])
        return OK


@pytest.fixture
def keys(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))
    held = {"primary": ("keyO", "tokO"), "second": ("keyM", "tokM")}
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda account=None: held.get(account or "primary", (None, None)))

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    return held


def _read_with_book_key_rejected_while_queued(client):
    """The book's key (second) is rejected after the read picked it and before it was sent: the skip answers TOKEN_EXPIRED."""
    real = client._send_on

    async def send_on(account, api_key, token, fingerprint, *rest):
        if account == "second":
            client._set_rejected(fingerprint, True)      # the call ahead of this read got the 403 while it queued
            client._skip_rejected(fingerprint)           # the at-once answer of a read queued on a rejected token
        return await real(account, api_key, token, fingerprint, *rest)
    client._send_on = send_on

    async def go():
        CALLER.set("ideas")
        return await client._get("/quote")
    return asyncio.run(go())


def test_a_read_queued_on_a_key_that_was_rejected_meanwhile_is_read_by_the_other_key(keys, tmp_path):
    kite = Kite()
    client = KiteClient(tmp_path / "cache", client=kite)
    assert _read_with_book_key_rejected_while_queued(client) == {"ok": True}, "old: TOKEN_EXPIRED while the other key was logged in"
    assert kite.seen == ["tokO"], "read on the other key only; the rejected token is never sent"


def test_with_no_other_key_the_queued_read_still_fails_labelled_at_once(keys, tmp_path):
    keys.pop("primary")
    kite = Kite()
    client = KiteClient(tmp_path / "cache", client=kite)
    with pytest.raises(KiteError) as refused:
        _read_with_book_key_rejected_while_queued(client)
    assert refused.value.status == "TOKEN_EXPIRED" and kite.seen == []
