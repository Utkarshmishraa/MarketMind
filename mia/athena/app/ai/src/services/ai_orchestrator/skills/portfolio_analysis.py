from __future__ import annotations

from datetime import datetime, timezone

from src.dto.zerodha_dto import PortfolioAnalysisDTO
from src.services import ollama_client


def _holding_evidence(insight: dict) -> list[str]:
    technical = insight.get("technical", {}) or {}
    fundamental = insight.get("fundamental", {}) or {}
    evidence: list[str] = []
    trend = str(technical.get("trend") or "").strip()
    if trend:
        evidence.append(f"Trend: {trend}")
    trend_score = technical.get("trendScore")
    if trend_score is not None:
        evidence.append(f"Trend score: {round(float(trend_score) * 100)}%")
    drawdown = technical.get("drawdownFromHighPct")
    if drawdown is not None:
        evidence.append(f"Drawdown from high: {float(drawdown):.1f}%")
    pnl_pct = fundamental.get("pnlPct")
    if pnl_pct is not None:
        evidence.append(f"P&L vs cost: {float(pnl_pct):+.2f}%")
    weight = fundamental.get("portfolioWeightPct")
    if weight is not None:
        evidence.append(f"Portfolio weight: {float(weight):.2f}%")
    for flag in (fundamental.get("riskFlags") or [])[:3]:
        evidence.append(f"Risk flag: {flag}")
    return evidence


def _portfolio_summary_evidence(holding_insights: list[dict], concentration_risk: str) -> list[str]:
    bullish = 0
    bearish = 0
    confidence_values: list[float] = []
    for insight in holding_insights:
        trend = str((insight.get("technical") or {}).get("trend") or "").upper()
        if trend in {"BULLISH", "UP"}:
            bullish += 1
        elif trend in {"BEARISH", "DOWN"}:
            bearish += 1
        try:
            confidence_values.append(float(insight.get("confidence") or 0.0))
        except (TypeError, ValueError):
            pass
    avg_conf = (sum(confidence_values) / len(confidence_values)) if confidence_values else 0.0
    return [
        f"{len(holding_insights)} holdings analyzed",
        f"{bullish} bullish / {bearish} bearish",
        f"Average confidence: {avg_conf:.0%}",
        f"Concentration risk: {concentration_risk or 'unknown'}",
    ]


def run(payload: dict) -> dict:
    analysis = PortfolioAnalysisDTO(**payload)
    result = analysis.model_dump()
    holding_insights = result.get("holdingInsights", []) or []

    for insight in holding_insights:
        if not insight.get("evidence"):
            insight["evidence"] = _holding_evidence(insight)
        if not insight.get("aiCommentary"):
            symbol = str(insight.get("symbol") or "")
            technical = insight.get("technical", {}) or {}
            insight["aiCommentary"] = ollama_client.analyse_holding(
                symbol, technical, task="portfolio_analysis"
            )

    if not result.get("insights") and holding_insights:
        summary_parts = _portfolio_summary_evidence(
            holding_insights,
            str(result.get("concentrationRisk") or "unknown"),
        )
        avg_conf = 0.0
        conf_values: list[float] = []
        for item in holding_insights:
            try:
                conf_values.append(float(item.get("confidence") or 0.0))
            except (TypeError, ValueError):
                continue
        if conf_values:
            avg_conf = sum(conf_values) / len(conf_values)
        result["insights"] = [
            {
                "id": "portfolio-health",
                "moduleTag": "portfolio",
                "title": "Portfolio health snapshot",
                "summary": result.get("pnlCommentary") or "Portfolio scan complete.",
                "summaryParts": summary_parts,
                "confidence": avg_conf,
                "sourceCount": len(holding_insights),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "detail": {
                    "accountBroker": result.get("activeBroker", "zerodha"),
                    "concentrationRisk": result.get("concentrationRisk", "unknown"),
                    "sectorExposureSummary": ", ".join(
                        f"{s.get('sector', '?')}: {(s.get('pct') or s.get('weight', 0) * 100):.0f}%"
                        for s in (result.get("sectorExposure") or [])[:5]
                    ) or "N/A",
                    "pnlCommentary": result.get("pnlCommentary", ""),
                },
            }
        ]

    if not result.get("pnlCommentary"):
        result["pnlCommentary"] = "Portfolio analysis complete."

    result["gpuTelemetry"] = ollama_client.last_telemetry()
    return result
