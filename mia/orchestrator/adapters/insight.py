from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from orchestrator.adapters.base import MarketFieldMap, SourceAdapter, _mapping
from orchestrator.contracts import DataMode, DataStatus, Source


class InsightAdapter(SourceAdapter):
    source = Source.INSIGHT
    fields = MarketFieldMap(
        instrument="symbol",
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
        # Insight's API client unwraps `data` for several endpoints.
        nested = payload.get("data")
        raw = dict(_mapping(nested, "data")) if nested is not None else dict(payload)
        rows = raw.get("indices")
        if isinstance(rows, list):

            def canonical_symbol(value: object) -> str:
                symbol = str(value).upper().split(":")[-1]
                symbol = symbol.replace("-INDEX", "").replace(" ", "")
                return (
                    "NIFTY"
                    if symbol in {"NIFTY", "NIFTY50", "NIFTY50INDEX"}
                    else symbol
                )

            row = next(
                (
                    candidate
                    for candidate in rows
                    if isinstance(candidate, Mapping)
                    and canonical_symbol(
                        candidate.get("symbol", candidate.get("name", ""))
                    )
                    == "NIFTY"
                ),
                None,
            )
            if row is None:
                raise ValueError("Insight indices response has no NIFTY row")
            raw = dict(row)
            raw.setdefault("source", payload.get("source"))

        raw.setdefault("symbol", raw.get("name"))
        raw.setdefault("last_price", raw.get("last", raw.get("ltp", raw.get("price"))))
        raw.setdefault("timestamp", raw.get("updatedAt", raw.get("time")))
        raw.setdefault("previous_close", raw.get("previousClose"))
        # Insight sends an empty timestamp off-market. The receipt time is recorded only so the
        # snapshot can be stored; the quote is marked UNKNOWN/STALE so it can never pass as live.
        if not raw.get("timestamp"):
            raw["timestamp"] = datetime.now(timezone.utc).isoformat()
            raw["mode"] = DataMode.UNKNOWN.value
            raw["status"] = DataStatus.STALE.value
        provider_status = str(raw.get("source", "")).strip().upper()
        if provider_status.endswith("_LIVE"):
            raw.setdefault("mode", DataMode.LIVE.value)
            raw.setdefault("status", DataStatus.VALID.value)
        return raw
