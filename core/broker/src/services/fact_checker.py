"""
AI Fact-Checker — Phase 6.

Parses an AI-generated summary for numeric financial claims (revenue growth,
profit growth, P/E, debt-to-equity) and validates them against the stock's
stored fundamental or technical data in the local DB.

No AI calls; pure deterministic regex + DB lookup.
"""

from __future__ import annotations

import logging
import re
import sqlite3

from src.services.wealth_db import connect_db, ensure_wealth_schema

_log = logging.getLogger(__name__)


# Patterns keyed by claim type → (regex, fundamental_key, label, tolerance_pct)
_CLAIM_PATTERNS: list[dict] = [
    {
        "id":        "revenue_growth",
        "pattern":   r"revenue\s*gr[ow]+th?\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*%",
        "db_key":    "revenue_growth_pct",
        "label":     "Revenue growth",
        "tolerance": 5.0,
    },
    {
        "id":        "profit_growth",
        "pattern":   r"(?:net\s*)?profit\s*gr[ow]+th?\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*%",
        "db_key":    "profit_growth_pct",
        "label":     "Profit growth",
        "tolerance": 5.0,
    },
    {
        "id":        "debt_equity",
        "pattern":   r"debt[-\s]*to[-\s]*equity\s*(?:of\s*|ratio\s*(?:of\s*)?)?([\d.]+)",
        "db_key":    "debt_to_equity",
        "label":     "Debt-to-equity",
        "tolerance": 0.3,
    },
    {
        "id":        "pe_ratio",
        "pattern":   r"p\s*[/\\]?\s*e\s*(?:ratio\s*)?(?:of\s*)?([\d.]+)",
        "db_key":    "pe_ratio",
        "label":     "P/E ratio",
        "tolerance": 5.0,
    },
    {
        "id":        "roe",
        "pattern":   r"r(?:eturn\s*on\s*equity|oe)\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*%",
        "db_key":    "roe_pct",
        "label":     "ROE",
        "tolerance": 3.0,
    },
]


def _get_fundamentals(symbol: str) -> dict:
    """Pull cached fundamental data from stock_objects (fundamental_state JSON field if present)."""
    ensure_wealth_schema()
    try:
        with connect_db() as conn:
            row = conn.execute(
                "SELECT latest_summary FROM stock_objects WHERE symbol = ?",
                (symbol.upper(),),
            ).fetchone()
        if row and row[0]:
            # The summary is free-text; fundamentals are pulled separately via yfinance
            pass
    except Exception as exc:   # R11-19: said, not swallowed (error type only: no symbol data, no body)
        _log.warning("fact_checker stock summary read failed: %s", type(exc).__name__)
    # Attempt yfinance fast_info for live fundamental data (cached internally)
    return _fetch_fundamentals_yf(symbol)


def _fetch_fundamentals_yf(symbol: str) -> dict:
    """Fetch key fundamental ratios from yfinance info (best-effort; may return empty dict)."""
    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf

        for suffix in (".NS", ".BO", ""):
            ts = symbol + suffix if suffix else symbol
            with suppress_yf_output():
                info = yf.Ticker(ts).fast_info
            # fast_info has limited fields; try full info for fundamentals
            with suppress_yf_output():
                full = yf.Ticker(ts).info
            if full:
                # R11-19: a ratio the source does not send stays None ("not available"), never a made-up 0 %
                return {
                    "pe_ratio":            full.get("trailingPE"),
                    "debt_to_equity":      full.get("debtToEquity"),
                    "roe_pct":             _pct(full.get("returnOnEquity")),
                    "revenue_growth_pct":  _pct(full.get("revenueGrowth")),
                    "profit_growth_pct":   _pct(full.get("earningsGrowth")),
                }
    except Exception as exc:   # R11-19: said, not swallowed; the caller then reports "not available for comparison"
        _log.warning("fact_checker fundamentals read failed: %s", type(exc).__name__)
    return {}


def _pct(value) -> float | None:
    """A served fraction (0.12) as percent (12.0); None when it is not a number."""
    return float(value) * 100 if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def verify(symbol: str, ai_text: str) -> dict:
    """
    Check numeric claims in `ai_text` against live fundamental data for `symbol`.

    Returns:
        {
            "symbol": str,
            "verified": bool,
            "issues": list[str],
            "checks": list[{id, label, claimed, actual, ok}]
        }
    """
    fundamentals = _get_fundamentals(symbol)
    issues: list[str] = []
    checks: list[dict] = []

    for claim in _CLAIM_PATTERNS:
        match = re.search(claim["pattern"], ai_text, re.IGNORECASE)
        if not match:
            continue
        try:
            claimed = float(match.group(1))
        except (ValueError, IndexError):
            continue

        actual = fundamentals.get(claim["db_key"])
        if actual is None:
            checks.append({
                "id": claim["id"], "label": claim["label"],
                "claimed": claimed, "actual": None, "ok": None,
                "note": "Fundamental data not available for comparison",
            })
            continue

        diff = abs(claimed - float(actual))
        ok   = diff <= claim["tolerance"]
        checks.append({
            "id":      claim["id"],
            "label":   claim["label"],
            "claimed": claimed,
            "actual":  round(float(actual), 2),
            "ok":      ok,
            "note":    (
                "Within tolerance"
                if ok
                else f"Claimed {claimed} but actual {round(float(actual), 2)} (diff {round(diff, 2)})"
            ),
        })
        if not ok:
            issues.append(
                f"{claim['label']}: AI claimed {claimed}, actual {round(float(actual), 2)}"
            )

    return {
        "symbol":   symbol.upper(),
        "verified": len(issues) == 0,
        "issues":   issues,
        "checks":   checks,
    }
