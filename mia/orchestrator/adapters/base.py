from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from math import isfinite
from typing import TypeVar

from orchestrator.contracts import (
    CanonicalMarketSnapshot,
    DataMode,
    DataStatus,
    ObservationMetadata,
    Source,
)


@dataclass(frozen=True)
class MarketFieldMap:
    instrument: str
    observed_at: str
    price: str
    bid: str | None = None
    ask: str | None = None
    open: str | None = None
    high: str | None = None
    low: str | None = None
    previous_close: str | None = None
    volume: str | None = None
    mode: str | None = None
    status: str | None = None
    event_id: str | None = None
    upstream_source: str | None = None


def _mapping(value: object, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field} must be an object")
    return value


def _value(payload: Mapping[str, object], key: str, field: str) -> object:
    value = payload.get(key)
    if value is None:
        raise ValueError(f"{field} is missing")
    return value


def _number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field} must be a number")
    number = float(value)
    if not isfinite(number):
        raise ValueError(f"{field} must be finite")
    return number


def _optional_number(value: object, field: str) -> float | None:
    return None if value is None else _number(value, field)


def _timestamp(value: object, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            parsed = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError(
                f"{field} is outside the supported timestamp range"
            ) from exc
    elif isinstance(value, str):
        try:
            if value.strip().isdigit():
                parsed = datetime.fromtimestamp(int(value.strip()), tz=timezone.utc)
            else:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError(f"{field} must be an ISO-8601 or Unix timestamp") from exc
    else:
        raise TypeError(f"{field} must be an ISO-8601 or Unix timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


EnumType = TypeVar("EnumType", bound=Enum)


def _enum_value(enum_type: type[EnumType], value: object, field: str) -> EnumType:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    try:
        return enum_type(value.strip().upper())
    except ValueError as exc:
        raise ValueError(f"{field} has an unsupported value: {value}") from exc


class SourceAdapter:
    source: Source
    fields: MarketFieldMap

    def _market_payload(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        return payload

    def normalize_market(
        self,
        payload: Mapping[str, object],
        *,
        received_at: datetime | None = None,
    ) -> CanonicalMarketSnapshot:
        raw = self._market_payload(_mapping(payload, "payload"))
        fields = self.fields
        instrument = str(_value(raw, fields.instrument, "instrument")).strip()
        if not instrument:
            raise ValueError("instrument must not be empty")
        provider_instrument = instrument
        canonical_instrument = (
            instrument.split(":")[-1]
            .strip()
            .upper()
            .replace("-INDEX", "")
            .replace(" ", "")
        )
        if canonical_instrument in {"NIFTY50", "NIFTY50INDEX"}:
            canonical_instrument = "NIFTY"
        elif canonical_instrument in {"BANKNIFTY", "NIFTYBANK"}:
            canonical_instrument = "BANKNIFTY"

        mode_value = raw.get(fields.mode) if fields.mode else None
        status_value = raw.get(fields.status) if fields.status else None
        mode = (
            _enum_value(DataMode, mode_value, "mode")
            if mode_value is not None
            else DataMode.UNKNOWN
        )
        status = (
            _enum_value(DataStatus, status_value, "status")
            if status_value is not None
            else DataStatus.VALID
        )
        upstream_value = (
            raw.get(fields.upstream_source) if fields.upstream_source else None
        )
        event_id_value = raw.get(fields.event_id) if fields.event_id else None

        metadata = ObservationMetadata(
            source=self.source,
            instrument=canonical_instrument,
            observed_at=_timestamp(
                _value(raw, fields.observed_at, "observed_at"),
                "observed_at",
            ),
            received_at=received_at or datetime.now(timezone.utc),
            status=status,
            mode=mode,
            upstream_source=(
                str(upstream_value).strip() if upstream_value is not None else None
            ),
            provider_instrument=provider_instrument,
            event_id=str(event_id_value) if event_id_value is not None else None,
        )

        def optional_number(key: str | None, name: str) -> float | None:
            return _optional_number(raw.get(key), name) if key else None

        volume_value = raw.get(fields.volume) if fields.volume else None
        volume = (
            int(_number(volume_value, "volume")) if volume_value is not None else None
        )
        if volume is not None and volume_value != volume:
            raise ValueError("volume must be a whole number")

        return CanonicalMarketSnapshot(
            metadata=metadata,
            price=_number(_value(raw, fields.price, "price"), "price"),
            bid=optional_number(fields.bid, "bid"),
            ask=optional_number(fields.ask, "ask"),
            open=optional_number(fields.open, "open"),
            high=optional_number(fields.high, "high"),
            low=optional_number(fields.low, "low"),
            previous_close=optional_number(fields.previous_close, "previous_close"),
            volume=volume,
        )
