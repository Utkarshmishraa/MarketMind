"""T-364 (decision D-002; audit A-001, A-014, C-002, H-005): an index has no traded volume, so its VWAP is UNAVAILABLE
(None), never a substitute value, and every rule that used it treats it explicitly. Fixture h3 re-creates
docs/audit/2026-10/tools/H/h3_index_vwap_vacuous.py (NIFTY falling from 25,400 to 25,197 while above PDH 25,000)."""
from __future__ import annotations

from datetime import datetime, timedelta

from orchestrator.contracts import MarketRegime
from orchestrator.direction import DirectionBias, determine_direction
from orchestrator.ideas import staged
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.regime import RegimeEvidence

STAGED = dict(load_params()["staged"])
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)


def context(symbol: str, high: float, low: float, atr: float) -> DailyContext:
    return DailyContext(symbol, D.date() - timedelta(days=1), low, high, low, high, 1e6, high, high, high, high, 50,
                        atr, 0, 1.0, 1e6, 100.0, high, high, high, low, low, low, high, 0.0, 300)


def h3_bars(volume: float) -> list[Bar]:
    """Opens above PDH 25,000 and falls steadily from 25,400 to 25,197 over 40 minutes."""
    out = []
    for m in range(60):
        price = 25400 - min(m, 40) * (203 / 40)
        out.append(Bar(D + timedelta(minutes=m), price + 1, price + 2, price - 2, price, volume))
    return out


def test_index_watch_states_vwap_unavailable_and_never_prints_the_close_as_vwap():
    setup = staged.find_watch("NIFTY 50", context("NIFTY 50", 25000, 24800, 180), h3_bars(0), "CE", STAGED)
    assert setup is not None                     # interim rule: the VWAP condition is not applied to an index
    text = " · ".join(setup.reasons)
    assert "VWAP: not available for the index" in text
    assert "session VWAP" not in text and f"{setup.spot_at_watch:,.2f}" not in text.split("since")[-1]


def test_index_never_uses_volume_even_if_a_source_reports_some():
    setup = staged.find_watch("NIFTY 50", context("NIFTY 50", 25000, 24800, 180), h3_bars(1000), "CE", STAGED)
    assert setup is not None and not any("session VWAP" in r for r in setup.reasons)
    assert any("VWAP: not available for the index" in r for r in setup.reasons)


def test_stock_without_volume_fails_the_vwap_condition_closed():
    # A stock whose bars carry no volume has no VWAP: the require_vwap_side filter must not pass (old code: close).
    bars = [Bar(D + timedelta(minutes=m), 101.5, 101.6, 101.4, 101.5, 0) for m in range(60)]
    assert STAGED["require_vwap_side"] is True
    assert staged.find_watch("XYZ", context("XYZ", 101.0, 97.0, 2.0), bars, "CE", STAGED) is None


def test_stock_with_volume_keeps_the_vwap_condition_and_value():
    bars = [Bar(D + timedelta(minutes=m), 101.5, 101.6, 101.4, 101.5, 1000) for m in range(60)]
    setup = staged.find_watch("XYZ", context("XYZ", 101.0, 97.0, 2.0), bars, "CE", STAGED)
    assert setup is not None and "above session VWAP 101.50" in setup.reasons


def test_breakout_at_never_passes_without_volume():
    bars = [Bar(D + timedelta(minutes=m), 101.5 + m * 0.01, 101.6 + m * 0.01, 101.4, 101.5 + m * 0.01, 0)
            for m in range(90)]
    assert staged.find_breakout_at(context("XYZ", 101.0, 97.0, 2.0), bars, "CE", STAGED) is None


def regime(alignment="BULLISH") -> RegimeEvidence:
    return RegimeEvidence(timestamp=D, regime=MarketRegime.TRENDING_BULLISH, confidence="STRONG", trend_score=4,
                          volatility_category="NORMAL", ema_alignment=alignment, supertrend_signal="BULLISH",
                          price_vs_vwap="UNAVAILABLE", rsi_zone="BULLISH", breadth_signal="BULLISH", reasons=[],
                          conflicts=[])


def test_direction_reports_vwap_unavailable_and_does_not_redistribute_its_weight():
    evidence = determine_direction(regime_evidence=regime(), close=25000.0, vwap=None, ema_20=24900.0,
                                   supertrend_direction=1, rsi=60.0, breadth_signal="BULLISH", provider_agreement=True)
    note = " ".join(evidence.unavailable_factors)
    assert "VWAP: UNAVAILABLE" in note and "not redistributed" in note and "76.5" in note
    assert not any("VWAP" in f for f in evidence.contributing_factors + evidence.opposing_factors)
    assert evidence.bias == DirectionBias.CE_BIAS
    with_vwap = determine_direction(regime_evidence=regime(), close=25000.0, vwap=24950.0, ema_20=24900.0,
                                    supertrend_direction=1, rsi=60.0, breadth_signal="BULLISH",
                                    provider_agreement=True)
    assert with_vwap.unavailable_factors == [] and "Price above VWAP" in with_vwap.contributing_factors


def test_pipeline_never_computes_an_index_vwap_even_from_candles_with_volume(tmp_path, monkeypatch):
    # The shared pipeline harness feeds NIFTY candles WITH volume 1000 (the kind of fixture that hid A-001).
    from orchestrator.tests.test_contract_facts_refresh import _fresh_nifty_store, _pipeline_inputs
    result, _payload, _atm = _pipeline_inputs(tmp_path, _fresh_nifty_store(), monkeypatch)
    technical = result["technical"]
    assert technical["vwap"] is None and technical["vwap_upper_1"] is None
    assert technical["vwap_status"].startswith("UNAVAILABLE")
    assert result["regime"]["price_vs_vwap"] == "UNAVAILABLE"
    assert any("VWAP: UNAVAILABLE" in f for f in result["direction"]["unavailable_factors"])
