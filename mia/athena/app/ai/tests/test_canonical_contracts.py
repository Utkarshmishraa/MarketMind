import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.contracts.boundary import ContractBoundary
from src.controllers.fno_controller import _demo_analytics
from src.engines import (
    CalculationContext,
    EngineRegistry,
    ExpectedMoveEngine,
    FNOChangeDetector,
    MaxPainEngine,
    PCREngine,
)
from src.pipeline.opportunity_pipeline import OpportunityPipeline
from src.services.fno_analytics import (
    classify_futures_buildup,
    detect_unusual_activity,
)
from src.services.fno_analytics_service import compose_fno_analytics
from src.services.fno_risk_gate import evaluate_fno_risk
from src.dto.canonical_contracts import (
    FreshnessStatus,
    MarketSnapshotDTO,
    NewsItemDTO,
    OpportunityDTO,
    ResearchItemDTO,
    RiskVerdictDTO,
    SignalDTO,
    ValidationStatus,
)
from src.dto.fno_dto import (
    FNOAnalyticsDTO,
    FNOContractDTO,
    FNOExpiryAnalyticsDTO,
    FNOFuturesAnalyticsDTO,
    FNOGreeksDTO,
    FNOIVSkewDTO,
    FNOOIMigrationDTO,
    FNOOptionDTO,
    FNOPositioningDTO,
    FNOQuoteDTO,
    FNOTermStructurePointDTO,
    FNOUnusualActivityDTO,
    FNOVolatilityDTO,
)


def test_signal_contract_accepts_fresh_payload():
    signal = SignalDTO(
        source="news-feed",
        provider="alpha-vantage",
        symbol="NIFTY50",
        timestamp="2026-07-01T10:00:00Z",
        signal="BUY",
        confidence=0.82,
        action="accumulate",
        freshness_ms=42000,
        freshness_status=FreshnessStatus.RECENT,
        risk_flags=["beta"],
    )
    assert signal.validation_status == ValidationStatus.VALID
    assert signal.freshness_status == FreshnessStatus.RECENT


def test_stale_signal_is_flagged_for_validation():
    signal = SignalDTO(
        source="news-feed",
        provider="alpha-vantage",
        symbol="NIFTY50",
        timestamp="2026-07-01T10:00:00Z",
        signal="BUY",
        confidence=0.82,
        freshness_ms=600000,
        freshness_status=FreshnessStatus.STALE,
    )
    assert signal.validation_status == ValidationStatus.STALE


def test_signal_requires_freshness_metadata_for_live_payload():
    with pytest.raises(ValueError):
        SignalDTO(
            source="news-feed",
            provider="alpha-vantage",
            symbol="NIFTY50",
            timestamp="2026-07-01T10:00:00Z",
            signal="BUY",
            confidence=0.82,
            freshness_status=FreshnessStatus.LIVE,
        )


def test_market_snapshot_requires_price_fields():
    with pytest.raises(ValueError):
        MarketSnapshotDTO(
            source="market-data",
            provider="nse",
            symbol="RELIANCE",
            timestamp="2026-07-01T10:00:00Z",
            freshness_ms=2000,
            freshness_status=FreshnessStatus.LIVE,
            open=None,
            high=None,
            low=None,
            close=None,
            ltp=None,
        )


def test_news_and_research_contracts_are_strict():
    news = NewsItemDTO(
        source="news-feed",
        provider="money-control",
        symbol="INFY",
        timestamp="2026-07-01T10:00:00Z",
        id="news-1",
        title="Infosys grows",
        summary="Strong quarter guidance.",
        confidence=0.9,
        freshness_ms=18000,
        freshness_status=FreshnessStatus.LIVE,
    )
    research = ResearchItemDTO(
        source="research-feed",
        provider="fundamentals",
        symbol="INFY",
        timestamp="2026-07-01T10:00:00Z",
        id="research-1",
        title="Operating leverage improves",
        summary="Margins improved sequentially.",
        confidence=0.85,
        freshness_ms=54000,
        freshness_status=FreshnessStatus.RECENT,
    )
    assert news.provider == "money-control"
    assert research.category == "research"


def test_risk_verdict_contract_rejects_missing_freshness():
    with pytest.raises(ValueError):
        RiskVerdictDTO(
            symbol="TCS",
            source="risk-engine",
            provider="internal",
            timestamp="2026-07-01T10:00:00Z",
            severity="HIGH",
            triggered_rules=["volatility", "drawdown"],
            rationale="Portfolio exposures exceed the threshold.",
            risk_flags=["drawdown"],
            freshness_status=FreshnessStatus.LIVE,
        )


