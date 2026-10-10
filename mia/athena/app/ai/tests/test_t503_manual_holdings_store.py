"""T-503 (11a F7-08, D-31): manual holdings live in a server-side store, not browser localStorage.

Fails on the old code: the routes do not exist (404) and src.services.manual_holdings_store is missing.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

AI_ROOT = Path(__file__).resolve().parents[1]
if str(AI_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_ROOT))

from src.controllers import holdings_controller  # noqa: E402
from src.services import holdings_sync_service  # noqa: E402
from src.services import manual_holdings_store as store  # noqa: E402

URL = "/zerodha/holdings/manual"
LAN = {"x-mia-lan-gateway": "1"}

# The exact shape PortfolioPage.jsx keeps in localStorage 'athena_portfolio_holdings'.
BROWSER_ROWS = [
    {"id": "a1b2c3", "instrument": "INFY", "name": "Infosys Ltd", "isin": "INE009A01021", "qty": 10, "avgCost": 1400.5,
     "ltp": 1500.25, "invested": 14005, "curVal": 15002.5, "pnl": 997.5, "netChg": 7.12, "dayChg": -0.4},
    {"id": "d4e5f6", "instrument": "tcs", "qty": 3, "avgCost": 3200, "ltp": 3100, "invested": 9600, "curVal": 9300,
     "pnl": -300, "netChg": -3.13, "dayChg": 0.2},
]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    app = FastAPI()
    app.include_router(holdings_controller.router)
    return TestClient(app)


def test_put_then_get_round_trips_rows_on_this_pc(client):
    saved = client.put(URL, json={"rows": BROWSER_ROWS})
    assert saved.status_code == 200
    body = client.get(URL).json()
    assert body["count"] == 2 and body["rupees"] is True and body["source"] == "manual-store"
    assert [r["instrument"] for r in body["rows"]] == ["INFY", "TCS"]  # order kept, symbol upper-cased
    assert body["rows"][0] == {**BROWSER_ROWS[0], "qty": 10.0, "invested": 14005.0}
    assert body["updatedAt"] and body["migratedAt"] is None
    assert client.get(URL).headers["cache-control"] == "no-store"


def test_put_replaces_the_whole_list(client):
    client.put(URL, json={"rows": BROWSER_ROWS})
    client.put(URL, json={"rows": BROWSER_ROWS[1:]})
    assert [r["id"] for r in client.get(URL).json()["rows"]] == ["d4e5f6"]
    client.put(URL, json={"rows": []})
    assert client.get(URL).json()["count"] == 0


def test_lan_read_has_quantity_and_percent_only_no_rupee_values(client):
    client.put(URL, json={"rows": BROWSER_ROWS})
    body = client.get(URL, headers=LAN).json()
    assert body["rupees"] is False
    for row in body["rows"]:
        assert set(row) == {"id", "instrument", "name", "isin", "qty", "netChg", "dayChg"}
    assert body["rows"][0]["qty"] == 10 and body["rows"][0]["netChg"] == 7.12
    for value in (1400.5, 1500.25, 14005, 15002.5, 997.5):
        assert str(value) not in client.get(URL, headers=LAN).text
    # an empty header value is still a gateway request (the gateway overwrites, middleware tests with !== null)
    assert client.get(URL, headers={"x-mia-lan-gateway": ""}).json()["rupees"] is False


def test_lan_writes_are_refused_and_change_nothing(client):
    client.put(URL, json={"rows": BROWSER_ROWS})
    put = client.put(URL, json={"rows": []}, headers=LAN)
    post = client.post(f"{URL}/import", json={"rows": [{"id": "x1", "instrument": "SBIN", "qty": 1}]}, headers=LAN)
    assert (put.status_code, put.json()) == (403, {"detail": "LAN_ACCESS_REFUSED"})
    assert (post.status_code, post.json()) == (403, {"detail": "LAN_ACCESS_REFUSED"})
    body = client.get(URL).json()
    assert body["count"] == 2 and body["migratedAt"] is None


def test_read_serves_the_store_and_never_calls_kite_or_the_network(client, monkeypatch):
    client.put(URL, json={"rows": BROWSER_ROWS})

    def forbidden(*args, **kwargs):
        raise AssertionError("manual holdings read must not reach Kite, MCP or the network")

    monkeypatch.setattr(holdings_sync_service, "sync_holdings", forbidden)
    monkeypatch.setattr(holdings_sync_service, "_try_kite_api_direct", forbidden)
    monkeypatch.setattr(holdings_sync_service, "_call_mcp", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    assert client.get(URL, headers=LAN).json()["count"] == 2
    assert client.get(URL).json()["count"] == 2


def test_import_is_one_time_and_idempotent(client):
    first = client.post(f"{URL}/import", json={"rows": BROWSER_ROWS}).json()
    assert (first["imported"], first["skipped"], first["alreadyMigrated"]) == (2, 0, False)
    assert first["migratedAt"] and first["count"] == 2

    again = client.post(f"{URL}/import", json={"rows": BROWSER_ROWS}).json()  # retry / second tab
    assert (again["imported"], again["skipped"], again["alreadyMigrated"]) == (0, 2, True)
    assert again["migratedAt"] == first["migratedAt"] and again["count"] == 2


def test_import_from_a_second_browser_merges_without_duplicates(client):
    client.post(f"{URL}/import", json={"rows": BROWSER_ROWS})
    other = [{**BROWSER_ROWS[0], "id": "zz9"},                       # same holding, different random id
             {"id": "q7", "instrument": "SBIN", "qty": 5, "avgCost": 800, "netChg": 1.0}]
    result = client.post(f"{URL}/import", json={"rows": other}).json()
    assert (result["imported"], result["skipped"]) == (1, 1)
    assert [r["instrument"] for r in result["rows"]] == ["INFY", "TCS", "SBIN"]


def test_import_into_a_list_already_saved_on_the_server_keeps_it(client):
    client.put(URL, json={"rows": BROWSER_ROWS[:1]})
    result = client.post(f"{URL}/import", json={"rows": BROWSER_ROWS}).json()
    assert (result["imported"], result["skipped"], result["count"]) == (1, 1, 2)


@pytest.mark.parametrize("body", [
    b'{"rows": [{"id": "n1", "instrument": "INFY", "qty": NaN}]}',
    b'{"rows": [{"id": "n1", "instrument": "INFY", "avgCost": Infinity}]}',
    b'{"rows": [{"id": "n1", "instrument": "INFY", "qty": -1}]}',
    b'{"rows": [{"id": "n1", "instrument": "", "qty": 1}]}',
    b'{"rows": [{"id": "n1", "instrument": "INFY", "qty": "ten"}]}',
    b'{"rows": [{"id": "n1", "instrument": "INFY", "qty": true}]}',
    b'{"rows": "INFY"}',
    b'{"holdings": []}',
    b'[1, 2]',
    b'not json',
])
def test_bad_bodies_are_refused_and_never_stored(client, body):
    client.put(URL, json={"rows": BROWSER_ROWS})
    for method, path in (("PUT", URL), ("POST", f"{URL}/import")):
        response = client.request(method, path, content=body, headers={"content-type": "application/json"})
        assert response.status_code == 422, (method, body)
    stored = client.get(URL).json()
    assert stored["count"] == 2 and stored["migratedAt"] is None


def test_too_many_rows_are_refused(client):
    rows = [{"id": f"r{i}", "instrument": "INFY", "qty": 1} for i in range(store.MAX_ROWS + 1)]
    assert client.put(URL, json={"rows": rows}).status_code == 422


def test_missing_or_duplicate_ids_get_their_own_id_and_unknown_fields_are_dropped(client):
    rows = [{"instrument": "INFY", "qty": 1, "secret": "x"}, {"id": "dup", "instrument": "TCS", "qty": 2},
            {"id": "dup", "instrument": "SBIN", "qty": 3}]
    body = client.put(URL, json={"rows": rows}).json()
    ids = [r["id"] for r in body["rows"]]
    assert len(set(ids)) == 3 and ids[1] == "dup"
    assert all("secret" not in r for r in body["rows"])


def test_store_uses_the_shared_wal_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    calls = []
    real = store.wealth_db.connect_db
    monkeypatch.setattr(store.wealth_db, "connect_db", lambda *a, **k: calls.append(1) or real(*a, **k))
    store.replace_rows(BROWSER_ROWS)
    store.read_rows()
    assert len(calls) == 2
    conn = real()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()
