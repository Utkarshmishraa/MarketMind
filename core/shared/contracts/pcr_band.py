"""The ONE PCR band of MarketMind (T-898 audit M4; T-906 SSOT-05; T-3004 moved it here from market_data.signals).

Market Insight's votes (market_data.signals) and the Desk's market context (ideas.market_context) label a put-call ratio
with the same inclusive band, read from config/insight_signals.yaml votes (pcr_bullish_above / pcr_bearish_below; env
INSIGHT_SIGNALS_CONFIG overrides the file), falling back to ``PCR_BAND``. It lives in shared so the ideas service reads
it without importing the market-data package in-process (audit F15, 6 Nov 2026). No primary source publishes PCR
cut-offs (NSE / Zerodha Varsity give the ratio, not levels), so the band is UNCALIBRATED; the browser copy is
web lib/labels.js PCR_BAND and market_data/tests/test_t898_insight_truth.py pins the copies together. Pure: no I/O but
the one config read.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

CONFIG_PATH = Path(os.getenv("INSIGHT_SIGNALS_CONFIG")
                   or Path(__file__).resolve().parents[2] / "config" / "insight_signals.yaml")
PCR_BAND = {"bullish_above": 1.2, "bearish_below": 0.8, "calibrated": False}


def vote_band(x, up, down):
    """+1 at or above ``up``, -1 at or below ``down``, 0 between, None without a value (inclusive both ends)."""
    if x is None:
        return None
    return 1 if x >= up else -1 if x <= down else 0


def cut_offs(path: Path | None = None) -> tuple[float, float]:
    """(bullish_above, bearish_below) from the Insight config votes; a missing file or key falls back to PCR_BAND."""
    try:
        loaded = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        loaded = {}
    votes = loaded.get("votes") if isinstance(loaded, dict) else None
    votes = votes if isinstance(votes, dict) else {}
    return (votes.get("pcr_bullish_above", PCR_BAND["bullish_above"]),
            votes.get("pcr_bearish_below", PCR_BAND["bearish_below"]))
