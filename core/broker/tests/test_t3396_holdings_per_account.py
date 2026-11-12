"""T-3396 (live 12 Nov 19:15: both Kite accounts connected, Holdings showed only Account A's SHIPWAVES): the holdings
sync and the holdings read are per Kite account. GET /zerodha/holdings?account=<id> reads that account on its own
session (own snapshot, cache and failure memory), every row tagged with the account's id, label and role and whether
Kite lists it in an exchange auction (market-data's one auctions reader, T-3393, pinned to that account's key).

Old code: the ``account`` query was ignored (every read was the primary account's, untagged), so Account B's holdings
never showed and no auction warning existed. Mocked Kite reads, temp snapshots; no network, no real credentials, and
no holdings body is printed or logged."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.contracts import kite_session  # noqa: E402
from src.services import holdings_sync_service as svc  # noqa: E402
from src.services import insight_data_client as gw  # noqa: E402
from src.services import kite_auth_service as kas  # noqa: E402

TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))
KITE = {"primary": [{"tradingsymbol": "SHIPWAVES", "exchange": "BSE", "quantity": 10, "average_price": 20.0,
                     "last_price": 22.0, "pnl": 20.0, "close_price": 21.0}],
        "second": [{"tradingsymbol": "SIMSTOCK", "exchange": "NSE", "quantity": 5, "average_price": 100.0,
                    "last_price": 110.0, "pnl": 50.0, "close_price": 108.0}]}


@pytest.fixture
def server(monkeypatch, tmp_path):
    """One app; ``logged_in`` says which accounts hold a session; ``reads`` records each Kite read's account."""
    logged_in = {"primary", "second"}
    reads, gateway = [], []
    monkeypatch.setattr(svc, "_HOLDINGS_SNAPSHOT", tmp_path / "holdings_snapshot.json")
    monkeypatch.setattr(svc, "_CANDLE_DIR", tmp_path)
    monkeypatch.setenv("ZERODHA_SNAPSHOT_PATH", str(tmp_path / "holdings_snapshot.json"))
    monkeypatch.setitem(svc._SYNC_CACHE, "result", None)
    monkeypatch.setitem(svc._SYNC_CACHE, "at", 0)
    monkeypatch.setattr(svc, "_SYNC_CACHES", {})
    monkeypatch.setattr(svc, "_AUCTIONS", {})
    monkeypatch.setattr(svc, "_FAILURES", kas.FailureMemory())
    monkeypatch.setattr(svc, "_official_industries", lambda: ({}, None))
    monkeypatch.setattr(svc.broker_config_service, "list_accounts", lambda: [])
    monkeypatch.setattr(svc.broker_config_service, "get_active_account", lambda: None)
    monkeypatch.setattr("src.services.kite_auth_service.get_status", lambda account=None: {"connected": True})
    monkeypatch.setattr("src.services.offline_data_store.update_isin_map_from_holdings", lambda rows: None)
    monkeypatch.setattr("src.services.trade_journal.last_delivery_sales", lambda **kw: {})
    monkeypatch.setattr(kas, "current_fingerprint",
                        lambda account=None: f"fp-{account or 'primary'}" if (account or "primary") in logged_in else "")

    def direct(kite_account=None):
        account = kite_account or "primary"
        reads.append(account)
        return KITE[account], "kite_api"
    monkeypatch.setattr(svc, "_try_kite_api_direct", direct)

    def account_read(name, client=None, account=None):
        gateway.append((name, account))
        if account not in logged_in:
            raise gw.GatewayReadError("This Kite account is not logged in", "UNCONFIGURED")
        return [{"tradingsymbol": "SIMSTOCK", "auction_number": "21", "quantity": 5}] if account == "second" else []
    monkeypatch.setattr(gw, "account", account_read)
    from src.app_factory import create_app
    return TestClient(create_app()), logged_in, reads, gateway


