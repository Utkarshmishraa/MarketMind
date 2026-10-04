import pytest
from orchestrator.option_charts import sample_option_chart, alert_contract, TIMEFRAMES


@pytest.mark.parametrize('side', ['CE', 'PE'])
@pytest.mark.parametrize('timeframe', TIMEFRAMES)
def test_sample_projection(side, timeframe):
    result = sample_option_chart(side, timeframe)
    assert result['mode'] == 'SIMULATED'
    assert result['contract']['option_type'] == side
    assert result['price_axis'] == 'OPTION_PREMIUM'
    assert set(result['ema']) == {'7', '9', '20', '50', '100'}
    assert all(result['ema'].values())
    assert result['rsi'] and result['supertrend'] and result['volume']
    assert bool(result['vwap']) == (timeframe != 'day')
    times = [bar['time'] for bar in result['candles']]
    assert times == sorted(set(times))
    assert result['premium_levels']['option_stop'] < result['premium_levels']['entry']
    assert result['underlying_levels']['entry_trigger'] > 20000
    assert all(value is None or value < 1000 for value in result['premium_levels'].values())
    with pytest.raises(ValueError):
        alert_contract({'analysis': {'trade_setup': result['contract']}})


def test_sample_rejects_unsupported_input():
    with pytest.raises(ValueError):
        sample_option_chart('BANKNIFTY', '5m')
    with pytest.raises(ValueError):
        sample_option_chart('PE', '2m')
