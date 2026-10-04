from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class NamedLevel:
    name: str            # PDH | PDL | PDC | DAY_OPEN | VWAP | ORH | ORL | SWING_HIGH | SWING_LOW
    price: float
    description: str
    source: str          # CALCULATED | MARKET_DATA | PROVIDER
    as_of: datetime


class LevelTracker:
    """Maintains named intraday levels. Updated at session open and on each candle."""

    def __init__(self) -> None:
        self._levels: dict[str, NamedLevel] = {}

    def set(self, name: str, price: float, description: str = "", source: str = "CALCULATED") -> None:
        self._levels[name] = NamedLevel(
            name=name,
            price=price,
            description=description or name,
            source=source,
            as_of=datetime.now(timezone.utc),
        )

    def get(self, name: str) -> float | None:
        level = self._levels.get(name)
        return level.price if level is not None else None

    def all_levels(self) -> list[NamedLevel]:
        return sorted(self._levels.values(), key=lambda lv: lv.price, reverse=True)

    def nearest_resistance(self, price: float) -> float | None:
        """Lowest named level above current price."""
        candidates = [lv.price for lv in self._levels.values() if lv.price > price]
        return min(candidates) if candidates else None

    def nearest_support(self, price: float) -> float | None:
        """Highest named level below current price."""
        candidates = [lv.price for lv in self._levels.values() if lv.price < price]
        return max(candidates) if candidates else None

    def update_from_snapshot(
        self,
        *,
        previous_close: float | None,
        previous_high: float | None,
        previous_low: float | None,
        day_open: float | None,
        opening_range_high: float | None,
        opening_range_low: float | None,
        vwap: float | None,
    ) -> None:
        """Bulk-update all named levels from a market snapshot."""
        if previous_close is not None:
            self.set("PDC", previous_close, "Previous Day Close")
        if previous_high is not None:
            self.set("PDH", previous_high, "Previous Day High")
        if previous_low is not None:
            self.set("PDL", previous_low, "Previous Day Low")
        if day_open is not None:
            self.set("DAY_OPEN", day_open, "Day Open")
        if opening_range_high is not None:
            self.set("ORH", opening_range_high, "Opening Range High (09:15–09:29)")
        if opening_range_low is not None:
            self.set("ORL", opening_range_low, "Opening Range Low (09:15–09:29)")
        if vwap is not None:
            self.set("VWAP", vwap, "Session VWAP", source="CALCULATED")

    def compute_opening_range(
        self,
        session_open_candles: list,  # list[Candle] from session 09:15–09:29
    ) -> tuple[float | None, float | None]:
        """Compute opening range high/low from the first 15m of candles."""
        if not session_open_candles:
            return None, None
        orh = max(c.high for c in session_open_candles)
        orl = min(c.low for c in session_open_candles)
        self.set("ORH", orh, "Opening Range High")
        self.set("ORL", orl, "Opening Range Low")
        return orh, orl

    def to_dict(self) -> dict[str, float | None]:
        return {name: lv.price for name, lv in self._levels.items()}
