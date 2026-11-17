"""Symbol canonicalization for the one remaining Yahoo read (company fundamentals).

Ticker cleaning and the exchange-safe Yahoo symbol candidates of
``holding_analysis_service._load_fundamentals``. Company-name -> ticker resolution is Kite's own instrument list
(``offline_data_store.resolve_symbol_by_name``); the yfinance Search lookup was retired with the Yahoo candles
(T-3745).
"""

from __future__ import annotations


def clean_ticker(raw: str) -> str:
    """Normalise a raw holding label to an upper-case, dot-trimmed token."""
    return raw.strip().rstrip(".").strip().upper()


def base_symbol(symbol: str) -> str:
    """Return the exchange-less base ticker, e.g. ``TATAPOWER.NS`` -> ``TATAPOWER``."""
    return symbol.split(".")[0].upper()


def yahoo_symbol_candidates(symbol: str, exchange_hint: str = "") -> list[str]:
    """Return exchange-safe Yahoo symbols in lookup order."""
    clean = clean_ticker(symbol)
    if clean.endswith((".NS", ".BO")):
        return [clean]

    bare = base_symbol(clean)
    exchange = clean_ticker(exchange_hint) if exchange_hint else ""
    if bare.isdigit() or exchange == "BSE":
        return [f"{bare}.BO"]
    if exchange == "NSE":
        return [f"{bare}.NS"]
    return [f"{bare}.NS", f"{bare}.BO", bare]
