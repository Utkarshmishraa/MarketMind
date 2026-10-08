"""T-436 (02 FT-15/FT-49): /portfolio is the Kite holdings snapshot, never news headlines dressed as positions."""
import json

import pytest

from src.services import domain_views, portfolio_service


@pytest.fixture
def snapshot_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_service, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(domain_views, "list_news",
                        lambda **_: pytest.fail("the portfolio view must not read news"), raising=False)
    return tmp_path


def test_holdings_become_positions_without_bias(snapshot_dir):
    (snapshot_dir / "holdings_snapshot.json").write_text(json.dumps({
        "holdings": [{"symbol": "INFY", "quantity": 10, "avgPrice": 1500.0, "ltp": 1520.5, "pnl": 205.0,
                      "dataComplete": True}],
        "syncedAt": "2026-10-09T03:00:00+00:00", "broker": "zerodha"}), encoding="utf-8")
    view = domain_views.get_portfolio_view()
    assert view["status"] == "OK" and view["source"] == "zerodha"
    assert view["positions"] == [{"symbol": "INFY", "quantity": 10, "avgPrice": 1500.0, "ltp": 1520.5,
                                  "pnl": 205.0, "dataComplete": True}]
    assert view["fetchedAt"] == "2026-10-09T03:00:00+00:00"
    assert "bias" not in json.dumps(view) and "signal" not in json.dumps(view)


def test_no_snapshot_is_unavailable_with_reason(snapshot_dir):
    view = domain_views.get_portfolio_view()
    assert view["status"] == "UNAVAILABLE" and view["reason"] and view["positions"] == []


def test_unreadable_snapshot_is_unavailable(snapshot_dir):
    (snapshot_dir / "holdings_snapshot.json").write_text("{not json", encoding="utf-8")
    view = domain_views.get_portfolio_view()
    assert view["status"] == "UNAVAILABLE" and "unreadable" in view["reason"]


def test_route_serves_the_holdings_shape(snapshot_dir):
    from fastapi.testclient import TestClient
    from src.app_factory import create_app

    body = TestClient(create_app()).get("/portfolio").json()
    assert body["status"] == "UNAVAILABLE" and body["positions"] == []


def test_missing_numbers_stay_null_and_incomplete(snapshot_dir):
    (snapshot_dir / "holdings_snapshot.json").write_text(json.dumps({"holdings": [
        {"symbol": "TCS", "quantity": 5, "avgPrice": None, "ltp": None, "pnl": None, "dataComplete": False},
        {"symbol": "OLD"}]}), encoding="utf-8")
    rows = domain_views.get_portfolio_view()["positions"]
    assert rows[0]["avgPrice"] is None and rows[0]["ltp"] is None and rows[0]["pnl"] is None
    assert rows[0]["dataComplete"] is False and rows[1]["dataComplete"] is False and rows[1]["quantity"] is None
