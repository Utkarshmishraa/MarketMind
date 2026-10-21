"""T-279 (FT-46): one dated regime vocabulary.

Inventory of the three sources that disagreed:
  1. Orchestrator live regime (orchestrator/regime.py, ``MarketRegime``): TRENDING_BULLISH, TRENDING_BEARISH,
     RANGE_BOUND, BREAKOUT*, BREAKDOWN*, HIGH/LOW_VOLATILITY, UNCERTAIN, EVENT_RISK - intraday 5m evidence.
  2. The server ``/wealth/regime/current`` (TRENDING_LOW ...): a separate server label set, not interpretable here.
  3. Backtest gate (orchestrator/ideas/backtest_gate.py, replay_lab/selection/regime.py): ``market_trend`` in
     TREND_UP | TREND_DOWN | RANGE | UNAVAILABLE as of the previous daily close, and ``config/strategies.yaml``
     eligible_regimes keyed ``<trend>|<vol>``.
The CANONICAL vocabulary is (3): it is the one the gate decides with. This module only RENAMES (maps) labels for
display and idea evidence, always with the source and its date; it never feeds the gate, so no decision changes.
A label with no clean equivalent maps to ``UNMAPPED`` (kept verbatim in ``native``), never guessed.
"""
from __future__ import annotations

from typing import Any

CANONICAL_TRENDS = ("TREND_UP", "TREND_DOWN", "RANGE", "UNAVAILABLE")
UNMAPPED = "UNMAPPED"

_ORCHESTRATOR_LIVE = {"TRENDING_BULLISH": "TREND_UP", "TRENDING_BEARISH": "TREND_DOWN", "RANGE_BOUND": "RANGE"}


def to_canonical(label: str | None, source: str = "ORCHESTRATOR_LIVE", as_of: str | None = None) -> dict[str, Any]:
    """Map ``label`` from ``source`` (ORCHESTRATOR_LIVE | BACKTEST_GATE | other) into the gate vocabulary."""
    text = str(label) if label else None
    if source == "BACKTEST_GATE":
        trend = text.split("|", 1)[0] if text else None
        mapped = trend if trend in CANONICAL_TRENDS else UNMAPPED
    elif source == "ORCHESTRATOR_LIVE":
        mapped = _ORCHESTRATOR_LIVE.get(text or "", UNMAPPED)
    else:
        mapped = UNMAPPED
    if not text:
        mapped = "UNAVAILABLE"
    return {"canonical": mapped, "native": text, "source": source, "as_of": as_of, "vocabulary": "BACKTEST_GATE"}


def evidence_regime(snapshot: dict | None, captured_at: str | None) -> dict[str, Any] | None:
    """Idea-evidence regime block: the live snapshot expressed in the canonical vocabulary, dated by its capture
    time, with the native label kept. None when there is no snapshot (never fabricated)."""
    if not snapshot:
        return None
    return {**to_canonical(snapshot.get("regime"), "ORCHESTRATOR_LIVE", captured_at),
            "confidence": snapshot.get("confidence"), "basis": "intraday 5m (live regime snapshot)"}
