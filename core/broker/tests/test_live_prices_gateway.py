from __future__ import annotations

import unittest
from unittest.mock import patch

import httpx
from src.services.live_prices_service import _orchestrator_quote


class OrchestratorQuoteGatewayTests(unittest.TestCase):
    @patch("src.services.live_prices_service._client")
    def test_maps_fresh_normalized_quotes_to_server_shape(
        self, get: unittest.mock.Mock
    ) -> None:
        get = get.return_value.get  # T-2996: the shared client get
        get.return_value = httpx.Response(
            200,
            json={
                "source": "ZERODHA",
                "status": "LIVE",
                "quotes": [
                    {
                        "instrument": "NSE:INFY",
                        "symbol": "INFY",
                        "last_price": 1500.5,
                        "open": 1490,
                        "high": 1510,
                        "low": 1480,
                        "close": 1495,
                        "volume": 1000,
                        "status": "VALID",
                    }
                ],
            },
        )

        quotes, errors = _orchestrator_quote(["NSE:INFY"])

        self.assertEqual(
            quotes["NSE:INFY"],
            {
                "last_price": 1500.5,
                "ohlc": {
                    "open": 1490,
                    "high": 1510,
                    "low": 1480,
                    "close": 1495,
                },
                "volume": 1000,
                "net_change": None,
                "change": None,
                "as_of": None,   # G1: the quote's own exchange time (this fixture sends none)
            },
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            get.call_args.kwargs["params"],
            [("symbols", "NSE:INFY")],
        )

    @patch("src.services.live_prices_service._client")
    def test_excludes_stale_rows(self, get: unittest.mock.Mock) -> None:
        get = get.return_value.get  # T-2996: the shared client get
        get.return_value = httpx.Response(
            200,
            json={
                "quotes": [
                    {
                        "instrument": "NSE:INFY",
                        "symbol": "INFY",
                        "status": "STALE",
                    }
                ]
            },
        )

        quotes, errors = _orchestrator_quote(["NSE:INFY"])

        self.assertEqual(quotes, {})
        self.assertEqual(errors, ["quote_stale_for_INFY"])

    @patch("src.services.live_prices_service._client")
    def test_splits_portfolio_requests_into_gateway_batches(
        self,
        get: unittest.mock.Mock,
    ) -> None:
        get = get.return_value.get  # T-2996: the shared client get
        get.return_value = httpx.Response(200, json={"quotes": []})

        _, errors = _orchestrator_quote([f"NSE:SYMBOL{index}" for index in range(51)])

        self.assertEqual(get.call_count, 2)
        self.assertEqual(len(get.call_args_list[0].kwargs["params"]), 50)
        self.assertEqual(len(get.call_args_list[1].kwargs["params"]), 1)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
