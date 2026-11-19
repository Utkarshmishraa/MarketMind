"""T-4169 (live 19 Nov 2026, 08:33-09:19): NIFTY 15m closed at 25,220.45 beside the 1m's 25,227.95, and the index day
candles ended one session behind.

Root cause: a tail read made the EVENING of a session (after the F&O close + settle) counted as final, so the cache kept
Kite's same-evening bar (it may still hold the pre-auction close, shared.session.day_close_provisional, T-3186: final from
08:03 next morning) and never asked again until the next session opened. Now such a read is provisional: the first read
after day_close_settled_at asks once more, then the tail is final. Candles SIMULATED, fixed clocks, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import Gateway, _seed
from tests.test_t1675_chart_tail_final import SATURDAY, _read, _seed_day

IST = timezone(timedelta(hours=5, minutes=30))
FRI_EVENING = datetime(2026, 10, 23, 16, 30, tzinfo=IST)   # after the CM post-close end + settle (16:05)
SAT_0730 = datetime(2026, 10, 24, 7, 30, tzinfo=IST)       # before Kite's candle is final (08:03)
SAT_0810 = datetime(2026, 10, 24, 8, 10, tzinfo=IST)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    yield
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()


@pytest.mark.parametrize("interval", ["5minute", "15minute", "day"])
def test_a_read_of_the_evening_is_provisional_until_the_next_morning_settle(interval):
    # the evening read never counts as final, whenever it is looked at before or after the morning settle
    assert not svc.tail_is_final(FRI_EVENING, SATURDAY, interval)
    assert not svc.tail_is_final(FRI_EVENING, SAT_0730, interval)
    assert not svc.tail_is_final(SAT_0730, SATURDAY, interval)
    assert svc.tail_is_final(SAT_0810, SATURDAY, interval)


def test_the_evening_tail_is_read_again_once_after_the_morning_settle(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    _read(tmp_path, gateway, FRI_EVENING)
    asked = gateway.calls
    assert asked >= 1
    _read(tmp_path, gateway, SATURDAY)               # 09:30: the evening's read was provisional, so it asks again
    assert gateway.calls > asked, "the pre-auction bar of the evening was kept as the final one"
    settled = gateway.calls
    for _ in range(3):
        _read(tmp_path, gateway, SATURDAY)           # now the tail is final: nothing is asked
    assert gateway.calls == settled
