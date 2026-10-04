import unittest
from datetime import datetime, timezone

from orchestrator.adapters import (
    AthenaAdapter,
    FyersAdapter,
    InsightAdapter,
    ZerodhaAdapter,
)
from orchestrator.contracts import DataMode, DataStatus, Source

RECEIVED_AT = datetime(2026, 10, 1, 9, 16, tzinfo=timezone.utc)
OBSERVED_AT = "2026-10-01T09:15:00+05:30"


class AdapterContractTests(unittest.TestCase):
    def test_all_adapters_produce_canonical_market_snapshots(self) -> None:
        cases = (
            (
                AthenaAdapter(),
                {
                    "symbol": "NIFTY",
                    "timestamp": OBSERVED_AT,
                    "spot": 25000.0,
                    "source": "fno-demo-provider",
                    "provider": "mock-provider",
                },
                Source.ATHENA,
                DataMode.SIMULATED,
                "fno-demo-provider",
            ),
            (
                InsightAdapter(),
                {
                    "data": {
                        "symbol": "NIFTY",
                        "timestamp": OBSERVED_AT,
                        "last": 25001.0,
                        "source": "FYERS_LIVE",
                        "status": "VALID",
                    }
                },
                Source.INSIGHT,
                DataMode.LIVE,
                "FYERS_LIVE",
            ),
            (
                ZerodhaAdapter(),
                {
                    "tradingsymbol": "NIFTY 50",
                    "timestamp": OBSERVED_AT,
                    "last_price": 25002.0,
                    "ohlc": {
                        "open": 24990.0,
                        "high": 25010.0,
                        "low": 24980.0,
                        "previous_close": 24975.0,
                    },
                    "volume": 100,
                    "mode": "SIMULATED",
                },
                Source.ZERODHA,
                DataMode.SIMULATED,
                None,
            ),
            (
                FyersAdapter(),
                {
                    "s": "ok",
                    "mode": "SIMULATED",
                    "d": [
                        {
                            "n": "NSE:NIFTY50-INDEX",
                            "v": {
                                "tt": OBSERVED_AT,
                                "lp": 25003.0,
                                "open_price": 24990.0,
                                "high_price": 25010.0,
                                "low_price": 24980.0,
                                "prev_close_price": 24975.0,
                                "volume": 100,
                            },
                        }
                    ],
                },
                Source.FYERS,
                DataMode.SIMULATED,
                None,
            ),
        )

        for adapter, payload, source, mode, upstream in cases:
            with self.subTest(source=source):
                snapshot = adapter.normalize_market(payload, received_at=RECEIVED_AT)
                self.assertEqual(snapshot.metadata.source, source)
                self.assertEqual(snapshot.metadata.mode, mode)
                self.assertEqual(snapshot.metadata.status, DataStatus.VALID)
                self.assertEqual(snapshot.metadata.received_at, RECEIVED_AT)
                self.assertEqual(snapshot.metadata.upstream_source, upstream)
                self.assertGreater(snapshot.price, 0)

    def test_insight_upstream_lineage_is_preserved_without_live_confirmation(
        self,
    ) -> None:
        snapshot = InsightAdapter().normalize_market(
            {
                "symbol": "NIFTY",
                "timestamp": OBSERVED_AT,
                "last_price": 25000.0,
                "source": "FYERS",
            },
            received_at=RECEIVED_AT,
        )

        self.assertEqual(snapshot.metadata.source, Source.INSIGHT)
        self.assertEqual(snapshot.metadata.upstream_source, "FYERS")
        self.assertEqual(snapshot.metadata.mode, DataMode.UNKNOWN)

    def test_insight_market_indices_response_shape(self) -> None:
        snapshot = InsightAdapter().normalize_market(
            {
                "source": "FYERS_LIVE",
                "indices": [
                    {
                        "symbol": "NIFTY",
                        "name": "NIFTY 50",
                        "last": 22421.95,
                        "change": -198.5,
                        "percent_change": -0.88,
                        "open": 22543.7,
                        "high": 22610.6,
                        "low": 22217.3,
                        "previous_close": 22620.45,
                        "timestamp": "1790812800",
                    }
                ],
            },
            received_at=RECEIVED_AT,
        )

        self.assertEqual(snapshot.metadata.instrument, "NIFTY")
        self.assertEqual(snapshot.price, 22421.95)
        self.assertEqual(snapshot.metadata.upstream_source, "FYERS_LIVE")
        self.assertEqual(snapshot.metadata.mode, DataMode.LIVE)

    def test_fyers_non_ok_response_is_not_normalized(self) -> None:
        with self.assertRaisesRegex(ValueError, "status is not ok"):
            FyersAdapter().normalize_market(
                {"s": "error", "d": []},
                received_at=RECEIVED_AT,
            )

    def test_fyers_unix_timestamp_is_normalized_to_utc(self) -> None:
        epoch = int(datetime.fromisoformat(OBSERVED_AT).timestamp())
        snapshot = FyersAdapter().normalize_market(
            {
                "s": "ok",
                "mode": "SIMULATED",
                "d": [
                    {"n": "NSE:NIFTY50-INDEX", "v": {"tt": str(epoch), "lp": 25000.0}}
                ],
            },
            received_at=RECEIVED_AT,
        )

        self.assertEqual(snapshot.metadata.observed_at.timestamp(), epoch)
        self.assertEqual(snapshot.metadata.observed_at.utcoffset().total_seconds(), 0)

    def test_naive_timestamp_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "include a timezone"):
            InsightAdapter().normalize_market(
                {
                    "symbol": "NIFTY",
                    "timestamp": "2026-10-01T09:15:00",
                    "last_price": 25000.0,
                },
                received_at=RECEIVED_AT,
            )


if __name__ == "__main__":
    unittest.main()