def test_contract_boundary_rejects_stale_market_payload():
    with pytest.raises(ValueError, match="contract validation rejected"):
        ContractBoundary.adapt_market(
            {
                "symbol": "RELIANCE",
                "timestamp": "2026-07-01T10:00:00Z",
                "close": 2860.0,
                "freshness_ms": 600000,
                "freshness_status": FreshnessStatus.STALE,
            },
            provider="mock-market",
        )


def test_contract_boundary_rejects_stale_news_payload():
    with pytest.raises(ValueError, match="contract validation rejected"):
        ContractBoundary.adapt_news(
            {
                "symbol": "INFY",
                "timestamp": "2026-07-01T10:00:00Z",
                "id": "news-2",
                "title": "Infosys outlook revised",
                "summary": "Company guidance is weak.",
                "confidence": 0.76,
                "freshness_ms": 900000,
                "freshness_status": FreshnessStatus.VERY_STALE,
            },
            provider="mock-news",
        )


def test_market_news_pipeline_builds_signal_and_risk_verdict():
    market = ContractBoundary.adapt_market(
        {
            "symbol": "RELIANCE",
            "timestamp": "2026-07-01T10:00:00Z",
            "open": 2848.0,
            "high": 2865.0,
            "low": 2840.0,
            "close": 2856.0,
            "ltp": 2856.5,
            "volume": 1200000,
            "freshness_ms": 1500,
            "freshness_status": FreshnessStatus.LIVE,
        },
        provider="mock-market",
    )
    news = ContractBoundary.adapt_news(
        {
            "symbol": "RELIANCE",
            "timestamp": "2026-07-01T09:59:00Z",
            "id": "news-3",
            "title": "Reliance executes expansion plan",
            "summary": "Management guidance remains constructive.",
            "confidence": 0.81,
            "freshness_ms": 1200,
            "freshness_status": FreshnessStatus.LIVE,
        },
        provider="mock-news",
    )

    signal = ContractBoundary.build_signal(
        market,
        news,
        signal="BUY",
        confidence=0.82,
        action="accumulate",
        provider="contract-boundary-test",
    )
    risk = ContractBoundary.build_risk_verdict(
        signal,
        severity="MEDIUM",
        triggered_rules=["volatility", "news-overlap"],
        rationale="Market and news context are aligned and within the acceptable risk envelope.",
        provider="risk-engine-test",
    )

    assert signal.validation_status == ValidationStatus.VALID
    assert risk.validation_status == ValidationStatus.VALID
    assert signal.symbol == "RELIANCE"
    assert risk.symbol == "RELIANCE"


def test_opportunity_pipeline_emits_canonical_decision():
    opportunity = OpportunityPipeline().run(
        market={
            "symbol": "RELIANCE",
            "timestamp": "2026-07-01T10:00:00Z",
            "close": 2856.0,
            "freshness_ms": 1500,
            "freshness_status": FreshnessStatus.LIVE,
        },
        news=[
            {
                "symbol": "RELIANCE",
                "timestamp": "2026-07-01T09:59:00Z",
                "id": "news-4",
                "title": "Reliance expansion remains on track",
                "summary": "Management guidance remains constructive.",
                "confidence": 0.81,
                "freshness_ms": 1200,
                "freshness_status": FreshnessStatus.LIVE,
            }
        ],
    )

    assert isinstance(opportunity, OpportunityDTO)
    assert opportunity.symbol == "RELIANCE"
    assert opportunity.decision == "BUY"
    assert opportunity.signal.symbol == opportunity.risk_verdict.symbol
    assert opportunity.validation_status == ValidationStatus.VALID


def test_opportunity_pipeline_rejects_stale_market_before_decision():
    with pytest.raises(ValueError, match="contract validation rejected"):
        OpportunityPipeline().run(
            market={
                "symbol": "RELIANCE",
                "timestamp": "2026-07-01T10:00:00Z",
                "close": 2856.0,
                "freshness_ms": 900000,
                "freshness_status": FreshnessStatus.STALE,
            },
            news=[
                {
                    "symbol": "RELIANCE",
                    "timestamp": "2026-07-01T09:59:00Z",
                    "id": "news-5",
                    "title": "Reliance expansion remains on track",
                    "summary": "Management guidance remains constructive.",
                    "confidence": 0.81,
                    "freshness_ms": 1200,
                    "freshness_status": FreshnessStatus.LIVE,
                }
            ],
        )


