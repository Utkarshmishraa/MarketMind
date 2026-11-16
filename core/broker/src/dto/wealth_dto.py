"""
DTOs for wealth-enhancement endpoints (Phases 1–7).
"""

from __future__ import annotations

from pydantic import BaseModel


# ─── Phase 2 – Recommendations ───────────────────────────────────────────────

class RecommendationRequest(BaseModel):
    symbol:       str
    signal:       str
    confidence:   float = 0.6


class RecommendationDTO(BaseModel):
    symbol:        str
    signal:        str
    direction:     str
    alertScore:    float | None = None
    alertScoreStatus: str = "UNCALIBRATED_NOT_A_PROBABILITY"
    entryPrice:    float
    stopLoss:      float
    takeProfit:    float
    riskReward:    float
    sizingBasis:   str = ""   # T-1177: names the Desk (Orchestrator) as the sizing source; no size here
    atrUsed:       float
    generatedAt:   str


# ─── Phase 3 – Portfolio Optimisation ────────────────────────────────────────

# ─── Phase 4 – Macro & Sentiment ─────────────────────────────────────────────

# ─── Phase 5 – Market Regime ─────────────────────────────────────────────────

class RegimeDTO(BaseModel):
    """T-957: the Orchestrator's regime verdict as the server relays it (the server computes none)."""
    regime:             str                 # Orchestrator MarketRegime label, or UNAVAILABLE
    status:             str = "UNAVAILABLE"  # LIVE | CLOSED | STALE | UNAVAILABLE
    reason:             str | None = None
    volatilityCategory: str | None = None
    confidence:         str | None = None
    asOf:               str | None = None
    capturedAt:         str | None = None
    source:             str = "ORCHESTRATOR"
    sourceDetail:       str | None = None
    fetchedAt:          str | None = None
    adx:                float | None = None
    atrPct:             float | None = None
    niftyClose:         float | None = None
    decayRate:          float = 0.01


# ─── Phase 6 – Fact-Check ────────────────────────────────────────────────────
