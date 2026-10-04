"""T-166 manual trade journal: evidence-only records of the user's own trades."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from trade_tracker.api import create_app
from trade_tracker.manual_trades import IST, ManualExitIn, ManualTradeIn, ManualTradeStore
from trade_tracker.storage import TradeRepository

DAY = "2026-10-01"  # a past session, so the "not in the future" check passes


def _client(tmp_path):
    # No `with`: the lifespan workers poll other services; the routes need none of them.
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return TestClient(create_app(repo))


def _entry(**over):
    body = {"session": DAY, "contract": "NIFTY 25000 CE", "lots": 1, "lot_size": 75,
            "entry_at": f"{DAY}T10:05:00+05:30", "entry_price": 120.5, "reason": "ORB break above VWAP"}
    body.update(over)
    return body


def test_create_list_and_exit_with_rupee_pnl(tmp_path):
    client = _client(tmp_path)
    created = client.post("/api/tracker/manual-trades", json=_entry())
    assert created.status_code == 201, created.text
    trade = created.json()["trade"]
    assert trade["source"] == "MANUAL" and trade["evidence_only"] is True
    assert trade["status"] == "OPEN" and trade["pnl_rupees"] is None

    patched = client.patch(f"/api/tracker/manual-trades/{trade['id']}",
                           json={"exit_at": f"{DAY}T10:40:00+05:30", "exit_price": 131.0})
    assert patched.status_code == 200, patched.text
    closed = patched.json()["trade"]
    assert closed["status"] == "CLOSED"
    assert closed["pnl_points"] == 10.5
    assert closed["pnl_rupees"] == 787.5  # 10.5 x 1 lot x 75

    listed = client.get("/api/tracker/manual-trades", params={"session": DAY}).json()
    assert listed["source"] == "MANUAL" and [i["id"] for i in listed["items"]] == [trade["id"]]
    assert listed["summary"]["gross_pnl_rupees"] == 787.5 and listed["summary"]["open"] == 0
    assert client.get("/api/tracker/manual-trades", params={"session": "2026-10-02"}).json()["items"] == []


def test_exit_correction_keeps_the_earlier_values(tmp_path):
    client = _client(tmp_path)
    trade = client.post("/api/tracker/manual-trades", json=_entry(
        exit_at=f"{DAY}T11:00:00+05:30", exit_price=100.0)).json()["trade"]
    assert trade["pnl_rupees"] == -1537.5
    fixed = client.patch(f"/api/tracker/manual-trades/{trade['id']}",
                         json={"exit_at": f"{DAY}T11:00:00+05:30", "exit_price": 110.0}).json()["trade"]
    assert fixed["exit_price"] == 110.0
    assert fixed["revisions"][0]["exit_price"] == 100.0


@pytest.mark.parametrize("over, fragment", [
    ({"entry_price": 0}, "greater than 0"),
    ({"lots": 0}, "greater than or equal to 1"),
    ({"lot_size": None}, "lot_size"),
    ({"side": "SELL"}, "BUY"),
    ({"entry_at": f"{DAY}T09:00:00+05:30"}, "market hours"),
    ({"entry_at": f"{DAY}T15:45:00+05:30"}, "market hours"),
    ({"entry_at": "2026-10-02T10:00:00+05:30"}, "session date"),
    ({"entry_at": f"{DAY}T10:00:00"}, "timezone"),
    ({"exit_at": f"{DAY}T10:00:00+05:30", "exit_price": 130}, "after entry"),
    ({"exit_at": f"{DAY}T11:00:00+05:30"}, "go together"),
    ({"reason": ""}, "reason"),
])
def test_validation(tmp_path, over, fragment):
    response = _client(tmp_path).post("/api/tracker/manual-trades", json=_entry(**over))
    assert response.status_code == 422
    assert fragment in response.text


def test_patch_validation_and_unknown_id(tmp_path):
    client = _client(tmp_path)
    trade = client.post("/api/tracker/manual-trades", json=_entry()).json()["trade"]
    early = client.patch(f"/api/tracker/manual-trades/{trade['id']}",
                         json={"exit_at": f"{DAY}T10:00:00+05:30", "exit_price": 130})
    assert early.status_code == 422 and "after entry" in early.text
    late = client.patch(f"/api/tracker/manual-trades/{trade['id']}",
                        json={"exit_at": f"{DAY}T16:00:00+05:30", "exit_price": 130})
    assert late.status_code == 422 and "market hours" in late.text
    missing = client.patch("/api/tracker/manual-trades/nope", json={"exit_at": f"{DAY}T11:00:00+05:30", "exit_price": 1})
    assert missing.status_code == 404


def test_future_times_are_refused(tmp_path):
    store = ManualTradeStore(TradeRepository(tmp_path / "t.sqlite3"))
    now = datetime(2026, 10, 5, 10, 0, tzinfo=IST)
    body = ManualTradeIn(contract="X", lots=1, lot_size=1, entry_at=now + timedelta(minutes=30),
                         entry_price=1, reason="r")
    with pytest.raises(ValueError, match="future"):
        store.create(body, now=now)
    ok = store.create(body.model_copy(update={"entry_at": now - timedelta(minutes=1)}), now=now)
    assert ok["session"] == "2026-10-05"
    with pytest.raises(ValueError, match="future"):
        store.add_exit(ok["id"], ManualExitIn(exit_at=now + timedelta(minutes=30), exit_price=2), now=now)


def test_cross_site_writes_are_refused_and_app_origin_allowed(tmp_path):
    client = _client(tmp_path)
    foreign = client.post("/api/tracker/manual-trades", json=_entry(), headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    assert client.post("/api/tracker/manual-trades", json=_entry(),
                       headers={"Origin": "http://localhost:3000"}).status_code == 201
    preflight = client.options("/api/tracker/manual-trades", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "content-type,x-request-id"})
    assert preflight.status_code == 200


def test_manual_trades_stay_out_of_paper_trades_and_risk_day(tmp_path):
    client = _client(tmp_path)
    client.post("/api/tracker/manual-trades", json=_entry(exit_at=f"{DAY}T11:00:00+05:30", exit_price=100.0))
    assert client.get("/api/tracker/trades", params={"date": DAY}).json()["items"] == []
    risk = client.get("/api/tracker/risk-day", params={"date": DAY}).json()
    assert risk["trades_taken"] == 0 and risk["daily_loss_rupees"] == 0  # the user's trades never drive MIA's risk
