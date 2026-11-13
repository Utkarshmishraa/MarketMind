"""T-3313 (owner 12 Nov 2026): market data runs on ANY one Kite key, the one in the primary session file. Swapping that
key to another Zerodha account is config only: the reads go out with the new key at once, and the old key's remembered
rejection (kept across a restart) never blocks it. T-3391: a further registered account's key is used too when it is
logged in (test_t3391_two_keys.py); with one account registered only the primary session is read. Mocked transport;
no Kite."""
from __future__ import annotations

import asyncio

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import KiteClient, KiteError
from market_data.tests.test_rejected_kite_token import TOKEN_REJECTED, Reply


class Keys:
    """A Kite stand-in that rejects one token and answers every other; records the Authorization it saw."""

    def __init__(self, rejected: str):
        self.rejected, self.seen = rejected, []

    async def get(self, url, params=None, headers=None):
        self.seen.append(headers["Authorization"])
        if headers["Authorization"].endswith(":" + self.rejected):
            return TOKEN_REJECTED
        return Reply(200, {"status": "success", "data": {"ok": True}})


@pytest.fixture
def session(monkeypatch):
    held = {"creds": ("keyA", "tokA")}
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: held["creds"])

    async def granted(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", granted)
    return held


def test_t3313_market_data_runs_on_account_a_alone_then_on_account_b_alone(session, tmp_path):
    kite = Keys(rejected="nobody")
    client = KiteClient(tmp_path, client=kite)
    assert asyncio.run(client._get("/quote")) == {"ok": True}
    session["creds"] = ("keyB", "tokB")                       # the primary file now holds account B's key
    assert asyncio.run(client._get("/quote")) == {"ok": True}
    assert kite.seen == ["token keyA:tokA", "token keyB:tokB"]


def test_t3313_the_old_keys_rejection_never_blocks_the_new_key(session, tmp_path):
    first = Keys(rejected="tokA")
    with pytest.raises(KiteError):
        asyncio.run(KiteClient(tmp_path, client=first)._get("/quote"))       # A's token rejected and remembered
    session["creds"] = ("keyB", "tokB")
    second = Keys(rejected="tokA")
    restarted = KiteClient(tmp_path, client=second)                          # after a restart, on B's key
    assert asyncio.run(restarted._get("/quote")) == {"ok": True} and second.seen == ["token keyB:tokB"]


def test_t3313_one_account_reads_only_the_primary_session(monkeypatch, tmp_path):
    """With one account registered, market-data asks for the primary session only (no account argument)."""
    asked = []

    def creds(*args, **kwargs):
        asked.append((args, kwargs))
        return "keyA", "tokA"
    monkeypatch.setattr(kite_mod, "read_session_credentials", creds)

    async def granted(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", granted)
    asyncio.run(KiteClient(tmp_path, client=Keys(rejected="none"))._get("/instruments/historical/1/minute"))
    assert asked == [((), {})]
