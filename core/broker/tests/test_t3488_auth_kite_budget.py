"""T-3488: the server's two login calls to Kite (the profile check behind verify_token and the request-token exchange)
take a slot in the shared per-key Kite budget (core/kite_limiter.py) like every other Kite REST call; they used to go
straight to Kite with no budget. Fake credentials, stubbed httpx and limiter: no network, no Kite."""
from __future__ import annotations

import pytest

from src.services import kite_auth_service as auth


class Ok:
    status_code = 200
    text = "{}"

    def json(self):
        return {"status": "success", "data": {"access_token": "faketoken9", "user_id": "AB1234", "user_name": "Test"}}


@pytest.fixture
def slots(monkeypatch, tmp_path):
    saved = tmp_path / ".env.local"
    saved.write_text("ZERODHA_API_KEY=fakekey1\nZERODHA_ACCESS_TOKEN=faketoken1\n")
    monkeypatch.setattr(auth, "_ENV_LOCAL", saved)
    monkeypatch.setattr(auth, "_TOKEN_VALIDITY_CACHE", {"valid": None, "at": 0, "fingerprint": ""})
    monkeypatch.setattr(auth, "_VERIFY_STATE", {"unreachable": False})
    monkeypatch.setattr(auth, "_VERIFY_FAILURES", auth.FailureMemory())
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN", "ZERODHA_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert auth._kite_limiter is not None, "the shared Kite limiter must be importable in the server"
    order: list[tuple] = []
    monkeypatch.setattr(auth._kite_limiter, "acquire_sync",
                        lambda family, account=None, **_: order.append(("slot", family, account)) or 0.0)
    monkeypatch.setattr(auth.httpx, "get", lambda url, **_: order.append(("get", url)) or Ok())
    monkeypatch.setattr(auth.httpx, "post", lambda url, **_: order.append(("post", url)) or Ok())
    monkeypatch.setattr(auth, "notify_tracker_login", lambda: False)
    return order


def test_the_profile_check_takes_a_kite_slot_before_it_calls(slots):
    assert auth.verify_token() is True
    assert slots == [("slot", "other", None), ("get", auth._KITE_PROFILE_URL)]


def test_the_token_exchange_takes_a_kite_slot_before_it_posts(slots, monkeypatch):
    monkeypatch.setattr(auth, "verify_token", lambda *a, **k: False)   # not already connected: the exchange runs
    auth.exchange_request_token("fakekey2", "fakesecret2", "fixture-request-token")
    posts = [i for i, row in enumerate(slots) if row[0] == "post"]
    assert posts and slots[posts[0] - 1] == ("slot", "other", None)
