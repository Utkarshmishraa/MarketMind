"""T-1467: the option-chain snapshot recorder reports a brief Kite outage once per symbol, then its recovery.

Live 23 Oct 12:27-12:31 IST (market-data): ten 'Snapshot X failed: KiteError: Kite request failed: ReadTimeout /
ConnectError' lines, one per symbol per minute, during a Docker host stall (outside the code: the recorder retried
every minute and recovered by itself). Now one warning per symbol when its chain starts failing, the repeats counted,
and one info line per symbol when it records again.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from market_data import snapshots
from market_data.kite import KiteError
from market_data.options import IST
from shared.observability.console_text import text_line


class _Data:
    def __init__(self):
        self.down = True

    async def option_chain(self, symbol, expiry=None, recorded=False):
        if self.down:
            raise KiteError("Kite request failed: ReadTimeout")
        return {"symbol": symbol, "expiry": "2026-10-27", "expiry_list": ["2026-10-27"]}

    async def indices(self):
        return []


class _Store:
    def save_chain(self, minute, item):
        return 1

    def save_indices(self, minute, rows):
        return 0

    def last_recorded(self, day):
        return None

    def record_gaps(self, minutes, reason):
        return len(minutes)


def test_t1467_snapshot_outage_is_one_warning_per_symbol_and_a_recovery(caplog, monkeypatch):
    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY", "BANKNIFTY"))
    monkeypatch.setattr(snapshots, "market_session", lambda now: {"is_market_open": True})
    data = _Data()
    recorder = snapshots.Recorder(data, _Store())
    start = datetime(2026, 10, 23, 12, 25, tzinfo=IST)
    with caplog.at_level(logging.INFO, logger=snapshots.log.name):
        for minute in range(4):   # four failed minutes
            asyncio.run(recorder.record_once(start + timedelta(minutes=minute)))
        data.down = False
        asyncio.run(recorder.record_once(start + timedelta(minutes=4)))
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert sorted(r.getMessage().split()[1] for r in warnings) == ["symbol=BANKNIFTY", "symbol=NIFTY"]   # old: 8
    nifty = next(r for r in warnings if "symbol=NIFTY" in r.getMessage())
    line = text_line({"level": "WARNING", "message": nifty.getMessage(), "fields": {}})
    assert line.startswith("WARN  Option chain snapshot of NIFTY failed: KiteError")   # T-3807: no nested brackets
    assert "Kite request failed: ReadTimeout" in line and "trying again in 60 s" in line
    recovered = [r.getMessage() for r in caplog.records if r.getMessage().startswith("snapshot_failed_recovered")]
    assert len(recovered) == 2 and all("failures=4" in m for m in recovered)
