from __future__ import annotations

from collections.abc import Mapping

from orchestrator.adapters.base import MarketFieldMap, SourceAdapter
from orchestrator.contracts import DataMode, Source


class AthenaAdapter(SourceAdapter):
    source = Source.ATHENA
    fields = MarketFieldMap(
        instrument="symbol",
        observed_at="timestamp",
        price="spot",
        mode="mode",
        event_id="event_id",
        upstream_source="source",
    )

    def _market_payload(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        provider = str(payload.get("provider", "")).strip().lower()
        source = str(payload.get("source", "")).strip().lower()
        if provider == "mock-provider" or source == "fno-demo-provider":
            demo_payload = dict(payload)
            demo_payload["mode"] = DataMode.SIMULATED.value
            return demo_payload
        return payload
