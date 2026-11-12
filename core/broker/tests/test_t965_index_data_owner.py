"""T-965 (T-912 #12): index data has one source, Insight (market_data/api.py GET /api/market/indices), and one proxy,
the Orchestrator's /api/market/indices (which adds its verdict and age). The server's /kite/dashboard/indices is
NOT a second copy of the index levels: it is the index catalogue (instrument list + verified member lists) the
dashboard's index picker reads. This contract keeps it that way."""
import re
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
MIA_ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = AI_APP_ROOT.parent / "web"
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

INDEX_LEVELS = re.compile(r"/api/market/indices\b")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def test_server_serves_and_reads_no_index_levels():
    """No server Python module proxies or reads Insight's index levels: one proxy (the Orchestrator) only."""
    offenders = [str(p.relative_to(AI_APP_ROOT)) for p in (AI_APP_ROOT / "src").rglob("*.py") if INDEX_LEVELS.search(_text(p))]
    assert offenders == [], offenders


def test_insight_is_the_source_and_the_orchestrator_the_one_proxy():
    assert '@app.get("/api/market/indices")' in _text(MIA_ROOT / "market_data" / "api.py")
    orchestrator = _text(MIA_ROOT / "ideas" / "api.py")
    assert '@app.get("/api/ideas/market/indices")' in orchestrator and "market.served_kite_indices()" in orchestrator   # T-2144: the one market client (T-3262: its kept read)
    # the browser reads the index levels from the Orchestrator relay, never through the server
    # T-1266: one shared reader (hooks/useMarketIndices.ts, one React Query key); the shell and the Dashboard use it
    reader = _text(WEB_ROOT / "hooks" / "useMarketIndices.ts")
    assert re.search(r"(orchestratorBaseUrl\(\)|ORCHESTRATOR_URL)\}?/api/ideas/market/indices", reader)
    for user in ("lib/use-shell-status.js", "components/dashboard/useDashboardData.js"):
        assert "useMarketIndices" in _text(WEB_ROOT / user), user


def test_server_catalogue_route_passes_the_catalogue_through_unchanged(monkeypatch):
    """The route adds nothing and drops nothing; the envelope is the one useIndexCatalogue reads (data.indices rows
    with symbol + has_members)."""
    from src.controllers import broker_controller
    from src.services.market_data import dashboard_market

    body = {"indices": [{"instrument_token": 256265, "provider_symbol": "NSE:NIFTY 50", "symbol": "NIFTY 50",
                         "display_name": "NIFTY 50", "has_members": True}],
            "as_of": "2026-10-17T10:00:00+00:00", "source": "KITE_INSTRUMENTS", "mode": "MONITOR_ONLY"}
    monkeypatch.setattr(dashboard_market, "catalogue", lambda: body)
    app = FastAPI()
    app.include_router(broker_controller.router)
    client = TestClient(app)
    assert client.get("/kite/dashboard/indices").json() == body

    def down():
        raise ValueError("Market data service returned an invalid NSE instrument catalogue")
    monkeypatch.setattr(dashboard_market, "catalogue", down)
    assert client.get("/kite/dashboard/indices").status_code == 503

    hook = _text(WEB_ROOT / "components" / "dashboard" / "useDashboardData.js")   # useIndexCatalogue
    assert "getDashboardMarket('indices')" in hook and "data?.indices" in hook
    view = _text(WEB_ROOT / "components" / "dashboard" / "Dashboard.jsx")
    assert "useIndexCatalogue" in view and "has_members" in view and "r.symbol" in view