def test_fno_contract_models_keep_raw_and_derived_data_separate():
    contract = FNOContractDTO(
        underlying="NIFTY",
        instrument_type="INDEX",
        expiry="2026-09-26",
        strike=25000,
        option_type="CE",
        contract_size=75,
    )
    quote = FNOQuoteDTO(
        ltp=184.2,
        bid=183.9,
        ask=184.5,
        volume=120000,
        open_interest=850000,
        open_interest_change=125000,
    )
    option = FNOOptionDTO(
        contract=contract,
        quote=quote,
        greeks=FNOGreeksDTO(delta=0.52, gamma=0.0002, theta=-18.4, vega=7.2, rho=0.1),
        volatility=FNOVolatilityDTO(implied_volatility=14.2, iv_rank=62, iv_percentile=68),
    )
    positioning = FNOPositioningDTO(
        oi_pcr=1.18,
        volume_pcr=0.94,
        call_wall=25200,
        put_wall=24700,
        max_pain=24900,
        expected_move=320,
    )
    expiry = FNOExpiryAnalyticsDTO(
        expiry="2026-09-26",
        days_to_expiry=10,
        spot=24840,
        atm_strike=24850,
        atm_iv=14.2,
        positioning=positioning,
    )
    analytics = FNOAnalyticsDTO(
        source="fno-feed",
        provider="mock-provider",
        symbol="NIFTY",
        timestamp="2026-09-16T10:00:00Z",
        freshness_ms=1500,
        freshness_status=FreshnessStatus.LIVE,
        spot=24840,
        india_vix=13.8,
        atm_iv=14.2,
        oi_pcr=1.18,
        volume_pcr=0.94,
        max_pain=24900,
        expected_move=320,
        call_wall=25200,
        put_wall=24700,
        nearest_expiry=expiry,
        option_chain=[option],
        observations=["Put OI is concentrated below spot."],
    )

    assert analytics.option_chain[0].quote.open_interest_change == 125000
    assert analytics.option_chain[0].greeks.delta == 0.52
    assert analytics.nearest_expiry.positioning.oi_pcr == 1.18


def test_fno_demo_provider_emits_canonical_analytics():
    analytics = _demo_analytics("NIFTY", "2026-09-26")

    assert isinstance(analytics, FNOAnalyticsDTO)
    assert analytics.provider == "mock-provider"
    assert analytics.freshness_status is FreshnessStatus.LIVE
    assert len(analytics.option_chain) == 14
    assert {item.contract.option_type for item in analytics.option_chain} == {"CE", "PE"}


def test_max_pain_engine_is_deterministic_and_versioned():
    analytics = _demo_analytics("NIFTY", "2026-09-26")
    context = CalculationContext(
        input_snapshot_id="snapshot-1",
        as_of=datetime.fromisoformat("2026-09-16T10:00:00+00:00"),
        engine_version=MaxPainEngine.engine_version,
        methodology_version=MaxPainEngine.methodology_version,
    )
    engine = MaxPainEngine()

    first = engine.run(analytics.option_chain, context=context)
    second = engine.run(analytics.option_chain, context=context)

    assert first.output == second.output
    assert first.output_hash == second.output_hash
    assert first.engine_name == "max_pain"


def test_engine_registry_rejects_duplicate_names():
    registry = EngineRegistry()
    registry.register(MaxPainEngine())

    with pytest.raises(ValueError, match="already registered"):
        registry.register(MaxPainEngine())


def test_pcr_and_expected_move_engines_are_typed_and_deterministic():
    analytics = _demo_analytics("NIFTY", "2026-09-26")
    context = CalculationContext(
    input_snapshot_id="snapshot-1",
    as_of=datetime.fromisoformat("2026-09-16T10:00:00+00:00"),
    engine_version="1.0.0",
    methodology_version="1.0.0",
    )

    pcr = PCREngine().run(analytics.option_chain, context=context)
    expected = ExpectedMoveEngine().run(
    spot=analytics.spot,
    implied_volatility_percent=analytics.atm_iv,
    days_to_expiry=analytics.nearest_expiry.days_to_expiry,
    context=context,
    )

    assert pcr.output.open_interest_pcr == pytest.approx(1.0422535211)
    assert pcr.output.volume_pcr == 1.0
    assert expected.output.expected_move > 0
    assert expected.output.lower_bound < analytics.spot < expected.output.upper_bound


def test_change_detector_reports_only_changed_fields():
    previous = _demo_analytics("NIFTY", "2026-09-26")
    current = previous.model_copy(update={"spot": previous.spot + 40, "india_vix": previous.india_vix + 1})
    context = CalculationContext(
    input_snapshot_id="snapshot-2",
    as_of=datetime.fromisoformat("2026-09-16T10:01:00+00:00"),
    engine_version="1.0.0",
    methodology_version="1.0.0",
    )

    result = FNOChangeDetector().run(previous, current=current, context=context)

    assert [change.field for change in result.output.changes] == ["spot", "india_vix"]
    assert result.output.changes[0].direction == "UP"


