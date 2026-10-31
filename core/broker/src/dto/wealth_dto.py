"""
DTOs for wealth-enhancement endpoints (Phases 1–7).
"""

from __future__ import annotations

from typing import Any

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
    strategyStats: dict | None = None
    basis:         str = "NO_DATA"
    sizingBasis:   str = ""   # T-1177: names the Desk (Orchestrator) as the sizing source; no size here
    atrUsed:       float
    generatedAt:   str


# ─── Phase 3 – Portfolio Optimisation ────────────────────────────────────────

class OptimiseRequest(BaseModel):
    holdings:     dict[str, float]   # {symbol: current_weight_or_value}
    account_value: float = 100_000.0
    period:       str = "60d"
    max_weight:   float = 0.25


class OptimiseSuggestionDTO(BaseModel):
    symbol:        str
    action:        str
    currentWeight: float
    optimalWeight: float
    weightChange:  float
    tradeValue:    float


class OptimiseResponse(BaseModel):
    runId:          int | None = None
    symbols:        list[str]
    currentWeights: dict[str, float]
    optimalWeights: dict[str, float]
    sharpeBefore:   float
    sharpeAfter:    float
    suggestions:    list[OptimiseSuggestionDTO]
    generatedAt:    str


# ─── Phase 4 – Macro & Sentiment ─────────────────────────────────────────────

class MacroEventDTO(BaseModel):
    subtype:    str
    value:      float | None = None
    label:      str
    changePct:  float | None = None
    note:       str
    capturedAt: str


class SentimentSummaryDTO(BaseModel):
    count:         int
    positiveCount: int
    negativeCount: int
    neutralCount:  int
    avgCompound:   float
    overallLabel:  str
    analysedAt:    str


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

class FactCheckRequest(BaseModel):
    symbol:  str
    ai_text: str


class FactCheckDTO(BaseModel):
    symbol:   str
    verified: bool
    issues:   list[str]
    checks:   list[dict[str, Any]]


# ─── Phase 7 – Feedback ──────────────────────────────────────────────────────

class FeedbackRequest(BaseModel):
    signal_id:    int
    action_taken: str          # ACTED | IGNORED | SIMULATED
    outcome_pct:  float | None = None
    notes:        str = ""


class FeedbackResponse(BaseModel):
    signalId:   int
    symbol:     str
    signalType: str
    action:     str
    outcomePct: float | None = None
    recordedAt: str


class StrategyPerfDTO(BaseModel):
    strategy:      str
    totalTrades:   int
    winningTrades: int
    winRate:       float
    avgWinPct:     float
    avgLossPct:    float
    avgWinLoss:    float
    sharpe:        float
    updatedAt:     str
