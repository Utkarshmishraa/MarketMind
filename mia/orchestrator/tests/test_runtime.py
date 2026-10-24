from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.config import Settings, load_settings
from orchestrator.contracts import DataStatus, Source
from orchestrator.engine import DecisionEngine
from orchestrator.providers import ProviderManager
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


class ProviderRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_nse_live_source_accepted_by_fetch_insight(self) -> None:
        """Insight API returns NSE_LIVE (not FYERS_LIVE); _fetch_insight must accept it."""
        now = datetime.now(timezone.utc)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path in ("/api/market/indices", "/api/provider/status"):
                return httpx.Response(
                    200,
                    json={
                        "source": "NSE_LIVE",
                        "indices": [
                            {"symbol": "NIFTY", "last": 22421.95, "timestamp": now.isoformat()}
                        ],
                    },
                )
            return httpx.Response(200, json={"provider": "KITE", "quotes": {
                "NSE:NIFTY 50": {"last_price": 22420.0, "exchange_timestamp": now.isoformat(), "ohlc": {}}}})

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "nse.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            providers = ProviderManager(settings, repository, client)
            providers.initialize_health()
            results = await providers.refresh()
            insight = next(item for item in results if item["source"] == "INSIGHT")
            self.assertNotEqual(
                insight["status"], "DISCONNECTED",
                f"NSE_LIVE source was rejected: {insight['error']}",
            )
            self.assertIn("NSE_LIVE", (insight.get("snapshot") and insight["snapshot"].metadata.upstream_source or ""))
            await client.aclose()

    async def test_insight_quote_without_timestamp_is_never_live(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path in ("/api/market/indices", "/api/provider/status"):
                return httpx.Response(200, json={"source": "NSE_LIVE", "indices": [{"symbol": "NIFTY", "last": 22421.95, "timestamp": ""}]})
            return httpx.Response(401, json={})

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "notime.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            providers = ProviderManager(settings, repository, client)
            providers.initialize_health()
            insight = next(item for item in await providers.refresh() if item["source"] == "INSIGHT")
            indices = await providers.fetch_insight_indices()
            await client.aclose()
        self.assertNotEqual(insight["status"], "VALID")
        self.assertIsNone(insight["snapshot"])
        self.assertNotEqual(indices["orchestrator"]["status"], "VALID")

    async def test_stale_insight_quote_is_excluded(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "source": "FYERS_LIVE",
                    "indices": [
                        {
                            "symbol": "NIFTY",
                            "name": "NIFTY 50",
                            "last": 25000,
                            "timestamp": "2020-01-01T00:00:00+00:00",
                        }
                    ],
                },
            )

        with tempfile.TemporaryDirectory() as directory:
            settings = replace(
                make_settings(Path(directory) / "stale.sqlite3"),
                insight_data_url="http://127.0.0.1:8004",
            )
            repository = Repository(settings.database_path)
            repository.initialize()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            providers = ProviderManager(settings, repository, client)
            providers.initialize_health()
            results = await providers.refresh()
            insight = next(item for item in results if item["source"] == "INSIGHT")

            self.assertEqual(insight["status"], "STALE")
            self.assertIsNone(insight["snapshot"])
            await client.aclose()

    async def test_refresh_normalizes_sources_and_preserves_lineage(self) -> None:
        now = datetime.now(timezone.utc)
        iso_time = now.isoformat()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path in ("/api/market/indices", "/api/provider/status"):
                payload = {
                    "source": "FYERS_LIVE",
                    "indices": [
                        {
                            "symbol": "NIFTY 50",
                            "ltp": 25002,
                            "timestamp": iso_time,
                        }
                    ],
                }
            else:
                payload = {
                    "provider": "KITE",
                    "quotes": {
                        "NSE:NIFTY 50": {
                            "last_price": 25001,
                            "exchange_timestamp": iso_time,
                            "volume": 120,
                            "ohlc": {
                                "open": 24950,
                                "high": 25010,
                                "low": 24940,
                                "close": 24980,
                            },
                        }
                    }
                }
            return httpx.Response(200, json=payload)

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "orchestrator.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            providers = ProviderManager(settings, repository, client)
            providers.initialize_health()
            results = await providers.refresh()
            engine = DecisionEngine(settings, repository)
            decision = engine.create_decision(results)

            self.assertEqual(
                len([item for item in results if item["snapshot"]]),
                2,
                [(item["source"], item["status"], item["error"]) for item in results],
            )
            self.assertEqual(decision["decision"], "NO_TRADE")
            self.assertFalse(decision["data_conflict"])
            self.assertEqual(
                decision["independent_live_sources"],
                [Source.INSIGHT.value, Source.ZERODHA.value],
            )
            insight_observation = next(
                item
                for item in decision["observations"]
                if item["source"] == Source.INSIGHT.value
            )
            self.assertEqual(insight_observation["independence_key"], Source.INSIGHT.value)
            self.assertEqual(
                insight_observation["upstream_source"], "INSIGHT / FYERS_LIVE"
            )
            self.assertEqual(
                len(repository.latest_snapshot("NIFTY")["observations"]),
                2,
                [(item["source"], item["status"], item["error"]) for item in results],
            )
            await client.aclose()

    async def test_conflicting_independent_feeds_force_no_trade(self) -> None:
        now = datetime.now(timezone.utc)
        iso_time = now.isoformat()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/market/quotes":
                payload = {
                    "provider": "KITE",
                    "quotes": {
                        "NSE:NIFTY 50": {
                            "last_price": 25000,
                            "exchange_timestamp": iso_time,
                            "ohlc": {},
                        }
                    }
                }
            else:
                payload = {
                    "source": "FYERS_LIVE",
                    "indices": [
                        {
                            "symbol": "NIFTY",
                            "last": 25200,
                            "timestamp": iso_time,
                        }
                    ],
                }
            return httpx.Response(200, json=payload)

        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "conflict.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            providers = ProviderManager(settings, repository, client)
            providers.initialize_health()
            decision = DecisionEngine(settings, repository).create_decision(
                await providers.refresh()
            )

            self.assertTrue(
                decision["data_conflict"],
                (
                    decision["provider_results"],
                    decision["independent_live_sources"],
                    decision["observations"],
                ),
            )
            self.assertEqual(decision["decision"], "NO_TRADE")
            self.assertTrue(decision["conflicts"])
            await client.aclose()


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
            providers = ProviderManager(settings, repository, client)
            app = create_app(settings, repository, providers)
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
                persisted = repository.latest_snapshot("INFY")
            asyncio.run(client.aclose())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["source"], "ZERODHA")
        self.assertEqual(
            [quote["status"] for quote in response.json()["quotes"]],
            ["VALID", "VALID"],
        )
        self.assertEqual(response.json()["quotes"][0]["last_price"], 1500.5)
        self.assertEqual(response.json()["quotes"][1]["bid"], 799.5)
        self.assertEqual(len(persisted["observations"]), 1)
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
            providers = ProviderManager(settings, repository, client)
            app = create_app(settings, repository, providers)
            with TestClient(app) as test_client:
                status = test_client.get(
                    "/api/providers/insight/status",
                )
                indices = test_client.get("/api/providers/insight/market/indices")
            asyncio.run(client.aclose())

        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["provider"], "INSIGHT")
        self.assertTrue(status.json()["configured"])
        self.assertNotIn("must-not-leak", status.text)
        self.assertEqual(indices.status_code, 200)
        self.assertEqual(indices.json()["source"], "FYERS_LIVE")
        self.assertNotIn("market-endpoint-secret", indices.text)
        self.assertEqual(indices.json()["orchestrator"]["provider"], "INSIGHT")

    def test_provider_status_hides_legacy_sources_and_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "health-api.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            repository.initialize_provider_health(
                Source.INSIGHT,
                configured=True,
                status=DataStatus.VALID,
            )
            app = create_app(settings, repository)
            with TestClient(app) as client:
                response = client.get("/api/orchestrator/status")
            sources = {row["source"] for row in response.json()["providers"]}
            self.assertEqual(sources, {"INSIGHT", "ZERODHA"})
            self.assertNotIn("test-token", response.text)

    def test_storage_initialization_migrates_older_observation_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "older.sqlite3"
            with closing(sqlite3.connect(database_path)) as connection:
                connection.execute(
                    """
                    CREATE TABLE observations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        source TEXT NOT NULL,
                        event_key TEXT NOT NULL,
                        instrument TEXT NOT NULL,
                        observed_at TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        status TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        upstream_source TEXT,
                        payload_json TEXT NOT NULL,
                        UNIQUE(source, event_key)
                    )
                    """
                )
                connection.commit()

            repository = Repository(database_path)
            repository.initialize()
            with repository.connect() as connection:
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(observations)")
                }
            self.assertIn("provider_instrument", columns)

    def test_provider_initialization_preserves_saved_health(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "health.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            provider = ProviderManager(settings, repository)
            provider.initialize_health()
            saved_at = datetime.now(timezone.utc)
            repository.set_provider_health(
                Source.INSIGHT,
                configured=True,
                status=DataStatus.VALID,
                attempted_at=saved_at,
                succeeded_at=saved_at,
                latency_ms=12.5,
            )

            provider.initialize_health()
            insight = next(
                row
                for row in repository.provider_health()
                if row["source"] == Source.INSIGHT.value
            )

            self.assertEqual(insight["status"], "VALID")
            self.assertEqual(insight["last_success_at"], saved_at.isoformat())
            self.assertEqual(insight["latency_ms"], 12.5)

    def test_provider_initialization_refreshes_old_configuration_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "health-migration.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            repository.initialize_provider_health(
                Source.INSIGHT,
                configured=False,
                status=DataStatus.UNCONFIGURED,
            )

            provider = ProviderManager(settings, repository)
            provider.initialize_health()
            asyncio.run(provider.close())

            insight = next(
                row
                for row in repository.provider_health()
                if row["source"] == Source.INSIGHT.value
            )
            self.assertEqual(insight["configured"], 1)
            self.assertEqual(insight["status"], DataStatus.MISSING.value)

    def test_stored_fyers_health_row_is_renamed_insight_once(self) -> None:
        # T-1165: MIA's Kite-built Insight data service was stored as 'FYERS' (the retired remote server's name)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rename.sqlite3"
            repository = Repository(path)
            repository.initialize()
            with closing(sqlite3.connect(path)) as conn, conn:
                conn.execute("INSERT INTO provider_health (source, configured, status, error_count, last_success_at)"
                             " VALUES ('FYERS', 1, 'VALID', 3, '2026-10-20T04:00:00+00:00')")
            repository.initialize()
            rows = {row["source"]: row for row in repository.provider_health()}
            self.assertNotIn("FYERS", rows)
            self.assertEqual((rows["INSIGHT"]["status"], rows["INSIGHT"]["error_count"]), ("VALID", 3))
            with closing(sqlite3.connect(path)) as conn, conn:   # both present: the live INSIGHT row wins
                conn.execute("INSERT INTO provider_health (source, configured, status, error_count)"
                             " VALUES ('FYERS', 1, 'STALE', 9)")
            repository.initialize()
            rows = {row["source"]: row for row in repository.provider_health()}
            self.assertEqual(sorted(rows), ["INSIGHT"])
            self.assertEqual(rows["INSIGHT"]["error_count"], 3)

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
            providers = ProviderManager(settings, repository, client)
            app = create_app(settings, repository, providers)
            with TestClient(app) as test_client:
                response = test_client.get("/api/orchestrator/options?symbol=NIFTY")
            asyncio.run(client.aclose())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(requested, [("GET", "127.0.0.1", "/api/market/option-chain/NIFTY")])
        self.assertEqual(response.json()["provider"], "KITE")
        self.assertEqual(response.json()["provider_label"], "KITE via MIA Insight data")
        self.assertEqual(response.json()["source"], "KITE_LIVE")
        self.assertEqual(response.json()["strikes"][0]["strikePrice"], 25000)

    def test_api_starts_with_explicit_no_trade_and_exposes_health(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "api.sqlite3", insight=False)
            app = create_app(settings)
            with TestClient(app) as client:
                health = client.get("/health")
                dashboard = client.get("/")
                dashboard_route = client.get("/dashboard")
                dashboard_css = client.get("/dashboard.css")
                dashboard_js = client.get("/dashboard.js")
                review_js = client.get("/desk-review.js")
                documentation = client.get("/documentation/readme")   # T-1575: no caller; removed with the web rewrite
                status = client.get("/api/orchestrator/status")
                decision = client.get("/api/orchestrator/decision")
                history = client.get("/api/orchestrator/history")
                trades = client.get("/api/orchestrator/paper-trades")

            self.assertEqual(health.status_code, 200)
            self.assertEqual(dashboard.status_code, 200)
            self.assertIn("MARKET INTELI ASSIST", dashboard.text)
            self.assertIn("NIFTY F", dashboard.text)
            # T-1607 (9): the hidden static audit table is retired; the page loads desk-review.js, whose Review >
            # Diagnostics draws the decision audit trail from its own GET /history read (asserted below)
            self.assertIn('<script src="/desk-review.js"></script>', dashboard.text)
            self.assertEqual(review_js.status_code, 200)
            self.assertIn("Decision audit trail", review_js.text)
            self.assertEqual(dashboard_route.status_code, 200)
            self.assertEqual(dashboard_css.status_code, 200)
            self.assertIn("--surface:", dashboard_css.text)   # T-1637: --bg is the token itself (ui-tokens.css)
            self.assertEqual(dashboard_js.status_code, 200)
            # T-1607 (9): the old poll loop (REFRESH_INTERVAL) is retired; dashboard.js keeps the shared desk helpers
            self.assertIn("window.MIA_IST = {", dashboard_js.text)
            self.assertEqual(documentation.status_code, 404)
            self.assertEqual(status.status_code, 200)
            self.assertEqual(decision.json()["decision"], "NO_TRADE")
            self.assertEqual(len(history.json()["items"]), 1)
            self.assertEqual(trades.json()["items"], [])
            self.assertTrue(
                any(
                    # owner 20 Oct: the Insight data service always has an address (INSIGHT_DATA_BASE_URL or :8004), so
                    # its snapshot is configured; with no service answering (insight=False: a dead port) it is never VALID
                    row["source"] == Source.INSIGHT.value
                    and row["status"] != "VALID"
                    for row in status.json()["providers"]
                )
            )

    def test_explanation_returns_not_found_for_unknown_decision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(make_settings(Path(directory) / "api.sqlite3"))
            with TestClient(app) as client:
                response = client.get("/api/orchestrator/explanation/unknown")
            self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
