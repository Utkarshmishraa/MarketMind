"""T-3849 (17 Nov 2026, both Kite accounts, read-only check): market-data's charges check (GET /api/kite/charges/today)
and the Kite alert trigger history had no account: every read went on the main book's key, so the trades service showed
Account B's charges and alerts under Account A too.

Old code: ``?account=`` was ignored by /api/kite/charges/today (B's key, one cached answer for every caller) and the
alert history took no account. Fails on the old code: the account's own key is not used and the answer names no
account. SIMULATED Kite (a fake async client recording the Authorization header's api key per call); fixture key
strings per account, never a real credential; no orders."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import kite as kite_module
from market_data import kite_charges as kc
from market_data.kite import KiteClient
from market_data.tests.test_t3393_kite_charges import FILLS, kite_charges_row
from shared.contracts import kite_session

UUID = "550e8400-e29b-41d4-a716-446655440000"


class Kite:
    """SIMULATED Kite: GET /trades, POST /charges/orders and GET /alerts/{uuid}/history; records (method, path, key)."""

    def __init__(self):
        self.calls = []

    @staticmethod
    def _key(headers):
        return str((headers or {}).get("Authorization") or "").removeprefix("token ").split(":")[0]

    async def get(self, url, params=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.calls.append(("GET", path, self._key(headers)))
        if path.startswith("/alerts/"):
            return httpx.Response(200, json={"status": "success", "data": []})
        return httpx.Response(200, json={"status": "success", "data": FILLS[:1]})

    async def post(self, url, json=None, headers=None):
        self.calls.append(("POST", url.split("api.kite.trade", 1)[-1], self._key(headers)))
        return httpx.Response(200, json={"status": "success", "data": [kite_charges_row(o, 27.6) for o in json]})


@pytest.fixture
def http(monkeypatch, tmp_path):
    import kite_limiter
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    async def acquire(family, account=None):
        return None

    def credentials(*_a, account=None, **_k):   # fixture strings: each account's own (fake) key
        return f"key-{account or 'primary'}", f"session-{account or 'primary'}"
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_module, "read_session_credentials", credentials)
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "tracked"),
                                                   kite_session.KiteAccount("second", "Account B (main)", "book")))
    kc.clear_cache()
    kite = Kite()
    app = insight_api.create_app(data=InsightData(KiteClient(tmp_path, client=kite), ttl=0),
                                 store=SnapshotStore(tmp_path / "s.db"), record=False)
    yield TestClient(app), kite
    kc.clear_cache()


def test_charges_account_reads_kite_on_that_accounts_key_and_names_it(http):
    client, kite = http
    a = client.get(kc.ROUTE, params={"account": "primary"})
    assert a.status_code == 200 and a.json()["account"] == "primary"          # old code: no account in the answer
    assert {key for _, _, key in kite.calls} == {"key-primary"}                # old code: key-second (the book's)
    kite.calls.clear()
    b = client.get(kc.ROUTE, params={"account": "second"}).json()             # its own read, never A's kept answer
    assert b["account"] == "second" and [(m, p) for m, p, _ in kite.calls] == [("GET", "/trades"),
                                                                            ("POST", "/charges/orders")]
    assert {key for _, _, key in kite.calls} == {"key-second"}
    assert client.get(kc.ROUTE, params={"account": "nobody"}).status_code == 404


def test_charges_account_alert_history_reads_on_that_accounts_key(http):
    client, kite = http
    assert client.get(f"/api/account/alerts/{UUID}/history", params={"account": "primary"}).status_code == 200
    assert kite.calls == [("GET", f"/alerts/{UUID}/history", "key-primary")]    # old code: key-second
    assert client.get(f"/api/account/alerts/{UUID}/history", params={"account": "nobody"}).status_code == 404
