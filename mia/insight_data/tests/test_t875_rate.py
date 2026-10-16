"""T-875 (industry-standard audit 16 Oct 2026): Insight's implied volatility used a hard-coded 6.5 % risk-free rate while
the Orchestrator used config/market_rates.yaml (RBI 91-day T-bill, 5.2 % on 9 Sep 2026); both now read the one rate."""
import market_rates
from insight_data import options


def test_t875_insight_uses_the_shared_dated_rate():
    assert options.RISK_FREE_RATE == market_rates.risk_free_rate()
    assert options.RISK_FREE_RATE != 0.065                      # old code: the hard-coded literal
