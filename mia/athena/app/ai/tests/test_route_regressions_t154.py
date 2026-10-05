"""T-154: routes that returned HTTP 500 on the live machine (4 Oct), SIMULATED data only."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.core.numbers import finite_or  # noqa: E402

STORY = {"id": "sim-1", "title": "SIMULATED story", "signal": "BUY", "confidence": None, "rankScore": None}


def test_finite_or_accepts_only_finite_numbers():
    assert [finite_or(v, 0.5) for v in (None, "NaN", "inf", float("nan"), "x", True, "0.7", 3)] == [0.5] * 6 + [0.7, 3.0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    from src.services import domain_views, wealth_db
    monkeypatch.setattr(wealth_db, "_migrated", False)
    state = {"items": [STORY], "fetched_at": None}
    monkeypatch.setattr(domain_views, "refresh_cache", lambda *_a, **_k: state)
    monkeypatch.setattr(domain_views, "list_news", lambda **_k: {"items": [STORY], "total": 1})
    from src.app_factory import create_app
    return TestClient(create_app())


@pytest.mark.parametrize("path", ["/portfolio", "/ledger-maintenance", "/wealth/macro/latest",
                                  "/wealth/sentiment/latest", "/wealth/portfolio/optimise/latest"])
def test_routes_survive_null_numbers_and_empty_wealth_tables(client, path):
    response = client.get(path)
    assert response.status_code != 500, response.text[:300]


def test_market_state_route_resolves(client, monkeypatch):
    from src.services import market_state_service
    monkeypatch.setattr(market_state_service, "resolve_data_mode", lambda: {"mode": "SIMULATED"})
    assert client.get("/zerodha/market-state").json() == {"mode": "SIMULATED"}


def test_ft34_news_and_quotes_reject_bad_parameters(client):
    """FT-34: negative paging and an invalid quote selection are 422, not 200 / 503."""
    assert client.get("/news?limit=-1").status_code == 422
    assert client.get("/news?offset=-1").status_code == 422
    assert client.get("/broker/kite/dashboard/quotes?symbols=NOSUCH").status_code == 422
