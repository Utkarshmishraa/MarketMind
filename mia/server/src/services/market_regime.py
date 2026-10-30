"""
Market regime, read from its one owner: the Orchestrator (T-957, T-912 #4).

The server used to classify a Nifty "volatility regime" itself from yfinance ^NSEI daily ATR% (HIGH at >= 2%), while the
Orchestrator classifies the live regime from Kite NIFTY 5m evidence (orchestrator/ideas/regime.py, ATR% buckets 0.3 / 0.8 /
1.5), recorded as regime snapshots by orchestrator/nifty_context_source.py. The two disagreed (ATR 1.2% was LOW here and HIGH there) and the server brought in a second, non-Kite NIFTY source.
The server no longer computes a regime: it reads the Orchestrator's current verdict over HTTP from
``GET {ORCHESTRATOR_API_BASE_URL}/api/orchestrator/market/regime`` and passes it on with its ``as_of`` and source.
When the Orchestrator is down or has no snapshot yet, the answer is ``UNAVAILABLE`` with a reason, never a guess.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import httpx

REGIME_PATH = "/api/orchestrator/market/regime"
SOURCE = "ORCHESTRATOR"
SOURCE_DETAIL = "Orchestrator live regime (Kite NIFTY 5m, snapshots from orchestrator/nifty_context_source.py)"
UNAVAILABLE = "UNAVAILABLE"
# Kept for the RegimeDTO response shape only; nothing varies by regime (D-005).
DEFAULT_DECAY_RATE = 0.01
_TIMEOUT_SECONDS = 4.0


def _base_url() -> str:
    return (os.getenv("ORCHESTRATOR_API_BASE_URL") or "http://127.0.0.1:8001").strip().rstrip("/")


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "regime": UNAVAILABLE, "status": UNAVAILABLE, "reason": reason,
        "volatilityCategory": None, "confidence": None, "asOf": None, "capturedAt": None,
        "source": SOURCE, "sourceDetail": SOURCE_DETAIL,
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        "adx": None, "atrPct": None, "niftyClose": None, "decayRate": DEFAULT_DECAY_RATE,
    }


def get_current_regime() -> dict[str, Any]:
    """The Orchestrator's current NIFTY regime, dated, or UNAVAILABLE with a reason. Read-only; never computed here."""
    url = _base_url() + REGIME_PATH
    try:
        response = httpx.get(url, timeout=_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        return _unavailable(f"Orchestrator not reachable ({type(exc).__name__})")
    if response.status_code != 200:
        return _unavailable(f"Orchestrator answered HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError:
        return _unavailable("Orchestrator answer was not JSON")
    if not isinstance(body, dict):
        return _unavailable("Orchestrator answer had an unexpected shape")
    label = body.get("regime")
    if not label:
        return _unavailable(str(body.get("reason") or "Orchestrator has no regime snapshot yet"))
    as_of = body.get("as_of")
    return {
        "regime": str(label),
        # LIVE | CLOSED | STALE | UNAVAILABLE from the Orchestrator's market_status.data_status
        "status": str(body.get("status") or UNAVAILABLE),
        "reason": body.get("status_reason"),
        "volatilityCategory": body.get("volatility_category"),
        "confidence": body.get("confidence"),
        "asOf": as_of,
        "capturedAt": as_of,
        "source": SOURCE, "sourceDetail": SOURCE_DETAIL,
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        # Legacy fields: The server no longer computes ATR% / close / ADX, so they are None (never fabricated).
        "adx": None, "atrPct": None, "niftyClose": None, "decayRate": DEFAULT_DECAY_RATE,
    }
