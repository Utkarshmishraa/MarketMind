from __future__ import annotations

from collections.abc import Mapping

from orchestrator.adapters.base import MarketFieldMap, SourceAdapter, _mapping
from orchestrator.contracts import Source


class FyersAdapter(SourceAdapter):
    source = Source.FYERS
    fields = MarketFieldMap(
        instrument="symbol",
        observed_at="timestamp",
        price="lp",
        bid="bid",
        ask="ask",
        open="open_price",
        high="high_price",
        low="low_price",
        previous_close="prev_close_price",
        volume="volume",
        mode="mode",
        status="status",
        event_id="event_id",
    )

    def _market_payload(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        if payload.get("s") != "ok":
            raise ValueError("FYERS response status is not ok")
        data = payload.get("d")
        if not isinstance(data, list) or len(data) != 1:
            raise ValueError("FYERS quote response must contain exactly one item")
        item = _mapping(data[0], "FYERS quote")
        values = _mapping(item.get("v"), "FYERS quote values")
        flattened = dict(values)
        flattened["symbol"] = item.get("n")
        flattened["timestamp"] = values.get("tt")
        if payload.get("mode") is not None:
            flattened["mode"] = payload["mode"]
        if payload.get("status") is not None:
            flattened["status"] = payload["status"]
        return flattened
