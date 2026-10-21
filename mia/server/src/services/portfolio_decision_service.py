from __future__ import annotations

import logging

from src.services.holding_analysis_service import get_holding_analysis


logger = logging.getLogger(__name__)

_URGENT_ACTIONS = {"EXIT", "ROTATE", "BOOK_PARTIAL", "TRIM"}


def _number(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _position_context(holding: dict, portfolio_value: float) -> dict:
    quantity = _number(holding.get("quantity", holding.get("qty")))
    invested = _number(holding.get("invested"))
    average_price = _number(holding.get("avgPrice", holding.get("avgCost")))
    if not average_price and quantity:
        average_price = invested / quantity

    current_value = _number(holding.get("curVal"))
    ltp = _number(holding.get("ltp"))
    if not ltp and quantity:
        ltp = current_value / quantity
    if not current_value:
        current_value = quantity * ltp

    return {
        "quantity": quantity,
        "avgPrice": average_price,
        "ltp": ltp,
        "_portfolioWeightPct": round(current_value / portfolio_value * 100, 2) if portfolio_value else None,
    }


def _compact_decision(symbol: str, analysis: dict) -> dict:
    decision = analysis.get("positionIntelligence") or {}
    if not decision:
        return {
            "symbol": symbol,
            "status": "unavailable",
            "reason": analysis.get("error") or "Position intelligence was unavailable.",
        }
    return {
        "symbol": symbol,
        "status": "available",
        "recommendation": decision.get("recommendation"),
        "recommendationLabel": decision.get("recommendationLabel"),
        "recommendationColor": decision.get("recommendationColor"),
        "suggestedAction": decision.get("suggestedAction"),
        "confidence": decision.get("confidence"),
        "confidenceScope": decision.get("confidenceScope"),
        "reasons": decision.get("reasons") or [],
        "position": decision.get("position"),
        "healthScores": decision.get("healthScores") or {},
        "evidenceCoverage": decision.get("evidenceCoverage") or [],
        "evidenceContexts": decision.get("evidenceContexts") or {},
        "investmentReadiness": decision.get("investmentReadiness") or {},
        "addMoreZone": decision.get("addMoreZone"),
        "actionLevel": decision.get("actionLevel"),
        "exitLevel": decision.get("exitLevel"),
        "targets": decision.get("targets") or [],
        "averaging": decision.get("averaging"),
        "partialExit": decision.get("partialExit"),
        "generatedAt": decision.get("generatedAt"),
    }


def build_portfolio_holding_decisions(holdings: list[dict]) -> dict:
    portfolio_value = sum(
        _number(holding.get("curVal"))
        or _number(holding.get("quantity", holding.get("qty"))) * _number(holding.get("ltp"))
        for holding in holdings
    )
    decisions: list[dict] = []

    for holding in holdings:
        symbol = str(holding.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        position = _position_context(holding, portfolio_value)
        try:
            analysis = get_holding_analysis(
                symbol,
                exchange_hint=str(holding.get("exchange") or ""),
                instrument_token=holding.get("instrumentToken") or holding.get("instrument_token"),
                display_name=str(holding.get("name") or ""),
                position_override=position,
            )
            decisions.append(_compact_decision(symbol, analysis))
        except Exception as exc:
            logger.warning("Portfolio decision unavailable for %s: %s", symbol, exc)
            decisions.append({
                "symbol": symbol,
                "status": "unavailable",
                "reason": "Current decision analysis failed; retry after market data is available.",
            })

    available = [item for item in decisions if item.get("status") == "available"]
    urgent = [item for item in available if item.get("recommendation") in _URGENT_ACTIONS]
    readiness = [
        _number(item.get("investmentReadiness", {}).get("value"))
        for item in available
        if item.get("investmentReadiness", {}).get("value") is not None
    ]
    health = [
        _number(item.get("healthScores", {}).get("overall"))
        for item in available
        if item.get("healthScores", {}).get("overall") is not None
    ]

    return {
        "holdingDecisions": decisions,
        "decisionSummary": {
            "analyzed": len(available),
            "unavailable": len(decisions) - len(available),
            "urgentReview": len(urgent),
            "averageReadiness": round(sum(readiness) / len(readiness)) if readiness else 0,
            "averageHealth": round(sum(health) / len(health), 1) if health else None,
            "scope": "available_evidence_only",
            "isRecommendationConfidence": False,
        },
    }
