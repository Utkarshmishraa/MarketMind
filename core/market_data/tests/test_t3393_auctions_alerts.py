"""T-3393: the broker reads GET /portfolio/holdings/auctions and GET /alerts (+ /alerts/{uuid}/history) on market-data.

Old code: /api/account/auctions and /api/account/alerts answered 404 (not in gateway_reads.ACCOUNT_PATHS) and there was
no alert-history read. Now each is one Kite GET through market-data's queue; an alert id that is not a Kite UUID is
refused before Kite. Read only: no Kite alert is created, changed or deleted. SIMULATED Kite only."""
from __future__ import annotations

from market_data.tests.test_t1554_account_reads import app_with  # noqa: F401  (the shared SIMULATED-Kite fixture)

AUCTIONS = [{"tradingsymbol": "SIMSTOCK", "auction_number": "21", "quantity": 5}]
ALERTS = [{"uuid": "550e8400-e29b-41d4-a716-446655440000", "name": "SIM NIFTY above", "status": "enabled"}]
UUID = ALERTS[0]["uuid"]


def test_auctions_and_alerts_are_kite_reads(app_with):  # noqa: F811
    http, kite, _ = app_with({"/portfolio/holdings/auctions": (200, {"status": "success", "data": AUCTIONS}),
                              "/alerts": (200, {"status": "success", "data": ALERTS})})
    auctions = http.get("/api/account/auctions")
    assert auctions.status_code == 200 and auctions.json()["data"] == AUCTIONS      # old code: 404
    alerts = http.get("/api/account/alerts")
    assert alerts.status_code == 200 and alerts.json()["data"] == ALERTS
    assert kite.paths == ["/portfolio/holdings/auctions", "/alerts"]


def test_alert_history_is_one_read_and_a_bad_id_never_reaches_kite(app_with):  # noqa: F811
    history = [{"uuid": UUID, "condition": {}, "meta": [{"last_price": 24100.0}]}]
    http, kite, _ = app_with({f"/alerts/{UUID}/history": (200, {"status": "success", "data": history})})
    body = http.get(f"/api/account/alerts/{UUID}/history").json()
    assert body["read"] == "alert_history" and body["data"] == history                # old code: 404
    assert http.get("/api/account/alerts/..%2Forders/history").status_code in (404, 422)
    assert http.get("/api/account/alerts/not-a-uuid/history").status_code == 422
    assert kite.paths == [f"/alerts/{UUID}/history"]
