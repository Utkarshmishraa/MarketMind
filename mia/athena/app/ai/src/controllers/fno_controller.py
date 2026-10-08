from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from src.dto.canonical_contracts import FreshnessStatus
from src.dto.fno_dto import (
    FNOAnalyticsDTO,
    FNOContractDTO,
    FNOExpiryAnalyticsDTO,
    FNOGreeksDTO,
    FNOOptionDTO,
    FNOPositioningDTO,
    FNOQuoteDTO,
    FNOVolatilityDTO,
)
from src.services.fno_analytics_service import compose_fno_analytics
from src.services.fno_risk_gate import evaluate_fno_risk, FNORiskGateResult

router = APIRouter()


def _demo_analytics(symbol: str, expiry: str) -> FNOAnalyticsDTO:
    timestamp = datetime.now(timezone.utc).isoformat()
    strikes = [24700, 24750, 24800, 24850, 24900, 24950, 25000]
    options: list[FNOOptionDTO] = []

    for strike in strikes:
        for option_type, ltp, delta, oi, oi_change, iv in (
            ("CE", 184.2 if strike == 24850 else max(35.0, 24850 - strike + 184.2), 0.52, 710000, 100000, 14.2),
            ("PE", 168.9 if strike == 24850 else max(35.0, strike - 24850 + 168.9), -0.48, 740000, 90000, 14.1),
        ):
            options.append(
                FNOOptionDTO(
                    contract=FNOContractDTO(
                        underlying=symbol,
                        instrument_type="INDEX",
                        expiry=expiry,
                        strike=strike,
                        option_type=option_type,
                        contract_size=75,
                    ),
                    quote=FNOQuoteDTO(
                        ltp=round(ltp, 2),
                        bid=round(max(0, ltp - 0.5), 2),
                        ask=round(ltp + 0.5, 2),
                        volume=240000,
                        open_interest=oi,
                        open_interest_change=oi_change,
                    ),
                    greeks=FNOGreeksDTO(
                        delta=delta,
                        gamma=0.0002,
                        theta=-18.4,
                        vega=7.2,
                        rho=0.1,
                    ),
                    volatility=FNOVolatilityDTO(
                        implied_volatility=iv,
                        iv_rank=62,
                        iv_percentile=68,
                    ),
                )
            )

    positioning = FNOPositioningDTO(
        oi_pcr=1.18,
        volume_pcr=0.94,
        call_wall=25200,
        put_wall=24700,
        max_pain=24900,
        expected_move=320,
    )
    nearest_expiry = FNOExpiryAnalyticsDTO(
        expiry=expiry,
        days_to_expiry=10,
        spot=24840,
        atm_strike=24850,
        atm_iv=14.2,
        positioning=positioning,
    )

    return FNOAnalyticsDTO(
        source="fno-demo-provider",
        provider="mock-provider",
        symbol=symbol,
        timestamp=timestamp,
        freshness_ms=1000,
        freshness_status=FreshnessStatus.LIVE,
        spot=24840,
        india_vix=13.8,
        atm_iv=14.2,
        oi_pcr=positioning.oi_pcr,
        volume_pcr=positioning.volume_pcr,
        max_pain=positioning.max_pain,
        expected_move=positioning.expected_move,
        call_wall=positioning.call_wall,
        put_wall=positioning.put_wall,
        nearest_expiry=nearest_expiry,
        option_chain=options,
        observations=[
            "Put OI is concentrated below spot.",
            "Call OI concentration caps the current range.",
        ],
    )


def _served_demo(symbol: str, expiry: str) -> FNOAnalyticsDTO:
    """The fixed example values above are a calculation fixture, not market data (T-176: they were served as
    LIVE). Over HTTP they are marked UNAVAILABLE and say so, so nothing can mistake them for a live reading —
    the risk gate then blocks on freshness. Real option analytics: the Insight data service (:8004, Kite)."""
    from src.services.market_state_service import demo_data_allowed
    allowed, why = demo_data_allowed()
    if not allowed:   # 8 Oct: never example values during the session; live option analytics come from :8004
        raise HTTPException(503, f"{why} Live option analytics: http://localhost:8004/api/oi/analytics/NIFTY")
    demo = _demo_analytics(symbol, expiry)
    return demo.model_copy(update={
        "freshness_status": FreshnessStatus.UNAVAILABLE,
        "observations": ["DEMO: fixed example values, not market data. Live option analytics: http://localhost:8004/api/oi/analytics/NIFTY"],
    })


@router.get("/fno/analytics", response_model=FNOAnalyticsDTO)
def fno_analytics(
    symbol: str = Query(default="NIFTY", min_length=1, max_length=40),
    expiry: str = Query(default="2026-09-26", min_length=10, max_length=40),
) -> FNOAnalyticsDTO:
    return compose_fno_analytics(_served_demo(symbol.upper(), expiry))


@router.get("/fno/risk-gate", response_model=FNORiskGateResult)
def fno_risk_gate(
    symbol: str = Query(default="NIFTY", min_length=1, max_length=40),
    expiry: str = Query(default="2026-09-26", min_length=10, max_length=40),
) -> FNORiskGateResult:
    return evaluate_fno_risk(compose_fno_analytics(_served_demo(symbol.upper(), expiry)))
