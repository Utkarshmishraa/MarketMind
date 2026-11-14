"""T-3396: an account read of market-data can be pinned to one Kite account (GET /api/account/<name>?account=<id>): it
goes on that account's own key and budget only, never on another account's key, and an account that is not logged in
is a "not logged in" answer with no Kite call. Without ``account`` the read goes on the book's key as before (T-3391).

Old code: the ``account`` query was ignored, so a holdings or auctions read of the tracked account (A) went on the
book's key (B) and returned B's book. SIMULATED Kite only; no real credentials; nothing is ordered."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

import kite_limiter
from market_data import kite as kite_module
from market_data.kite import KiteClient
from market_data.tests.test_t1554_account_reads import sim_service_token
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

TWO = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))


class Kite:
    """SIMULATED Kite: answers every path; records (path, token) of each call."""

    def __init__(self):
        self.calls = []

    async def get(self, url, params=None, headers=None):
        self.calls.append((url.split("api.kite.trade", 1)[-1], headers["Authorization"].rsplit(":", 1)[1]))
        return httpx.Response(200, json={"status": "success", "data": [{"tradingsymbol": "SIMSTOCK"}]})


@pytest.fixture
def app(monkeypatch, tmp_path):
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    held = {"primary": ("keyA", "tokA"), "second": ("keyB", "tokB")}

    def creds(account=None):
        return held.get(account or "primary", (None, None))
    monkeypatch.setattr(kite_module, "read_session_credentials", creds)
    monkeypatch.setattr(insight_api, "read_session_credentials", creds)

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    kite = Kite()
    client = KiteClient(tmp_path, client=kite)
    http = TestClient(insight_api.create_app(data=InsightData(client, ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                             record=False), headers=sim_service_token(monkeypatch, tmp_path))   # T-3497
    return http, kite, held


def test_a_pinned_read_goes_on_that_accounts_key_only(app):
    http, kite, _ = app
    assert http.get("/api/account/holdings?account=primary").status_code == 200
    assert http.get("/api/account/auctions?account=second").status_code == 200
    assert http.get("/api/account/holdings").status_code == 200          # unpinned: the book's key, as before
    assert kite.calls == [("/portfolio/holdings", "tokA"), ("/portfolio/holdings/auctions", "tokB"),
                          ("/portfolio/holdings", "tokB")]               # old code: tokB for the first read too


def test_a_pinned_account_not_logged_in_is_said_with_no_kite_call(app):
    http, kite, held = app
    held.pop("second")
    r = http.get("/api/account/auctions?account=second")
    assert r.status_code == 503 and r.json()["status"] == "UNCONFIGURED"
    assert kite.calls == []                                              # never read on Account A's key instead
    assert http.get("/api/account/holdings?account=nobody").status_code == 404
