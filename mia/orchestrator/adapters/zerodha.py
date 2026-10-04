from __future__ import annotations

from collections.abc import Mapping

from orchestrator.adapters.base import MarketFieldMap, SourceAdapter, _mapping
from orchestrator.contracts import Source


class ZerodhaAdapter(SourceAdapter):
    source = Source.ZERODHA
    fields = MarketFieldMap(
        instrument="tradingsymbol",
        observed_at="timestamp",
        price="last_price",
        bid="bid",
        ask="ask",
        open="open",
        high="high",
        low="low",
        previous_close="previous_close",
        volume="volume",
        mode="mode",
        status="status",
        event_id="event_id",
        upstream_source="source",
    )

    def _market_payload(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        flattened = dict(payload)
        ohlc = payload.get("ohlc")
        if ohlc is not None:
            flattened.update(_mapping(ohlc, "ohlc"))
        return flattened
