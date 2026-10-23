"""Review 23 Oct 2026: Collector.symbol_live used ws.stale_after_s (10 s), so any minute without a trade made the symbol
look dead and the T-1317 idle-minute completion in bars_read never applied. The per-symbol window is its own config
value (ws.symbol_live_after_s, minutes). SIMULATED ticks only."""
from datetime import datetime, timezone

from signal_engine.config import load_config
from signal_engine.types import Tick

try:
    from .test_collector import make, make_cfg
except ImportError:                                                     # pragma: no cover
    from test_collector import make, make_cfg

UTC = timezone.utc


def _tick(at: float) -> Tick:
    return Tick(11, "AAA", None, datetime.fromtimestamp(at, UTC), 100.0, 1000, 1, 99.0)


def test_a_quiet_minute_keeps_the_symbol_live_until_its_own_window_passes(tmp_path):
    clock = [1_000_000.0]
    c, _, _ = make(tmp_path, cfg=make_cfg(stale_after_s=10.0, symbol_live_after_s=180.0), clock=lambda: clock[0])
    c._live_ticks["AAA"] = _tick(clock[0])
    clock[0] += 70                                                       # a whole idle minute (> the 10 s stale limit)
    assert c.symbol_live("AAA") is True                                  # old: False, so the minute never completed
    clock[0] += 120                                                      # 190 s without a tick: subscription silent
    assert c.symbol_live("AAA") is False
    assert c.symbol_live("BBB") is False                                 # never ticked


def test_the_committed_window_is_minutes_and_wider_than_the_socket_stale_limit():
    ws = load_config().ws
    assert 60 < ws.symbol_live_after_s <= 600 and ws.symbol_live_after_s > ws.stale_after_s
