from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class BreadthMetrics:
    timestamp: datetime
    total_constituents: int
    advancers: int
    decliners: int
    unchanged: int
    advance_decline_ratio: float | None
    pct_above_vwap: float | None
    pct_bullish_trend: float | None
    top_contributors: list[dict]
    sector_breadth: dict[str, float]
    breadth_signal: str
    data_coverage: float


def _classify_direction(quote: dict) -> str:
    last_price = quote.get("last_price")
    close = quote.get("close")
    net_change = quote.get("net_change")

    if last_price is not None and close is not None:
        if last_price > close:
            return "ADVANCE"
        if last_price < close:
            return "DECLINE"
        return "UNCHANGED"

    if net_change is not None:
        if net_change > 0:
            return "ADVANCE"
        if net_change < 0:
            return "DECLINE"

    return "UNCHANGED"


def compute_breadth(
    constituent_quotes: list[dict],
    vwap_by_symbol: dict[str, float] | None = None,
    sector_map: dict[str, str] | None = None,
) -> BreadthMetrics:
    timestamp = datetime.now(tz=timezone.utc)
    total = len(constituent_quotes)

    valid_quotes = [q for q in constituent_quotes if q.get("status") == "VALID"]
    valid_count = len(valid_quotes)
    data_coverage = valid_count / total if total > 0 else 0.0

    if data_coverage < 0.5:
        return BreadthMetrics(
            timestamp=timestamp,
            total_constituents=total,
            advancers=0,
            decliners=0,
            unchanged=0,
            advance_decline_ratio=None,
            pct_above_vwap=None,
            pct_bullish_trend=None,
            top_contributors=[],
            sector_breadth={},
            breadth_signal="INSUFFICIENT",
            data_coverage=data_coverage,
        )

    advancers = decliners = unchanged = 0
    above_vwap = valid_vwap_count = 0
    bullish_trend = valid_open_count = 0
    # sector tracking: sector → {adv, dec, total}
    sector_counts: dict[str, dict[str, int]] = {}

    for q in valid_quotes:
        direction = _classify_direction(q)
        if direction == "ADVANCE":
            advancers += 1
        elif direction == "DECLINE":
            decliners += 1
        else:
            unchanged += 1

        last_price = q.get("last_price")
        symbol = q.get("symbol")

        if vwap_by_symbol and symbol and last_price is not None:
            vwap = vwap_by_symbol.get(symbol)
            if vwap is not None and vwap > 0:
                valid_vwap_count += 1
                if last_price > vwap:
                    above_vwap += 1

        open_price = q.get("open")
        if last_price is not None and open_price is not None:
            valid_open_count += 1
            if last_price > open_price:
                bullish_trend += 1

        if sector_map and symbol:
            bare = symbol.removeprefix("NSE:").removeprefix("BSE:")
            sector = sector_map.get(bare)
            if sector:
                sc = sector_counts.setdefault(sector, {"adv": 0, "dec": 0, "total": 0})
                sc["total"] += 1
                if direction == "ADVANCE":
                    sc["adv"] += 1
                elif direction == "DECLINE":
                    sc["dec"] += 1

    adr = advancers / decliners if decliners > 0 else None
    pct_above_vwap = above_vwap / valid_vwap_count * 100.0 if valid_vwap_count > 0 else None
    pct_bullish_trend = bullish_trend / valid_open_count * 100.0 if valid_open_count > 0 else None
    # sector_breadth: sector → pct_advancing (0–100), only sectors with ≥1 quote
    computed_sector_breadth: dict[str, float] = {
        sector: sc["adv"] / sc["total"] * 100.0
        for sector, sc in sector_counts.items()
        if sc["total"] > 0
    }

    sortable = [q for q in valid_quotes if q.get("net_change") is not None]
    sortable.sort(key=lambda q: abs(q["net_change"]), reverse=True)
    top_contributors = [
        {
            "symbol": q.get("symbol"),
            "last_price": q.get("last_price"),
            "net_change": q.get("net_change"),
        }
        for q in sortable[:5]
    ]

    if adr is not None and adr > 1.5 and pct_bullish_trend is not None and pct_bullish_trend > 55:
        signal = "BULLISH"
    elif adr is not None and adr < 0.67 and pct_bullish_trend is not None and pct_bullish_trend < 45:
        signal = "BEARISH"
    else:
        signal = "NEUTRAL"

    return BreadthMetrics(
        timestamp=timestamp,
        total_constituents=total,
        advancers=advancers,
        decliners=decliners,
        unchanged=unchanged,
        advance_decline_ratio=adr,
        pct_above_vwap=pct_above_vwap,
        pct_bullish_trend=pct_bullish_trend,
        top_contributors=top_contributors,
        sector_breadth=computed_sector_breadth,
        breadth_signal=signal,
        data_coverage=data_coverage,
    )
