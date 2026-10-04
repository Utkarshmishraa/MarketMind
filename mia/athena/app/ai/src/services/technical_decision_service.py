from __future__ import annotations

from src.services.position_sizing import atr_stop_targets, calculate_risk_budget_position_size


def _number(value) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric


def _level(label: str, value: float, role: str) -> dict:
    return {"label": label, "value": round(value, 2), "role": role}


def _confidence_components(analysis: dict, confidence: int, signal: str) -> list[dict]:
    raw_components = analysis.get("scoreComponents") or []
    direction = -1.0 if signal in {"SELL", "BREAKDOWN", "HIGH RISK"} else 1.0
    directed = [
        {
            "factor": str(component.get("factor") or "Unknown"),
            "rawScore": float(component.get("rawScore") or 0.0) * direction,
        }
        for component in raw_components
    ]
    total = sum(component["rawScore"] for component in directed)
    if not directed or abs(total) < 1e-9:
        return []

    result = [
        {
            "factor": component["factor"],
            "points": round(component["rawScore"] / total * confidence),
            "effect": "supporting" if component["rawScore"] > 0 else "contradicting" if component["rawScore"] < 0 else "neutral",
        }
        for component in directed
    ]
    difference = confidence - sum(component["points"] for component in result)
    if difference:
        strongest = max(range(len(result)), key=lambda index: abs(directed[index]["rawScore"]))
        result[strongest]["points"] += difference
    return result


def _calibrate_trigger_confidence(
    raw_confidence: int,
    signal: str,
    trend: str,
    macd_hist: float | None,
    rsi: float | None,
    volume_ratio: float | None,
    pct_change: float,
) -> int:
    """Cap confidence when directional confirmation is weak.

    Technical score strength can look high even when corroboration is mixed.
    This keeps trigger confidence realistic for production decisioning UX.
    """
    signal_upper = str(signal or "WATCH").upper()
    trend_upper = str(trend or "SIDEWAYS").upper()
    bearish_signal = signal_upper in {"SELL", "BREAKDOWN", "HIGH RISK"}
    bullish_signal = signal_upper in {"BUY", "BREAKOUT"}

    if bearish_signal:
        confirmations = 0
        if trend_upper == "BEARISH":
            confirmations += 1
        if macd_hist is not None and macd_hist < 0:
            confirmations += 1
        if volume_ratio is not None and volume_ratio >= 1.2:
            confirmations += 1
        if pct_change <= -2.0:
            confirmations += 1
        if rsi is not None and rsi < 45:
            confirmations += 1

        # Sideways + weak distribution should not score as a very high-conviction SELL.
        if trend_upper == "SIDEWAYS" and confirmations <= 2:
            return min(raw_confidence, 65)
        if confirmations <= 2:
            return min(raw_confidence, 69)
        if confirmations == 3:
            return min(raw_confidence, 78)
        return min(raw_confidence, 88)

    if bullish_signal:
        confirmations = 0
        if trend_upper == "BULLISH":
            confirmations += 1
        if macd_hist is not None and macd_hist > 0:
            confirmations += 1
        if volume_ratio is not None and volume_ratio >= 1.2:
            confirmations += 1
        if pct_change >= 1.0:
            confirmations += 1
        if rsi is not None and rsi >= 50:
            confirmations += 1

        if trend_upper == "SIDEWAYS" and confirmations <= 2:
            return min(raw_confidence, 66)
        if confirmations <= 2:
            return min(raw_confidence, 70)
        if confirmations == 3:
            return min(raw_confidence, 80)
        return min(raw_confidence, 90)

    # Non-actionable labels (WATCH/BUY WATCH/BOOK PROFIT WATCH) should not read as high conviction.
    return min(raw_confidence, 76)


def build_position_sizing(envelope: dict, account_value: float, risk_percent: float) -> dict:
    plan = envelope.get("plan") or {}
    entry_price = _number(plan.get("referenceEntry"))
    stop_loss = _number(plan.get("effectiveStop"))
    risk_fraction = risk_percent / 100.0
    if plan.get("status") != "actionable" or not entry_price or not stop_loss:
        return {"status": "unavailable", "reason": "An actionable entry and valid stop are required."}

    shares = calculate_risk_budget_position_size(
        account_value=account_value,
        entry_price=entry_price,
        stop_loss=stop_loss,
        risk_fraction=risk_fraction,
    )
    risk_budget = account_value * risk_fraction
    position_value = shares * entry_price
    max_loss = shares * (entry_price - stop_loss)
    return {
        "status": "calculated",
        "accountValue": round(account_value, 2),
        "riskPercent": round(risk_percent, 2),
        "riskBudget": round(risk_budget, 2),
        "entryPrice": round(entry_price, 2),
        "stopLoss": round(stop_loss, 2),
        "shares": shares,
        "positionValue": round(position_value, 2),
        "capitalUsedPct": round(position_value / account_value * 100, 2),
        "maxLossAtStop": round(max_loss, 2),
    }


