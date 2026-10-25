"""T-1928 (live 25 Oct, Sunday: the first chart reads after the 11:36 UTC restart took 1.27-1.28 s, the rest 5-40 ms).

Root cause: the final-tail instant (T-1675) was held in memory only ("the first read after a restart reads the tail
once"), so every restart asked insight_data / Kite again, per symbol and interval, for candles that could not change.
Now a final tail read is kept next to the cache files and a restarted process serves the cache; in session nothing is
kept and every read still reads the tail. Every candle is SIMULATED; no Kite, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import Gateway, _seed
from tests.test_t1675_chart_tail_final import _seed_day

SATURDAY = datetime(2026, 10, 24, 4, 0, tzinfo=timezone.utc)        # Sat 09:30 IST: closed
SUNDAY = datetime(2026, 10, 25, 11, 56, tzinfo=timezone.utc)        # the live slow read's hour
FRIDAY_SESSION = datetime(2026, 10, 23, 10, 5, tzinfo=timezone.utc)  # Fri 15:35 IST: open


def _restart():
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    svc._TAIL_STATE.clear()
    svc._READJUST_CHECKED.clear()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    _restart()
    yield
    _restart()


def _read(base, gateway, now):
    return asyncio.run(svc.chart_history("NIFTY", "5minute", "1D", now=now, client_factory=lambda: gateway, cache_base=base))


def test_a_restart_off_market_does_not_read_a_final_tail_again(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    first = _read(tmp_path, gateway, SATURDAY)
    asked = gateway.calls
    assert asked >= 1
    assert (tmp_path / svc.TAIL_STATE_FILE).exists()
    _restart()                                                    # a new server process
    again = _read(tmp_path, gateway, SUNDAY)
    assert gateway.calls == asked, "a restarted server asked for a final tail again (old code: once per restart)"
    assert again["candles"] == first["candles"] and again["source"] == "cache" and not again["partial"]


def test_in_session_nothing_is_kept_and_a_restart_reads_the_tail(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    _read(tmp_path, gateway, FRIDAY_SESSION)
    asked = gateway.calls
    assert not (tmp_path / svc.TAIL_STATE_FILE).exists()
    _restart()
    _read(tmp_path, gateway, FRIDAY_SESSION)
    assert gateway.calls > asked


def test_a_torn_state_file_is_ignored(tmp_path):
    (tmp_path / svc.TAIL_STATE_FILE).write_text("{not json", encoding="utf-8")
    assert svc.kept_tail_at(str(tmp_path), "NIFTY", "5minute") is None
    svc.keep_tail_state(str(tmp_path), "NIFTY", "5minute", tail_at=SATURDAY.isoformat())
    svc._TAIL_STATE.clear()
    assert svc.kept_tail_at(str(tmp_path), "NIFTY", "5minute") == SATURDAY
