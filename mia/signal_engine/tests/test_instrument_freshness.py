"""Synthetic packets and fixed clock; fresh AAA cannot conceal silent BBB."""
from datetime import datetime, timezone

from signal_engine.tests.test_collector import make
from signal_engine.tests.fake_ticker import kite_tick


def drain(c, epoch, token, exchange=None):
    ts = datetime.fromtimestamp(epoch if exchange is None else exchange, timezone.utc)
    c._on_tick([kite_tick(token, ts, 100, volume=1000)])
    c._drain_once(lambda tick: None)


def test_missing_and_stale_symbols_are_independent(tmp_path):
    clock = [1000.0]
    c, _, _ = make(tmp_path, clock=lambda: clock[0])
    drain(c, clock[0], 11)
    stats = c.stats()
    assert stats['instruments']['AAA']['state'] == 'LIVE'
    assert stats['instruments']['BBB']['state'] == 'MISSING'
    drain(c, clock[0], 22)
    clock[0] += 6
    drain(c, clock[0], 11)
    stats = c.stats()
    assert stats['instruments']['AAA']['state'] == 'LIVE'
    assert stats['instruments']['BBB']['state'] == 'STALE'
    assert stats['instruments']['BBB']['receive_age_s'] == 6
    assert stats['symbols']['ticking'] == 1


def test_old_exchange_quotes_are_stale_even_when_received_now(tmp_path):
    clock = [1000.0]
    c, _, _ = make(tmp_path, clock=lambda: clock[0])
    drain(c, clock[0], 11, exchange=990)
    assert c.stats()['instruments']['AAA']['state'] == 'STALE'
    assert c.stats()['instruments']['AAA']['exchange_age_s'] == 10


def test_unknown_and_bad_packets_cannot_refresh_valid_receipt(tmp_path):
    clock = [1000.0]
    c, _, _ = make(tmp_path, clock=lambda: clock[0])
    drain(c, clock[0], 11)
    clock[0] += 6
    c._on_tick([{'instrument_token': 999, 'last_price': 100},
                 {'instrument_token': 11, 'last_price': -10}])
    c._drain_once(lambda tick: None)
    assert c.stats()['last_tick_age_s'] == 6
    assert c.stats()['instruments']['AAA']['state'] == 'STALE'


def test_missing_health_is_degraded_with_affected_instrument(tmp_path):
    from signal_engine import config
    from signal_engine.health import build_health
    raw = config.load_config().as_dict()
    raw['enabled'] = True
    cfg = config.parse_config(raw)
    c, _, _ = make(tmp_path, cfg=cfg, clock=lambda: 1000.0)
    drain(c, 1000.0, 11)
    c._state = 'connected'
    h = build_health(cfg=cfg, packages={p: '1' for p in ('pyarrow','polars','duckdb','numba')},
                     universe_error=None, config_error=None, session_open=True, collector=c.stats(),
                     signals={}, cpu_guard={'ok': True}, warmup={'state': 'done'}, disk={'low': False},
                     clock_skew_s=0, indicator_backend='fixture', store_error=None, gateway={})
    assert h['status'] == 'DEGRADED'
    assert 'BBB' in h['reason']
    assert h['market_data_state'] == 'PARTIAL_DATA'

