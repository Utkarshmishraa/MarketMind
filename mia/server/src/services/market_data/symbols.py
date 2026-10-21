"""Symbol canonicalization — one identity per instrument across sources.

Single owner of the ticker-normalisation and company-name → ticker resolution
logic that was previously duplicated between ``news_controller`` (``_clean_ticker``,
``_base_yf_symbol``, ``_search_yf_symbol``, ``_has_exact_yf_match``) and
``data_fetcher`` (``_search_yahoo_symbol``) (DEBT-02).

Resolution uses the yfinance Search API and is cached per query so repeat runs
and duplicate holdings skip the network round-trip. Exact-match gating avoids
false positives such as ``HLV`` resolving to ``HLVLTD.NS``.
"""

from __future__ import annotations

import re

# A "clean" ticker looks like RPOWER, TATAPOWER, M&M, BAJAJ-AUTO — no spaces,
# short, alphanumeric plus & and -.
_TICKER_RE = re.compile(r"^[A-Z0-9&.\-]{1,20}$")

# query (clean) -> resolved bare ticker ("" means confirmed-unresolvable).
_NAME_CACHE: dict[str, str] = {}


def clean_ticker(raw: str) -> str:
    """Normalise a raw holding label to an upper-case, dot-trimmed token."""
    return raw.strip().rstrip(".").strip().upper()


def base_symbol(symbol: str) -> str:
    """Return the exchange-less base ticker, e.g. ``TATAPOWER.NS`` -> ``TATAPOWER``."""
    return symbol.split(".")[0].upper()


def is_ticker_shaped(text: str) -> bool:
    """True if *text* looks like a ticker (short, no spaces) rather than a company name."""
    return bool(_TICKER_RE.match(text)) and " " not in text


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


def _search_quotes(query: str, yf) -> list[dict]:
    try:
        return yf.Search(query, max_results=10, news_count=0).quotes
    except Exception:
        return []


def has_exact_match(query: str, yf) -> bool:
    """True if Search returns a symbol whose base equals *query* exactly.

    Used to gate ticker-shaped probes so ``HLV`` does not resolve to ``HLVLTD.NS``.
    """
    want = clean_ticker(query)
    for q in _search_quotes(query, yf):
        if base_symbol(q.get("symbol", "")) == want:
            return True
    return False


def resolve_symbol(query: str, yf, *, exact: bool = False) -> str:
    """Resolve *query* to a full Yahoo symbol (e.g. ``TATAPOWER.NS``). ``""`` if none.

    Prefers NSE (``.NS``) then BSE (``.BO``). When ``exact=True`` only returns a
    symbol whose base ticker matches *query* exactly.
    """
    want = clean_ticker(query)
    for pref in (".NS", ".BO"):
        for q in _search_quotes(query, yf):
            qs = q.get("symbol", "")
            if not qs.endswith(pref):
                continue
            if exact and base_symbol(qs) != want:
                continue
            return qs
    return ""


def resolve_name_to_bare(query: str, yf) -> str | None:
    """Resolve a company name to a bare NSE/BSE ticker (e.g. ``ETERNAL``), cached.

    Returns ``None`` if unresolvable (also cached so we do not re-hit Search).
    """
    key = clean_ticker(query)
    if key in _NAME_CACHE:
        return _NAME_CACHE[key] or None
    sym = resolve_symbol(query, yf)
    bare = base_symbol(sym) if sym else ""
    _NAME_CACHE[key] = bare
    return bare or None
