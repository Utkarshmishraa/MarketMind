"""T-1555: with MIA_KITE_GATEWAY_READS on, the fill capture (profile, trades, orders) and the margins read go through
the market-data gateway instead of calling Kite from the Server; a session the gateway says expired reads as rejected.
Off (the default) they read as before. SIMULATED answers only; nothing is ordered."""
from __future__ import annotations

import httpx
import pytest

from market_contracts import gateway_reads
from src.services import insight_data_client as gw
from src.services import margins_service
from src.services import trade_journal as journal


def _no_kite(_request):
    raise AssertionError("the Server called Kite directly")


@pytest.fixture
def switched_on(monkeypatch, tmp_path):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(journal.kite_auth_service, "_read_env", lambda key: "SIMULATED")
    monkeypatch.setattr(journal.kite_auth_service, "current_fingerprint", lambda: "sim-" + tmp_path.name)
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(_no_kite)))
    journal._snapshots.clear()
    journal._order_books.clear()


def test_fills_are_captured_through_the_gateway(monkeypatch, switched_on):
    now = journal.datetime.now(journal.ZoneInfo("Asia/Kolkata")).isoformat()
    raw = {"trade_id": "t1", "order_id": "O1", "quantity": 1, "average_price": 100, "transaction_type": "BUY",
           "tradingsymbol": "SIMNIFTYCE", "exchange": "NFO", "product": "MIS", "fill_timestamp": now}
    answers = {"profile": {"user_id": "SIM01"}, "trades": [raw],
               "orders": [{"order_id": "O1", "placed_by": "SIM01", "variety": "regular", "status": "COMPLETE"}]}
    asked = []
    monkeypatch.setattr(gw, "account", lambda name: asked.append(name) or answers[name])
    out = journal.capture()
    assert out["status"] != "UNAVAILABLE" and len(out["items"]) == 1
    assert out["items"][0]["order_source"] == journal.ORDER_YOUR
    assert asked == ["profile", "trades", "orders"]


def test_an_expired_session_at_the_gateway_is_remembered_as_rejected(monkeypatch, switched_on):
    def expired(name):
        raise gw.GatewayReadError("SIMULATED expired", "TOKEN_EXPIRED")
    monkeypatch.setattr(gw, "account", expired)
    out = journal.capture()
    assert out["status"] == "UNAVAILABLE" and out["error_class"] == "HTTPStatusError"
    again = journal.capture()                       # G1: a rejected read is not repeated at once
    assert again["status"] == "UNAVAILABLE" and again["retry_in_seconds"] is None


def test_margins_come_from_the_gateway_and_keep_their_error_codes(monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    from src.services import broker_positions as bp
    monkeypatch.setattr(bp, "_headers", lambda: (_ for _ in ()).throw(AssertionError("direct Kite read")))
    body = {"net": 1000.0, "available": {"opening_balance": 300000.0, "live_balance": 285000.0, "collateral": 0.0}}
    monkeypatch.setattr(gw, "account", lambda name: body if name == "margins" else None)
    out = margins_service._read(None)
    assert out["opening_balance"] == 300000.0 and out["live_balance"] == 285000.0 and out["source"] == margins_service.SOURCE

    def expired(name):
        raise gw.GatewayReadError("SIMULATED expired", "TOKEN_EXPIRED")
    monkeypatch.setattr(gw, "account", expired)
    with pytest.raises(margins_service.MarginsError) as error:
        margins_service._read(None)
    assert error.value.code == margins_service.SESSION_INVALID


def test_switched_off_margins_still_read_kite_directly(monkeypatch):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    monkeypatch.setattr(gw, "account", lambda name: (_ for _ in ()).throw(AssertionError("gateway read")))
    from src.services import broker_positions as bp
    monkeypatch.setattr(bp, "_headers", lambda: {"Authorization": "token SIM:SIM"})
    monkeypatch.setattr(bp, "_get_json", lambda client, path, headers: {"available": {"opening_balance": 1.0}})
    assert margins_service._read(None)["opening_balance"] == 1.0
