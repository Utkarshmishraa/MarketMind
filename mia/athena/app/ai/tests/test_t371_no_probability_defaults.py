import pytest

from src.services.position_intelligence import _technical_checks
from src.services.position_sizing import calculate_position_size


def consensus(strategies):
    return next(c for c in _technical_checks({}, strategies, [], 100) if c['id'] == 'strat_consensus')


def strategy(signal, backtest=None):
    return {'signals': [{'signal': signal}], 'backtest': backtest}


def test_consensus_counts_signals_without_inventing_or_using_win_probabilities():
    measured = [strategy('BUY', {'winRate': 0}), strategy('BUY', {'winRate': 0}),
                strategy('SELL', {'winRate': 100})]
    missing = [strategy('BUY', {}), strategy('BUY', {}), strategy('SELL', {})]
    assert consensus(measured) == consensus(missing)
    assert consensus(measured)['value'] == '2B / 1S'
    assert consensus(measured)['verdict'] == 'bullish'
    assert 'not a probability' in consensus(measured)['note']


@pytest.mark.parametrize('backtest', [None, {}, {'winRate': 'unknown'}])
def test_consensus_does_not_require_backtest_metadata(backtest):
    assert consensus([strategy('BUY', backtest)])['value'] == '1B / 0S'


def test_unknown_or_inactive_signals_are_not_votes():
    result = consensus([strategy('HOLD'), {'signals': []}])
    assert result['verdict'] == 'na'
    assert result['value'] is None


@pytest.mark.parametrize('score', [0, 0.1, 0.5, 1, None])
def test_fixed_risk_size_does_not_use_an_uncalibrated_alert_score(score):
    assert calculate_position_size(100_000, 100, 90, signal_confidence=score,
                                   max_risk_fraction=0.01) == 100


def test_fixed_risk_size_still_uses_stop_distance_and_explicit_budget():
    assert calculate_position_size(100_000, 100, 95, max_risk_fraction=0.01) == 200
    assert calculate_position_size(100_000, 100, 90, max_risk_fraction=0.005) == 50
    assert calculate_position_size(100_000, 100, 100) == 0
