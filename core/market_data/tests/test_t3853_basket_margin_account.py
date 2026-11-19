"""T-3853 (17 Nov 2026, both Kite accounts, read-only check): market-data's basket margin (GET /api/kite/basket-margin)
took no account, so the trades service could ask only the main book's key and refused Account A's margin ("a tracked
account's pair: Kite's margin is read for your own account only") although A's own key was logged in.

Old code: ``?account=`` was ignored (one key, one kept answer for every caller) and the answer named no account. Fails
on the old code: the account's own key is not used, the answer has no ``account`` and an unknown account is not a 404.
SIMULATED Kite (a fake async client recording the Authorization header's api key per call); fixture key strings per
account, never a real credential; the only Kite request is the POST /margins/basket calculation, no orders."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import basket_margin as bm
from market_data import kite as kite_module
from market_data.kite import KiteClient
from market_data.tests.test_t3393_basket_margin import ANSWER, LEGS
from shared.contracts import kite_session


class Kite:
    """SIMULATED Kite: POST /margins/basket only; records (path, api key)."""

    def __init__(self):
        self.calls = []

    async def get(self, url, params=None, headers=None):   # pragma: no cover - the basket read never GETs
        raise AssertionError("no GET expected")

    async def post(self, url, json=None, headers=None):
        key = str((headers or {}).get("Authorization") or "").removeprefix("token ").split(":")[0]
        self.calls.append((url.split("api.kite.trade", 1)[-1].split("?")[0], key))
        return httpx.Response(200, json={"status": "success", "data": ANSWER})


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
    bm.clear_cache()
    kite = Kite()
    app = insight_api.create_app(data=InsightData(KiteClient(tmp_path, client=kite), ttl=0),
                                 store=SnapshotStore(tmp_path / "s.db"), record=False)
    yield TestClient(app), kite
    bm.clear_cache()


def test_basket_margin_account_is_calculated_on_that_accounts_key_and_named(http):
    client, kite = http
    a = client.get(bm.ROUTE, params={"leg": LEGS, "consider_positions": "false", "account": "primary"})
    assert a.status_code == 200 and a.json()["account"] == "primary"           # old code: no account in the answer
    assert kite.calls == [("/margins/basket", "key-primary")]                  # old code: whichever key was logged in
    kite.calls.clear()
    b = client.get(bm.ROUTE, params={"leg": LEGS, "consider_positions": "false", "account": "second"}).json()
    assert b["account"] == "second" and kite.calls == [("/margins/basket", "key-second")]   # never A's kept answer
    kite.calls.clear()
    again = client.get(bm.ROUTE, params={"leg": LEGS, "consider_positions": "false", "account": "primary"}).json()
    assert again["account"] == "primary" and kite.calls == []                  # A's own kept answer, no second call
    assert client.get(bm.ROUTE, params={"leg": LEGS, "account": "nobody"}).status_code == 404


def test_basket_margin_without_an_account_names_none(http):
    client, _kite = http
    body = client.get(bm.ROUTE, params={"leg": LEGS}).json()
    assert body["account"] is None and body["final"] == 61000.25
