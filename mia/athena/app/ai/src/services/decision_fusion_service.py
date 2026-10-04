from __future__ import annotations

from typing import Any


_BUY_SIGNALS = {"BUY", "BREAKOUT", "SUPPORT REACHED", "AVERAGE WATCH", "BUY WATCH"}
_SELL_SIGNALS = {"SELL", "BREAKDOWN", "HIGH RISK", "RESISTANCE REACHED", "BOOK PROFIT WATCH"}


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _confidence_pct(value: Any) -> float:
    raw = _to_float(value, 0.0)
    if raw <= 1.0:
        raw *= 100.0
    return round(_clamp(raw, 0.0, 100.0), 1)


def _risk_reward_value(position_intelligence: dict | None) -> float | None:
    if not isinstance(position_intelligence, dict):
        return None
    rr = position_intelligence.get("riskReward")
    if isinstance(rr, dict):
        for key in ("ratio", "value", "riskReward"):
            if rr.get(key) is not None:
                parsed = _to_float(rr.get(key), 0.0)
                return round(parsed, 2) if parsed > 0 else None
        return None
    parsed = _to_float(rr, 0.0)
    return round(parsed, 2) if parsed > 0 else None


def _signal_bias(signal: str) -> float:
    upper = (signal or "").strip().upper()
    if upper in _BUY_SIGNALS:
        return 1.0
    if upper in _SELL_SIGNALS:
        return -1.0
    return 0.0


def _liquidity_score(liquidity: dict | None) -> float:
    if not isinstance(liquidity, dict):
        return 50.0
    # Prefer normalized score if present, else map stars to 0-100.
    if liquidity.get("score") is not None:
        return _clamp(_to_float(liquidity.get("score"), 50.0), 0.0, 100.0)
    stars = _to_float(liquidity.get("stars"), 0.0)
    if stars <= 0:
        return 50.0
    return _clamp((stars / 5.0) * 100.0, 0.0, 100.0)


def fuse_holding_decision(
    symbol: str,
    technical_snapshot: dict | None,
    position_intelligence: dict | None,
    liquidity: dict | None = None,
) -> dict:
    tech = technical_snapshot or {}
    pos = position_intelligence or {}

    technical_conf = _confidence_pct(tech.get("confidence"))
    position_conf = _confidence_pct(pos.get("confidence"))
    signal = str(tech.get("signal") or "WATCH").upper()

    recommendation = str(pos.get("recommendation") or "HOLD").upper()
    suggested_action = str(pos.get("suggestedAction") or "Hold current position")

    health_scores = pos.get("healthScores") if isinstance(pos.get("healthScores"), dict) else {}
    overall_health = _clamp(_to_float(health_scores.get("overall"), 50.0), 0.0, 100.0)
    technical_health = _clamp(_to_float(health_scores.get("technical"), technical_conf), 0.0, 100.0)

    liquidity_component = _liquidity_score(liquidity)
    risk_reward = _risk_reward_value(pos)
    risk_reward_component = _clamp((_to_float(risk_reward, 1.0) / 3.0) * 100.0, 0.0, 100.0)

    signal_component = 50.0 + (_signal_bias(signal) * 20.0)

    opportunity_score = round(
        _clamp(
            (0.35 * overall_health)
            + (0.20 * technical_health)
            + (0.20 * technical_conf)
            + (0.15 * liquidity_component)
            + (0.10 * risk_reward_component)
            + (0.05 * signal_component),
            0.0,
            100.0,
        ),
        1,
    )

    investment_score = round(_clamp((0.6 * opportunity_score) + (0.4 * position_conf), 0.0, 100.0), 1)
    fused_confidence = round(_clamp((0.55 * position_conf) + (0.45 * technical_conf), 0.0, 100.0), 1)

    return {
        "symbol": str(symbol or "").upper(),
        "recommendation": recommendation,
        "suggestedAction": suggested_action,
        "technicalSignal": signal,
        "technicalConfidence": technical_conf,
        "positionConfidence": position_conf,
        "confidence": fused_confidence,
        "opportunityScore": opportunity_score,
        "investmentScore": investment_score,
        "riskReward": risk_reward,
    }


def rank_opportunities(
    candidates: list[dict],
    account_value: float,
    max_positions: int,
    min_confidence: float,
) -> dict:
    safe_account_value = max(0.0, _to_float(account_value, 0.0))
    max_slots = max(1, int(max_positions or 1))
    confidence_floor = _clamp(_to_float(min_confidence, 0.0), 0.0, 100.0)

    scored: list[dict] = []
    for row in candidates or []:
        fusion = row.get("decisionFusion") if isinstance(row, dict) else None
        if not isinstance(fusion, dict):
            continue

        confidence = _confidence_pct(fusion.get("confidence"))
        if confidence < confidence_floor:
            continue

        investment_score = _clamp(_to_float(fusion.get("investmentScore"), 0.0), 0.0, 100.0)
        opportunity_score = _clamp(_to_float(fusion.get("opportunityScore"), 0.0), 0.0, 100.0)
        risk_reward = _to_float(fusion.get("riskReward"), 0.0)
        scored.append(
            {
                "symbol": str(row.get("symbol") or "").upper(),
                "companyName": row.get("companyName") or str(row.get("symbol") or "").upper(),
                "investmentScore": round(max(investment_score, opportunity_score), 1),
                "confidence": confidence,
                "riskReward": round(risk_reward, 2) if risk_reward > 0 else None,
                "decisionFusion": fusion,
            }
        )

    scored.sort(key=lambda item: (item["investmentScore"], item["confidence"]), reverse=True)
    picks = scored[:max_slots]

    investable_capital = round(safe_account_value * 0.85, 2)
    allocated_capital = 0.0

    if picks:
        total_score = sum(max(1.0, _to_float(item.get("investmentScore"), 1.0)) for item in picks)
        for item in picks:
            weight = max(1.0, _to_float(item.get("investmentScore"), 1.0)) / total_score
            allocated = round(investable_capital * weight, 2)
            allocated_capital += allocated
            item["allocatedAmount"] = allocated
            item["allocationWeightPct"] = round(weight * 100.0, 1)
            item["opportunityCostNote"] = "Top-ranked by deterministic blended score."

    allocated_capital = round(min(investable_capital, allocated_capital), 2)
    cash_reserve = round(max(0.0, safe_account_value - allocated_capital), 2)

    return {
        "items": picks,
        "capitalPlan": {
            "investableCapital": investable_capital,
            "allocatedCapital": allocated_capital,
            "cashReserve": cash_reserve,
            "cashReservePct": round((cash_reserve / safe_account_value) * 100.0, 1) if safe_account_value > 0 else 100.0,
            "maxPositions": max_slots,
        },
    }
