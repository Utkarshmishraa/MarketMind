from datetime import datetime, timedelta, timezone

import pytest

from trade_tracker.lifecycle import PriceObservation
from trade_tracker.storage import TradeRepository
from market_contracts.notify_format import format_message as _format_message
from orchestrator.tests.test_tracker_lifecycle import setup


@pytest.mark.parametrize('kind,spot', [('CE', 25000), ('PE', 24800)])
def test_stock_contract_survives_restart_and_formats_exact_identity(tmp_path, kind, spot):
    now = datetime.now(timezone.utc)
    path = tmp_path / 'tracker.db'
    repo = TradeRepository(path)
    repo.initialize()
    stock = setup(now).model_copy(update={'underlying': 'RELIANCE', 'option_type': kind,
        'provider_symbol': 'NFO:RELIANCE_TEST_' + kind, 'strike': 25000.0})
    repo.accept_setup(stock)
    repo = TradeRepository(path)
    quote = PriceObservation(event_id='target', observed_at=now, instrument_token='123',
        provider_symbol=stock.provider_symbol, underlying='RELIANCE', premium=140,
        spot=spot, quality='VALID', mode='SIMULATED')
    result = repo.observe(stock.trade_id, quote, now)
    assert result['event_type'] == 'TARGET_2_HIT'
    message = _format_message(result)
    assert 'Instrument: RELIANCE' in message
    assert stock.provider_symbol in message
    assert 'Premium stop: 80' in message
    assert 'IST' in message and 'PAPER trade' in message
    with pytest.raises(ValueError, match='event ID'):
        repo.observe(stock.trade_id, quote.model_copy(update={'premium': 150}), now)


def test_wrong_underlying_is_rejected_even_after_terminal_state(tmp_path):
    now = datetime.now(timezone.utc)
    repo = TradeRepository(tmp_path / 'tracker.db')
    repo.initialize()
    repo.accept_setup(setup(now))
    quote = PriceObservation(event_id='wrong', observed_at=now, instrument_token='123',
        provider_symbol='verified-contract', underlying='BANKNIFTY', premium=100,
        spot=25000, quality='VALID', mode='SIMULATED')
    with pytest.raises(ValueError, match='match'):
        repo.observe('trade1', quote, now)
    assert not repo.pending_notifications()


def test_target_one_memory_survives_degradation_and_restart(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / 'tracker.db'
    repo = TradeRepository(path)
    repo.initialize()
    repo.accept_setup(setup(now))
    quote = PriceObservation(event_id='t1', observed_at=now, instrument_token='123',
        provider_symbol='verified-contract', underlying='NIFTY', premium=120,
        spot=25000, quality='VALID', mode='SIMULATED')
    assert repo.observe('trade1', quote, now)['event_type'] == 'TARGET_1_HIT'
    later = now + timedelta(seconds=1)
    stale = quote.model_copy(update={'event_id': 'stale', 'observed_at': later, 'quality': 'STALE'})
    assert repo.observe('trade1', stale, later)['event_type'] == 'DATA_DEGRADED'
    repo = TradeRepository(path)
    later += timedelta(seconds=1)
    recovered = quote.model_copy(update={'event_id': 'recovered', 'observed_at': later, 'premium': 110})
    assert repo.observe('trade1', recovered, later)['event_type'] == 'TARGET_1_HIT'
