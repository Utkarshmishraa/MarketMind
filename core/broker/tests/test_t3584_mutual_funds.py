"""T-3584 (owner 14 Nov 2026): Trades > Holdings shows each Kite account's mutual funds and SIPs, read only.

GET /zerodha/holdings/mutual-funds reads Kite GET /mf/holdings and GET /mf/sips (Kite Connect v3 mutual funds,
https://kite.trade/docs/connect/v3/mutual-funds/, retrieved 2026-11-14) per account through market-data's one Kite
caller, pinned to that account's key; Kite's pnl, last_price and last_price_date pass through unchanged; an account
not logged in says so (never an empty book); the market-data reads are GET only. Old code: no such route (404) and no
mf read in gateway_reads. SIMULATED Kite answers, no network, no credentials."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.contracts import gateway_reads, kite_session  # noqa: E402
from src.services import insight_data_client as gw  # noqa: E402
from src.services import mutual_funds_service as mf  # noqa: E402

TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))
FUNDS = {"primary": [{"folio": "1", "fund": "SIM INDEX FUND - DIRECT", "tradingsymbol": "INF000SIM001",
                      "average_price": 78.43, "last_price": 84.86, "last_price_date": "2026-11-13", "pnl": 245.9,
                      "quantity": 100.0, "pledged_quantity": 0},
                     {"folio": "2", "fund": "SIM DEBT FUND", "tradingsymbol": "INF000SIM002", "average_price": 10.0,
                      "last_price": None, "last_price_date": "", "pnl": None, "quantity": 5.0}],
         "second": []}
SIPS = {"primary": [{"sip_id": "s1", "fund": "SIM INDEX FUND - DIRECT", "tradingsymbol": "INF000SIM001",
                     "status": "ACTIVE", "frequency": "monthly", "transaction_type": "BUY", "instalment_amount": 1000.0,
                     "instalment_day": 10, "next_instalment": "2026-12-10"},
                    {"sip_id": "s2", "fund": "SIM DEBT FUND", "tradingsymbol": "INF000SIM002", "status": "ACTIVE",
                     "frequency": "weekly", "transaction_type": "BUY", "instalment_amount": 500.0},
                    {"sip_id": "s3", "fund": "SIM DEBT FUND", "tradingsymbol": "INF000SIM002", "status": "PAUSED",
                     "frequency": "monthly", "transaction_type": "BUY", "instalment_amount": 2000.0}],
        "second": []}


@pytest.fixture
def server(monkeypatch):
    logged_in, gateway = {"primary", "second"}, []
    monkeypatch.setattr(mf, "_CACHE", {})
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)

    def account_read(name, client=None, account=None):
        gateway.append((name, account))
        if account not in logged_in:
            raise gw.GatewayReadError("This Kite account is not logged in", "TOKEN_EXPIRED")
        return {"mf_holdings": FUNDS, "mf_sips": SIPS}[name][account]
    monkeypatch.setattr(gw, "account", account_read)
    from src.app_factory import create_app
    return TestClient(create_app()), logged_in, gateway


def test_the_mf_reads_are_named_kite_get_paths():
    assert gateway_reads.ACCOUNT_PATHS["mf_holdings"] == "/mf/holdings"        # old code: KeyError
    assert gateway_reads.ACCOUNT_PATHS["mf_sips"] == "/mf/sips"


def test_each_account_gets_its_own_funds_and_sips_with_kites_own_numbers(server):
    http, _, gateway = server
    r = http.get("/zerodha/holdings/mutual-funds")
    assert r.status_code == 200                                                 # old code: 404
    a, b = r.json()["accounts"]
    assert (a["id"], a["letter"], b["id"], b["letter"]) == ("primary", "a", "second", "b")
    assert a["ok"] and b["ok"] and b["funds"] == [] and b["summary"]["funds"] == 0
    first = a["funds"][0]
    assert (first["pnl"], first["nav"], first["navDate"], first["averageNav"]) == (245.9, 84.86, "2026-11-13", 78.43)
    assert first["value"] == pytest.approx(8486.0)                              # units x Kite's NAV
    s = a["summary"]
    assert s["funds"] == 2 and s["unvalued"] == 1 and s["pnl"] == pytest.approx(245.9)
    assert s["value"] == pytest.approx(8486.0) and s["navDates"] == ["2026-11-13"]
    assert s["activeSips"] == 2 and s["pausedSips"] == 1
    assert s["commitment"] == {"monthly": 1000.0, "weekly": 500.0}              # weekly is never turned into monthly
    assert sorted(gateway) == [("mf_holdings", "primary"), ("mf_holdings", "second"),
                               ("mf_sips", "primary"), ("mf_sips", "second")]   # each on its own account's key


def test_one_account_by_letter_and_a_logged_out_account_says_so(server):
    http, logged_in, gateway = server
    logged_in.discard("second")
    body = http.get("/zerodha/holdings/mutual-funds?account=b").json()
    assert [x["id"] for x in body["accounts"]] == ["second"]
    assert body["accounts"][0]["ok"] is False and body["accounts"][0]["loggedIn"] is False
    assert "funds" not in body["accounts"][0]                                   # never an empty book
    assert http.get("/zerodha/holdings/mutual-funds?account=nobody!").status_code in (404, 422)
    assert all(acc == "second" for _, acc in gateway)


def test_a_malformed_answer_is_a_failed_read_and_the_good_read_is_kept_for_the_ttl(monkeypatch, server):
    http, _, gateway = server
    first = http.get("/zerodha/holdings/mutual-funds?account=a").json()["accounts"][0]
    http.get("/zerodha/holdings/mutual-funds?account=a")
    assert first["ok"] and len(gateway) == 2                                    # the second ask is served from the cache
    monkeypatch.setattr(mf, "_CACHE", {})
    monkeypatch.setattr(gw, "account", lambda name, client=None, account=None: {"text": "please log in"})
    bad = http.get("/zerodha/holdings/mutual-funds?account=a").json()["accounts"][0]
    assert bad["ok"] is False and bad["detail"]


def test_t4146_a_read_is_kept_for_fifteen_minutes_not_one(monkeypatch, server):
    """Live 17-19 Nov: every probe paid two Kite calls (404 ms median) because the answer was kept only 60 s."""
    from datetime import datetime, timezone
    _, _, gateway = server
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr(mf.time, "time", lambda: clock["now"])
    mf.read_account("primary", datetime(2026, 11, 19, 10, 0, tzinfo=timezone.utc))
    clock["now"] += 600
    mf.read_account("primary", datetime(2026, 11, 19, 10, 10, tzinfo=timezone.utc))
    assert len(gateway) == 2, "old: 600 s later it read Kite again"
    clock["now"] += 400
    mf.read_account("primary", datetime(2026, 11, 19, 10, 17, tzinfo=timezone.utc))
    assert len(gateway) == 4
