"""Unified market-data layer.

Single owner of external market-data access and instrument identity for the
The server backend:

* ``yf_client`` — the quiet wrapper around the one remaining yfinance read, the
  company fundamentals of the holding analysis (``holding_analysis_service._load_fundamentals``),
  which Kite does not serve. Candles and prices come only from Kite (T-3745).
* ``symbols`` — ticker cleaning and the Yahoo symbol candidates of that fundamentals read.

Deterministic code owns every number; this layer only fetches and canonicalizes.
"""

from __future__ import annotations

from src.services.market_data import symbols, yf_client
from src.services.market_data.symbols import (
    base_symbol,
    clean_ticker,
    yahoo_symbol_candidates,
)
from src.services.market_data.yf_client import (
    quiet_info,
    suppress_yf_output,
)

__all__ = [
    "symbols",
    "yf_client",
    "base_symbol",
    "clean_ticker",
    "yahoo_symbol_candidates",
    "quiet_info",
    "suppress_yf_output",
]