def test_fno_composition_recalculates_derived_fields_from_chain():
    source = _demo_analytics("NIFTY", "2026-09-26")

    composed = compose_fno_analytics(source)

    assert composed.oi_pcr == pytest.approx(1.0422535211)
    assert composed.volume_pcr == pytest.approx(1.0)
    assert composed.max_pain == composed.nearest_expiry.positioning.max_pain
    assert composed.expected_move == composed.nearest_expiry.positioning.expected_move
    assert any("recalculated" in observation for observation in composed.observations)
    assert [execution.engine_name for execution in composed.engine_executions] == [
        "pcr",
        "max_pain",
        "expected_move",
    ]
    assert all(execution.output_hash for execution in composed.engine_executions)


def test_fno_risk_gate_blocks_stale_and_thin_chain():
    source = _demo_analytics("NIFTY", "2026-09-26")
    stale = source.model_copy(
        update={"freshness_ms": 60_000, "freshness_status": FreshnessStatus.STALE}
    )

    result = evaluate_fno_risk(stale, min_total_open_interest=99_000_000)

    assert result.status == "BLOCKED"
    assert result.actionable is False
    assert "freshness" in result.rules
    assert "open_interest" in result.rules


def test_fno_quote_rejects_invalid_bid_ask():
    with pytest.raises(ValueError, match="bid cannot exceed ask"):
        FNOQuoteDTO(ltp=100, bid=101, ask=99)


def test_fno_v2_analytics_contracts_capture_futures_and_volatility_structure():
    futures = FNOFuturesAnalyticsDTO(
        spot=24840,
        futures_price=24910,
        basis=70,
        basis_percent=0.28,
        open_interest=2100000,
        open_interest_change=180000,
        price_change_percent=0.84,
        buildup="LONG_BUILDUP",
    )
    skew = FNOIVSkewDTO(
        put_25_delta_iv=15.4,
        call_25_delta_iv=13.9,
        put_skew=1.2,
        call_skew=-0.3,
        risk_reversal_25d=-1.5,
        butterfly_25d=0.8,
    )
    term_structure = [
        FNOTermStructurePointDTO(expiry="2026-09-26", days_to_expiry=10, atm_iv=14.2),
        FNOTermStructurePointDTO(expiry="2026-10-29", days_to_expiry=43, atm_iv=15.1),
    ]

    assert futures.buildup == "LONG_BUILDUP"
    assert skew.risk_reversal_25d == -1.5
    assert term_structure[1].atm_iv > term_structure[0].atm_iv


def test_futures_buildup_classifier_is_deterministic():
    assert classify_futures_buildup(price_change_percent=1.2, open_interest_change=100) == "LONG_BUILDUP"
    assert classify_futures_buildup(price_change_percent=-1.2, open_interest_change=100) == "SHORT_BUILDUP"
    assert classify_futures_buildup(price_change_percent=1.2, open_interest_change=-100) == "SHORT_COVERING"
    assert classify_futures_buildup(price_change_percent=-1.2, open_interest_change=-100) == "LONG_UNWINDING"
    assert classify_futures_buildup(price_change_percent=0, open_interest_change=0) == "NEUTRAL"


def test_unusual_activity_returns_evidence_without_claiming_intent():
    evidence = detect_unusual_activity(
        volume=250000,
        average_volume=100000,
        open_interest_change_percent=31,
        implied_volatility_change=2.8,
    )
    assert evidence == ["UNUSUAL_VOLUME", "UNUSUAL_OI_CHANGE", "IV_SPIKE"]


def test_fno_unusual_activity_and_oi_migration_contracts():
    activity = FNOUnusualActivityDTO(
        symbol="NIFTY",
        strike=25000,
        option_type="CE",
        evidence=["UNUSUAL_VOLUME", "IV_SPIKE"],
        volume_multiple=2.5,
        open_interest_change_percent=31,
        implied_volatility_change=2.8,
    )
    migration = FNOOIMigrationDTO(
        symbol="NIFTY",
        option_type="PE",
        previous_strike=24000,
        current_strike=24200,
        direction="UP",
        observation="Put open interest concentration migrated upward.",
    )
    assert activity.evidence[0] == "UNUSUAL_VOLUME"
    assert migration.current_strike > migration.previous_strike


def test_demo_fno_endpoints_never_claim_live_data(monkeypatch):
    """T-176: the fixed example F&O values were served as LIVE; over HTTP they are UNAVAILABLE and labelled DEMO,
    and the risk gate blocks them on freshness. Pinned outside market hours (inside them the endpoint is 503)."""
    from fastapi.testclient import TestClient
    from src.services import market_state_service
    monkeypatch.setattr(market_state_service, "demo_data_allowed", lambda now=None: (True, "outside market hours (test)"))

    from src.app_factory import create_app
    client = TestClient(create_app())
    body = client.get("/fno/analytics").json()
    assert body["freshness_status"] == "UNAVAILABLE" and body["observations"][0].startswith("DEMO")
    gate = client.get("/fno/risk-gate").json()
    assert any("FRESHNESS" in str(flag).upper() for flag in gate.get("flags", gate.get("risk_flags", [])))