def test_two_accounts_give_two_labelled_groups_on_their_own_sessions(monkeypatch, server):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    http, _, reads, gateway = server
    b = http.get("/zerodha/holdings?account=second")
    a = http.get("/zerodha/holdings?account=primary")
    assert b.status_code == 200 and a.status_code == 200
    rows_b, rows_a = b.json(), a.json()
    assert [r["symbol"] for r in rows_b] == ["SIMSTOCK"] and [r["symbol"] for r in rows_a] == ["SHIPWAVES"]   # old: A twice
    assert {(r["accountId"], r["accountLabel"], r["accountRole"]) for r in rows_b} == {("second", "Account B (main)", "book")}
    assert {(r["accountId"], r["accountRole"]) for r in rows_a} == {("primary", "tracked")}
    assert rows_b[0]["inAuction"] is True and rows_a[0]["inAuction"] is False    # the auction warning, per account
    assert b.headers["X-Holdings-Auctions"] == "read"
    assert reads == ["second", "primary"]                                       # each account read on its own session
    assert sorted(gateway) == [("auctions", "primary"), ("auctions", "second")]  # the one auctions reader, pinned
    # each account's own snapshot; never one file with both
    assert (svc._CANDLE_DIR / "holdings_snapshot.second.json").exists()
    assert "SIMSTOCK" not in (svc._CANDLE_DIR / "holdings_snapshot.json").read_text(encoding="utf-8")


def test_account_b_not_logged_in_says_so_and_a_still_shows(monkeypatch, server):
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    http, logged_in, reads, _ = server
    logged_in.discard("second")
    b = http.get("/zerodha/holdings?account=second")
    assert b.status_code == 503 and b.headers["X-Kite-Account-State"] == "not-logged-in"
    assert "not logged in" in b.json()["detail"]
    a = http.get("/zerodha/holdings?account=primary")
    assert a.status_code == 200 and [r["symbol"] for r in a.json()] == ["SHIPWAVES"]
    assert reads == ["primary"]                                                  # no Kite read for B
    assert http.get("/zerodha/holdings?account=nobody").status_code == 404


def test_one_account_reads_exactly_as_today(server):
    http, _, reads, gateway = server
    rows = http.get("/zerodha/holdings").json()            # the default read: untagged, no auctions read
    assert [r["symbol"] for r in rows] == ["SHIPWAVES"] and rows[0]["accountId"] is None and rows[0]["inAuction"] is None
    assert reads == ["primary"] and gateway == []
    tagged = http.get("/zerodha/holdings?account=primary").json()   # the page's read of the one account
    assert [r["symbol"] for r in tagged] == ["SHIPWAVES"] and tagged[0]["accountRole"] == "book"
    assert gateway == [("auctions", "primary")]


def test_an_unreadable_auctions_answer_is_unread_never_none_in_auction(monkeypatch, server):
    http, _, _, _ = server

    def down(name, client=None, account=None):
        raise gw.GatewayReadError("market-data unreachable", "DISCONNECTED")
    monkeypatch.setattr(gw, "account", down)
    r = http.get("/zerodha/holdings?account=primary")
    assert r.headers["X-Holdings-Auctions"] == "unread" and r.json()[0]["inAuction"] is None


def test_t3419_the_page_selectors_letter_reads_that_account_and_both_is_two_reads(monkeypatch, server):
    """T-3419: Holdings takes the page selector's letter (a = Account A, b = Account B); "both" is refused here (the
    page reads each account on its own login, side by side). Old code: a letter was an unknown account (404)."""
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    http, _, reads, _ = server
    b = http.get("/zerodha/holdings?account=b")
    a = http.get("/zerodha/holdings?account=a")
    assert [r["symbol"] for r in b.json()] == ["SIMSTOCK"] and b.json()[0]["accountId"] == "second"
    assert [r["symbol"] for r in a.json()] == ["SHIPWAVES"] and a.json()[0]["accountId"] == "primary"
    assert reads == ["second", "primary"]
    assert http.get("/zerodha/holdings?account=both").status_code == 422
