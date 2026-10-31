"""Unified market-data layer.

Single owner of external market-data access and instrument identity for the
The server backend. Consolidates logic that was previously duplicated across
``data_fetcher``, ``holding_analysis_service`` and ``news_controller``:

* ``yf_client`` — all yfinance access (quiet stdout/stderr wrappers + the
  "possibly delisted"/404 logger suppression) lives here (retires DEBT-01).
* ``symbols`` — one canonical identity per instrument: ticker cleaning, base
  symbol extraction, ticker-shape detection, and company-name → ticker
  resolution via the yfinance Search API, cached (retires DEBT-02).

Deterministic code owns every number; this layer only fetches and canonicalizes.
"""

from __future__ import annotations

from src.services.market_data import corporate_actions, symbols, yf_client
from src.services.market_data.corporate_actions import CorporateAction, extract_corporate_actions
from src.services.market_data.symbols import (
    base_symbol,
    clean_ticker,
    has_exact_match,
    is_ticker_shaped,
    resolve_name_to_bare,
    resolve_symbol,
    yahoo_symbol_candidates,
)
from src.services.market_data.yf_client import (
    quiet_history,
    quiet_info,
    suppress_yf_output,
)

__all__ = [
    "symbols",
    "yf_client",
    "corporate_actions",
    "CorporateAction",
    "extract_corporate_actions",
    "base_symbol",
    "clean_ticker",
    "has_exact_match",
    "is_ticker_shaped",
    "resolve_name_to_bare",
    "resolve_symbol",
    "yahoo_symbol_candidates",
    "quiet_history",
    "quiet_info",
    "suppress_yf_output",
]
