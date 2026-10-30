from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.config import Settings, load_settings
from orchestrator.market_client import MarketClient
from orchestrator.storage import Repository


def make_settings(database_path: Path, *, insight: bool = True) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8001,
        database_path=database_path,
        request_timeout_seconds=1,
        freshness_seconds=60,
        max_price_disagreement_pct=0.1,
        insight_data_url="http://127.0.0.1:8004" if insight else "http://127.0.0.1:9",
        insight_market_path="/api/market/indices",
        server_kite_env_file=database_path.parent / ".env.local",
        zerodha_api_base_url="http://zerodha.test",
        zerodha_api_key="test-key",
        zerodha_access_token="test-token",
        zerodha_instrument="NSE:NIFTY 50",
    )


class ApiTests(unittest.TestCase):
    def test_settings_reuse_kite_credentials_from_server_env(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env.local"
            env_file.write_text(
                "ZERODHA_API_KEY='saved-key'\nZERODHA_ACCESS_TOKEN=\"saved-token\"\n",
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"SERVER_KITE_ENV_FILE": str(env_file)},
                clear=True,
            ):
                settings = load_settings()
            self.assertEqual(settings.zerodha_api_key, "saved-key")
            self.assertEqual(settings.zerodha_access_token, "saved-token")

    def test_quote_gateway_returns_normalized_fresh_quotes_and_limits_batch(
        self,
    ) -> None:
        observed_at = datetime.now(timezone.utc).isoformat()

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(
                request.url.params.get_list("symbols"),
                ["NSE:INFY", "NSE:SBIN"],
            )
            return httpx.Response(
                200,
                json={
                    "provider": "KITE",
                    "quotes": {
                        "NSE:INFY": {
                            "last_price": 1500.5,
                            "exchange_timestamp": observed_at,
                            "ohlc": {
                                "open": 1490,
                                "high": 1510,
                                "low": 1480,
                                "close": 1495,
                            },
                            "volume": 1000,
                        },
                        "NSE:SBIN": {
                            "last_price": 800,
                            "exchange_timestamp": observed_at,
                            "ohlc": {
                                "open": 790,
                                "high": 810,
                                "low": 780,
                                "close": 795,
                            },
                            "depth": {
                                "buy": [{"price": 799.5}],
                                "sell": [{"price": 800.5}],
                            },
                        },
                    }
                },
            )

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "quotes.sqlite3")
            repository = Repository(settings.database_path)
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            market = MarketClient(settings, client)
            app = create_app(settings, repository, market=market)
            with TestClient(app) as test_client:
                response = test_client.get(
                    "/api/market/quotes",
                    params=[("symbols", "NSE:INFY"), ("symbols", "NSE:SBIN")],
                )
                invalid_symbol = test_client.get(
                    "/api/market/quotes",
                    params={"symbols": "NSE:INFY,https://example.com"},
                )
                oversized_batch = test_client.get(
                    "/api/market/quotes",
                    params=[("symbols", "NSE:INFY")] * 51,
                )
            asyncio.run(client.aclose())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "ZERODHA")
        self.assertEqual(
            [quote["status"] for quote in response.json()["quotes"]],
            ["VALID", "VALID"],
        )
        self.assertEqual(response.json()["quotes"][0]["last_price"], 1500.5)
        self.assertEqual(response.json()["quotes"][1]["bid"], 799.5)
        self.assertEqual(invalid_symbol.status_code, 422)
        self.assertEqual(oversized_batch.status_code, 422)

    def test_insight_proxy_sanitizes_status_and_preserves_live_payload(
        self,
    ) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/provider/status":
                return httpx.Response(
                    200,
                    json={
                        "is_configured": True,
                        "has_token": True,
                        "token_valid": True,
                        "access_token": "must-not-leak",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "source": "FYERS_LIVE",
                    "access_token": "market-endpoint-secret",
                    "indices": [
                        {
                            "symbol": "NIFTY",
                            "last": 25000,
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                    ],
                },
            )

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "insight-proxy.sqlite3")
            repository = Repository(settings.database_path)
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            market = MarketClient(settings, client)
            app = create_app(settings, repository, market=market)
            with TestClient(app) as test_client:
                status = test_client.get(
                    "/api/providers/insight/status",
                )
            asyncio.run(client.aclose())

        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["provider"], "INSIGHT")
        self.assertTrue(status.json()["configured"])
        self.assertNotIn("must-not-leak", status.text)

    def test_no_origin_is_granted_cross_origin_reads(self) -> None:
        # T-1599: browsers reach decisions only through the web app (same origin), so no CORS grant exists for anyone
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(make_settings(Path(directory) / "cors.sqlite3", insight=False))
            with TestClient(app) as client:
                for origin in ("http://localhost:3000", "http://127.0.0.1:3000", "http://evil.test"):
                    preflight = client.options(
                        "/api/orchestrator/batch/daily",
                        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
                    )
                    self.assertNotIn("access-control-allow-origin", preflight.headers, origin)

    def test_orchestrator_options_reads_kite_chain_from_insight_data(self) -> None:
        requested = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.startswith("/api/market/option-chain/"):
                requested.append((request.method, request.url.host, request.url.path))
            return httpx.Response(200, json={
                "symbol": "NIFTY",
                "provider": "KITE",
                "source": "KITE_LIVE",
                "timestamp": "2026-10-10T10:00:00+05:30",
                "expiry": "2026-10-15",
                "strikes": [{"strikePrice": 25000, "expiryDate": "2026-10-15",
                             "CE": {"lastPrice": 100}, "PE": {"lastPrice": 90}}],
            })

        with tempfile.TemporaryDirectory() as directory:
            settings = replace(make_settings(Path(directory) / "options.sqlite3"),
                               insight_data_url="http://127.0.0.1:8004")
            repository = Repository(settings.database_path)
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            market = MarketClient(settings, client)
            app = create_app(settings, repository, market=market)
            with TestClient(app) as test_client:
                response = test_client.get("/api/orchestrator/options?symbol=NIFTY")
            asyncio.run(client.aclose())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(requested, [("GET", "127.0.0.1", "/api/market/option-chain/NIFTY")])
        self.assertEqual(response.json()["provider"], "KITE")
        self.assertEqual(response.json()["provider_label"], "KITE via MIA Insight data")
        self.assertEqual(response.json()["source"], "KITE_LIVE")
        self.assertEqual(response.json()["strikes"][0]["strikePrice"], 25000)

    def test_api_starts_and_exposes_health(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "api.sqlite3", insight=False)
            app = create_app(settings)
            with TestClient(app) as client:
                health = client.get("/health")
                dashboard = client.get("/", follow_redirects=False)
                dashboard_route = client.get("/dashboard", follow_redirects=False)
                review_js = client.get("/desk-review.js")
                documentation = client.get("/documentation/readme")   # T-1575: no caller; removed with the web rewrite
                status = client.get("/api/orchestrator/status")
                decision = client.get("/api/orchestrator/decision")   # T-2144: retired with the NIFTY engine
                history = client.get("/api/orchestrator/history")
                trades = client.get("/api/orchestrator/paper-trades")

            self.assertEqual(health.status_code, 200)
            # T-1645: the old Desk page and its files are deleted; this service's page sends every visit to the web Desk
            self.assertEqual(dashboard.status_code, 302)
            self.assertTrue(dashboard.headers["location"].endswith("/orchestrator"))
            self.assertEqual(dashboard_route.status_code, 302)
            self.assertEqual(review_js.status_code, 404)
            self.assertEqual(documentation.status_code, 404)
            self.assertEqual(status.status_code, 200)
            self.assertEqual(decision.status_code, 404)
            self.assertEqual(history.json()["items"], [])   # the archive of recorded decisions: nothing recorded
            self.assertEqual(trades.json()["items"], [])
            self.assertNotIn("providers", status.json())
            self.assertIn("nifty_context", status.json())   # T-2144: the NIFTY context's refresh state
            self.assertIn("risk_today", status.json())


if __name__ == "__main__":
    unittest.main()