def build_technical_decision_envelope(analysis: dict) -> dict:
    price_data = analysis.get("price") or {}
    indicators = analysis.get("indicators") or {}
    levels = analysis.get("levels") or {}
    entry_context = analysis.get("entryContext") or {}
    breakout_context = analysis.get("breakoutContext") or {}

    price = _number(price_data.get("current")) or 0.0
    pct_change = _number(price_data.get("pctChange")) or 0.0
    atr = _number(indicators.get("atr")) or 0.0
    atr_pct = (atr / price * 100.0) if price > 0 and atr > 0 else None
    rsi = _number(indicators.get("rsi"))
    weekly_rsi = _number(indicators.get("rsiWeekly"))
    macd_hist = _number((indicators.get("macd") or {}).get("histogram"))
    volume_ratio = _number(indicators.get("volumeRatio"))
    sma20 = _number(indicators.get("sma20"))
    sma50 = _number(indicators.get("sma50"))
    sma200 = _number(indicators.get("sma200"))
    support = _number(levels.get("support"))
    resistance = _number(levels.get("resistance"))
    high52 = _number(price_data.get("high52w"))
    signal = str(analysis.get("signal") or "WATCH").upper()
    trend = str(analysis.get("trend") or "SIDEWAYS").upper()
    raw_confidence = round(float(analysis.get("confidence") or 0.0) * 100)
    confidence = _calibrate_trigger_confidence(
        raw_confidence=raw_confidence,
        signal=signal,
        trend=trend,
        macd_hist=macd_hist,
        rsi=rsi,
        volume_ratio=volume_ratio,
        pct_change=pct_change,
    )
    confidence_components = _confidence_components(analysis, confidence, signal)

    evidence = [
        {
            "factor": "Trend",
            "verdict": "positive" if trend == "BULLISH" else "negative" if trend == "BEARISH" else "neutral",
            "evidence": f"Price trend is {trend.lower()}.",
        },
        {
            "factor": "Momentum",
            "verdict": "positive" if (macd_hist or 0) > 0 else "negative",
            "evidence": f"MACD histogram {macd_hist:.2f}." if macd_hist is not None else "MACD unavailable.",
        },
        {
            "factor": "RSI",
            "verdict": "positive" if rsi is not None and rsi < 40 else "negative" if rsi is not None and rsi > 70 else "neutral",
            "evidence": (
                f"Daily RSI(14) {rsi:.1f}" + (f"; weekly RSI(14) {weekly_rsi:.1f}." if weekly_rsi is not None else ".")
                if rsi is not None
                else "RSI unavailable."
            ),
        },
        {
            "factor": "Volume",
            "verdict": "positive" if (volume_ratio or 0) >= 1.5 else "neutral",
            "evidence": f"{volume_ratio:.2f}x 20-session average." if volume_ratio is not None else "Volume ratio unavailable.",
        },
        {
            "factor": "Daily move",
            "verdict": "negative" if pct_change <= -3 else "positive" if pct_change >= 3 else "neutral",
            "evidence": f"{pct_change:+.2f}% versus previous close.",
        },
        {
            "factor": "Multi-timeframe",
            "verdict": "positive" if breakout_context.get("multiTimeframeConfirmed") else "unavailable",
            "evidence": (
                "Daily and weekly confirmation present."
                if breakout_context.get("multiTimeframeConfirmed")
                else "Full intraday/daily/weekly agreement is not available."
            ),
        },
    ]

    risk_factors: list[dict] = []
    risk_score = 15
    risk_factors.append({"factor": "Base market risk", "points": 15})
    if atr_pct is not None:
        points = min(40, round(atr_pct * 4))
        risk_score += points
        risk_factors.append({"factor": f"ATR volatility {atr_pct:.1f}%", "points": points})
    if pct_change < 0:
        points = min(20, round(abs(pct_change) * 2))
        risk_score += points
        risk_factors.append({"factor": f"Adverse daily move {pct_change:.1f}%", "points": points})
    if trend == "SIDEWAYS":
        risk_score += 8
        risk_factors.append({"factor": "Sideways trend", "points": 8})
    elif trend == "BEARISH":
        risk_score += 15
        risk_factors.append({"factor": "Bearish trend", "points": 15})
    if volume_ratio is not None and volume_ratio < 0.5:
        risk_score += 10
        risk_factors.append({"factor": "Low participation", "points": 10})
    risk_score = min(100, risk_score)
    risk_band = "LOW" if risk_score < 35 else "MEDIUM" if risk_score < 65 else "HIGH"

    support_levels: list[dict] = []
    if resistance and price > resistance:
        support_levels.append(_level("Breakout base", resistance, "immediate"))
    for label, value, role in (
        ("EMA/SMA 20", sma20, "secondary"),
        ("SMA 50", sma50, "major"),
        ("Structural support", support, "major"),
        ("SMA 200", sma200, "long_term"),
    ):
        if value and value < price and all(abs(value - row["value"]) / value > 0.01 for row in support_levels):
            support_levels.append(_level(label, value, role))
    support_levels.sort(key=lambda row: row["value"], reverse=True)

    resistance_levels: list[dict] = []
    if resistance and resistance > price:
        resistance_levels.append(_level("Structural resistance", resistance, "immediate"))
    if high52 and high52 > price and all(abs(high52 - row["value"]) / high52 > 0.01 for row in resistance_levels):
        resistance_levels.append(_level("52-week high", high52, "major"))

    entry_confirmed = signal in {"BUY", "BREAKOUT"} and entry_context.get("status") == "confirmed"
    plan = {
        "status": "actionable" if entry_confirmed else "wait",
        "horizon": "Swing (2-6 weeks)",
        "aggressiveEntry": None,
        "conservativeEntry": None,
        "atrStop": None,
        "technicalStop": None,
        "targets": [],
        "riskReward": None,
        "riskRewardBreakdown": None,
        "entryRationale": [],
        "referenceEntry": None,
        "effectiveStop": None,
        "invalidation": [],
    }
    if entry_confirmed and price > 0 and atr > 0:
        plan["aggressiveEntry"] = {
            "low": round(max(0.01, price - atr * 0.20), 2),
            "high": round(price + atr * 0.10, 2),
        }
        anchor = support_levels[0]["value"] if support_levels else max(0.01, price - atr)
        plan["conservativeEntry"] = {
            "low": round(max(0.01, anchor - atr * 0.20), 2),
            "high": round(anchor + atr * 0.20, 2),
        }
        atr_stop, _ = atr_stop_targets(price, atr, "BUY")
        technical_stop = round(max(0.01, anchor - atr * 0.50), 2)
        effective_stop = max(atr_stop, technical_stop)
        risk_amount = max(0.01, price - effective_stop)
        plan["atrStop"] = atr_stop
        plan["technicalStop"] = technical_stop
        plan["referenceEntry"] = round(price, 2)
        plan["effectiveStop"] = round(effective_stop, 2)
        plan["targets"] = [
            {"label": "Target 1", "value": round(price + risk_amount, 2), "probability": None},
            {"label": "Target 2", "value": round(price + risk_amount * 2, 2), "probability": None},
            {"label": "Target 3", "value": round(price + risk_amount * 3, 2), "probability": None},
        ]
        best_target = max(float(target["value"]) for target in plan["targets"])
        reward_amount = max(0.0, best_target - price)
        plan["riskReward"] = round(reward_amount / risk_amount, 2)
        plan["riskRewardBreakdown"] = {
            "referenceEntry": round(price, 2),
            "effectiveStop": round(effective_stop, 2),
            "riskPerShare": round(risk_amount, 2),
            "target": round(best_target, 2),
            "rewardPerShare": round(reward_amount, 2),
            "ratio": round(reward_amount / risk_amount, 2),
        }
        rationale: list[str] = []
        if support_levels:
            rationale.append(f"Anchor near support at ₹{support_levels[0]['value']:.2f} improves risk placement.")
        rationale.append(f"ATR-based stop at ₹{atr_stop:.2f} and technical stop at ₹{technical_stop:.2f} are combined conservatively.")
        if atr_pct is not None:
            rationale.append(f"ATR is {atr_pct:.1f}% of price, used to size entry zone and stop buffer.")
        if volume_ratio is not None:
            rationale.append(f"Volume confirmation is {volume_ratio:.2f}x 20-session average.")
        plan["entryRationale"] = rationale
        plan["invalidation"] = [
            f"Daily close below ₹{technical_stop:.2f}.",
            "Entry signal downgraded to WATCH, SELL, BREAKDOWN, or HIGH RISK.",
            "Fresh bearish crossover conflicts with the entry thesis.",
        ]
    else:
        reasons = entry_context.get("reasons") or ["entry_not_confirmed"]
        plan["invalidation"] = [str(reason).replace("_", " ") for reason in reasons]

    supplied_coverage = {
        str(layer.get("layer") or ""): layer
        for layer in (analysis.get("decisionCoverage") or [])
        if isinstance(layer, dict)
    }
    coverage_aliases = {
        "Technical": ("Technical",),
        "Market context": ("Market context",),
        "Sector relative strength": ("Sector relative strength", "Sector strength"),
        "Fundamentals": ("Fundamentals",),
        "News": ("News",),
        "Historical validation": ("Historical validation",),
        "Ownership": ("Ownership",),
        "Governance": ("Governance",),
        "Management commentary": ("Management commentary",),
    }
    fallback_status = {
        "Technical": ("available", "Complete", 100),
        "Market context": ("pending_data", "Pending data", 0),
        "Sector relative strength": ("pending_data", "Pending data", 0),
        "Fundamentals": ("pending_data", "Pending data", 0),
        "News": ("unavailable", "Unavailable", 0),
        "Historical validation": ("pending_data", "Pending data", 0),
        "Ownership": ("pending_data", "Pending data", 0),
        "Governance": ("pending_data", "Pending data", 0),
        "Management commentary": ("pending_data", "Pending data", 0),
    }
    layer_coverage = []
    for layer_name, aliases in coverage_aliases.items():
        supplied = next((supplied_coverage.get(alias) for alias in aliases if supplied_coverage.get(alias)), None)
        if supplied:
            completion = max(0, min(100, int(supplied.get("completion") or 0)))
            layer_coverage.append({
                "layer": layer_name,
                "status": str(supplied.get("status") or ("available" if completion == 100 else "partial")),
                "displayStatus": str(
                    supplied.get("displayStatus")
                    or ("Complete" if completion == 100 else "Partial" if completion > 0 else "Pending data")
                ),
                "completion": completion,
            })
        else:
            status, display_status, completion = fallback_status[layer_name]
            layer_coverage.append({
                "layer": layer_name,
                "status": status,
                "displayStatus": display_status,
                "completion": completion,
            })
    readiness = round(sum(layer["completion"] for layer in layer_coverage) / len(layer_coverage))
    incomplete_layers = [
        layer["layer"].lower()
        for layer in layer_coverage
        if layer["completion"] < 100
    ]
    explanation_parts = [
        f"The {signal.lower()} setup has {confidence}% technical-trigger confidence.",
        f"Trend is {trend.lower()}, MACD momentum is {'positive' if (macd_hist or 0) > 0 else 'negative'}, "
        f"and volume is {volume_ratio:.2f}x its 20-session average." if volume_ratio is not None else
        f"Trend is {trend.lower()} and MACD momentum is {'positive' if (macd_hist or 0) > 0 else 'negative'}; volume confirmation is unavailable.",
    ]
    if atr_pct is not None:
        explanation_parts.append(f"ATR is {atr_pct:.1f}% of price, placing technical risk in the {risk_band.lower()} band.")
    if incomplete_layers:
        explanation_parts.append(
            f"This remains a technical trigger because {', '.join(incomplete_layers)} evidence is incomplete."
        )
    else:
        explanation_parts.append(
            "All required research layers are populated, but this score remains technical-trigger confidence rather than recommendation confidence."
        )

    return {
        "scope": "technical_trigger_with_research_evidence" if readiness > 17 else "technical_trigger_only",
        "confidence": {
            "value": confidence,
            "method": "deterministic threshold-relative composite; outcome calibration pending",
            "isOverallRecommendationConfidence": False,
            "evidence": evidence,
            "components": confidence_components,
        },
        "risk": {
            "score": risk_score,
            "band": risk_band,
            "atr": round(atr, 2) if atr > 0 else None,
            "atrPct": round(atr_pct, 2) if atr_pct is not None else None,
            "factors": risk_factors,
        },
        "levels": {
            "supports": support_levels[:4],
            "resistances": resistance_levels[:3],
            "priceDiscovery": bool(price > 0 and not resistance_levels),
        },
        "plan": plan,
        "positionSizing": {
            "status": "requires_inputs" if plan["status"] == "actionable" else "unavailable",
            "reason": (
                "Enter capital and maximum loss percentage to calculate whole-share sizing."
                if plan["status"] == "actionable"
                else "Position sizing requires an actionable entry plan."
            ),
        },
        "coverage": layer_coverage,
        "evidenceContexts": analysis.get("decisionEvidence") or {},
        "investmentReadiness": {
            "value": readiness,
            "method": "completed evidence layers divided by required evidence layers",
            "isRecommendationConfidence": False,
        },
        "explanation": " ".join(explanation_parts),
        "summary": (
            f"{signal} is a technical trigger with {confidence}% trigger confidence, {risk_band.lower()} "
            f"technical risk, and {readiness}% measured research-evidence coverage. "
            "It is not a final investment recommendation."
        ),
    }
