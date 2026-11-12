"""T-3166: the selection dataset read its 1-minute bars from universe/minute, a folder the replay data no longer has (the
stored Kite minutes are minute_history/minute, written by backtest.tools.fetch_minute_history), so every minute read
and the breadth universe came back empty. It now reads the minute store; universe/minute is not read at all."""
from __future__ import annotations

import json

from backtest.selection.dataset import MarketCache

ROW = ["2026-11-06T09:15:00+0530", 100.0, 101.0, 99.5, 100.5, 1200]


def _write(path, candles):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": candles}), encoding="utf-8")


def test_minutes_and_the_minute_universe_come_from_the_minute_store(tmp_path):
    _write(tmp_path / "minute_history" / "minute" / "360ONE.json", [ROW])
    _write(tmp_path / "minute_history" / "minute" / "NIFTY_50.json", [ROW])
    _write(tmp_path / "universe" / "minute" / "OLDONLY.json", [ROW])        # the retired folder
    market = MarketCache(tmp_path, {})
    assert market.universe_with("minute") == ["360ONE", "NIFTY 50"]
    assert [b.close for b in market.minutes("360ONE")] == [100.5]
    assert [b.close for b in market.minutes("NIFTY 50")] == [100.5]
    assert market.minutes("OLDONLY") == []


def test_day_universe_is_unchanged(tmp_path):
    _write(tmp_path / "universe" / "day" / "ABB.json", [["2026-11-06T00:00:00+0530", 1, 2, 0.5, 1.5, 10]])
    assert MarketCache(tmp_path, {}).universe_with("day") == ["ABB"]
