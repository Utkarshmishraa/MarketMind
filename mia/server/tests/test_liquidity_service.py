"""Tests for liquidity_service.compute_liquidity()."""
import pytest
from src.services.liquidity_service import compute_liquidity


def _make_tech(price=500.0, avg_volume_20d=1_000_000, atr=5.0, data_points=300):
    """Build a minimal tech dict matching analyze_ticker output structure."""
    return {
        "price":       {"current": price},
        "indicators":  {"atr": atr},
        "avgVolume20d": avg_volume_20d,
        "dataPoints":  data_points,
    }


class TestComputeLiquidityBasic:
    def test_returns_required_keys(self):
        result = compute_liquidity(_make_tech())
        for key in ("liquidity_score", "tradability_class", "investability_class", "stars", "exit_risk", "adtv_cr"):
            assert key in result, f"Missing key: {key}"

    def test_score_is_bounded(self):
        result = compute_liquidity(_make_tech())
        assert 0 <= result["liquidity_score"] <= 100

    def test_exit_risk_is_bounded(self):
        result = compute_liquidity(_make_tech())
        assert 0 <= result["exit_risk"] <= 100

    def test_stars_is_bounded(self):
        result = compute_liquidity(_make_tech())
        assert 1 <= result["stars"] <= 5

    def test_zero_price_returns_safely(self):
        result = compute_liquidity(_make_tech(price=0))
        assert result["tradability_class"] == "Penny"
        assert 0 <= result["liquidity_score"] <= 100

    def test_zero_volume_returns_safely(self):
        result = compute_liquidity(_make_tech(avg_volume_20d=0))
        assert 0 <= result["liquidity_score"] <= 100

    def test_empty_tech_returns_safely(self):
        result = compute_liquidity({})
        assert 0 <= result["liquidity_score"] <= 100
        assert result["tradability_class"] == "Penny"


class TestTradabilityClassification:
    def test_blue_chip(self):
        # 2M shares/day * ₹1000 = ₹200 Cr ADTV → Blue Chip (≥100 Cr)
        result = compute_liquidity(_make_tech(price=1000.0, avg_volume_20d=2_000_000))
        assert result["tradability_class"] == "Blue Chip"

    def test_mid_cap(self):
        # 500k shares * ₹600 = ₹30 Cr ADTV → Mid Cap (5-100 Cr range)
        result = compute_liquidity(_make_tech(price=600.0, avg_volume_20d=500_000))
        assert result["tradability_class"] == "Mid Cap"

    def test_penny_by_price_and_low_adtv(self):
        # ₹10 price, 10k volume = ₹0.01 Cr ADTV → Penny
        result = compute_liquidity(_make_tech(price=10.0, avg_volume_20d=10_000))
        assert result["tradability_class"] == "Penny"

    def test_penny_by_very_low_adtv_alone(self):
        # ₹100 price but only 2k shares/day = ₹0.02 Cr → unconditional Penny
        result = compute_liquidity(_make_tech(price=100.0, avg_volume_20d=2_000))
        assert result["tradability_class"] == "Penny"


class TestInvestabilityClass:
    def test_institution_grade_for_high_score(self):
        # Very high ADTV + high price + low volatility → Institution Grade (score ≥75)
        result = compute_liquidity(_make_tech(price=1000.0, avg_volume_20d=5_000_000, atr=2.0))
        assert result["investability_class"] == "Institution Grade"
        assert result["stars"] == 5

    def test_high_risk_for_low_score(self):
        # Very low ADTV + low price + high volatility + short history → High Risk
        result = compute_liquidity(_make_tech(price=5.0, avg_volume_20d=5_000, atr=15.0, data_points=30))
        assert result["stars"] <= 2


class TestPennyFlags:
    def test_penny_price_flag(self):
        result = compute_liquidity(_make_tech(price=8.0, avg_volume_20d=50_000))
        assert any("₹" in f or "price" in f.lower() for f in result.get("penny_flags", []))

    def test_no_penny_flags_for_blue_chip(self):
        # High price, very high ADTV, plenty of history → no penny flags
        result = compute_liquidity(_make_tech(price=2000.0, avg_volume_20d=3_000_000, data_points=300))
        assert result.get("penny_flags", []) == []


class TestADTVCr:
    def test_adtv_calculation(self):
        # 10M shares * ₹100 = ₹1,000M = ₹100 Cr
        result = compute_liquidity(_make_tech(price=100.0, avg_volume_20d=10_000_000))
        assert abs(result["adtv_cr"] - 100.0) < 0.01

