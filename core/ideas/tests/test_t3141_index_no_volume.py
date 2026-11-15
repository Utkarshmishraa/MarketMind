"""T-3141: an index trades no volume, so ideas read it with volume 0 from every source (bar_source.without_index_volume).

Old behaviour: the collector's /bars serves an index with its future's volume (T-3002), and bar_source passed it through,
so market_now labelled NIFTY's average "VWAP" on engine bars and "session average" on Kite bars, and confirmation read a
VWAP side and a relative volume on engine bars only: the same index differed by source. Fakes only, fixed times, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from backtest.sandbox import ports as sandbox_ports
from ideas import bar_source
from ideas.bar_source import EngineBars, read_candles
from ideas.candles import IST, NO_TRADED_VOLUME, Candle
from ideas.ideas import confirmation, market_now
from shared.contracts.ideas_params import load_params
from ideas.ideas.bar_reads import to_bars
from ideas.ideas.index_targets import index_tokens

UTC = timezone.utc
NIFTY, BANKNIFTY, STOCK = 256265, 260105, 738561
DAY = (2026, 11, 6)
OPEN = datetime(*DAY, 9, 15, tzinfo=IST)


def minutes(n: int, volume: int, interval: str = "1m", step: int = 1) -> list[Candle]:
    out = []
    for i in range(n):
        o = (OPEN + timedelta(minutes=i * step)).astimezone(UTC)
        out.append(Candle(o, o + timedelta(minutes=step), 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, volume, True, interval))
    return out


def body(token: int, bars: list[Candle], through: datetime, label: str | None) -> dict:
    out = {"token": token, "tf": "1m", "covers_from": bars[0].open_time.isoformat(), "complete_through": through.isoformat(),
           "bars": [{"ts_open": b.open_time.isoformat(), "o": b.open, "h": b.high, "l": b.low, "c": b.close, "v": b.volume}
                    for b in bars]}
    if label:
        out["volume_source"] = label
    return out


class Response:
    status_code = 200

    def __init__(self, payload) -> None:
        self.payload = payload

    def json(self):
        return self.payload


class Client:
    def __init__(self, payload) -> None:
        self.payload = payload

    async def get(self, url, params=None, timeout=None):
        return Response(self.payload)


def engine_read(token: int, volume: int, n: int = 60, interval: str = "1m", label: str | None = None) -> list[Candle]:
    """``token``'s bars through the engine path: the collector's body, with or without its T-3002 label."""
    through = OPEN + timedelta(minutes=n)

    async def no_history(*_args):
        raise AssertionError("the engine answers this window")
    return asyncio.run(read_candles(token, interval, OPEN.astimezone(UTC), through.astimezone(UTC), history=no_history,
                                    engine=EngineBars(base="http://engine.test"),
                                    client=Client(body(token, minutes(n, volume), through, label)),
                                    mode=bar_source.ENGINE))


def history_read(token: int, volume: int, n: int = 60) -> list[Candle]:
    async def history(*_args):
        return minutes(n, volume)
    through = OPEN + timedelta(minutes=n)
    return asyncio.run(read_candles(token, "1m", OPEN.astimezone(UTC), through.astimezone(UTC), history=history,
                                    mode=bar_source.KITE_HISTORY, engine=EngineBars(base="http://engine.test")))


@pytest.mark.parametrize("token", [NIFTY, BANKNIFTY])
@pytest.mark.parametrize("label", ["INDEX_FUTURE", None])   # a collector not yet deployed with T-3002 sends no label
def test_engine_bars_of_an_index_reach_ideas_with_no_volume_labelled(token, label):
    out = engine_read(token, volume=5000, label=label)
    assert len(out) == 60 and {c.volume for c in out} == {0} and {c.volume_source for c in out} == {NO_TRADED_VOLUME}


def test_the_resampled_engine_bars_of_an_index_have_no_volume_either():
    out = engine_read(NIFTY, volume=5000, interval="5m")
    assert out and {c.volume for c in out} == {0}


def test_a_stock_keeps_its_traded_volume():
    out = engine_read(STOCK, volume=5000)
    assert {c.volume for c in out} == {5000} and {c.volume_source for c in out} == {""}
    assert {c.volume for c in history_read(STOCK, 700)} == {700}


def test_any_history_answer_of_an_index_follows_the_same_rule():
    assert {c.volume for c in history_read(NIFTY, 123)} == {0}


def test_every_configured_index_is_covered_enabled_or_not():
    assert {NIFTY, BANKNIFTY, 257801, 288009, 265} <= index_tokens()
    assert STOCK not in index_tokens()


@pytest.mark.parametrize("source", [lambda: engine_read(NIFTY, 5000), lambda: history_read(NIFTY, 0)])
def test_market_now_says_session_average_from_either_source(source):
    cfg = market_now.settings(load_params())
    snap = market_now.snapshot(to_bars(source()), OPEN + timedelta(minutes=60), cfg)
    assert snap["known"] and snap["average_basis"] == "session average"   # old code: "VWAP" on the engine's bars
    expected = sum((b.high + b.low + b.close) / 3 for b in to_bars(source())) / 60
    assert snap["average"] == round(expected, 2)


@pytest.mark.parametrize("source", [lambda: engine_read(NIFTY, 5000), lambda: history_read(NIFTY, 0)])
def test_confirmation_reads_no_vwap_and_no_relative_volume_for_an_index_from_either_source(source):
    cfg = confirmation.settings()
    at = OPEN + timedelta(minutes=60)
    bars = confirmation.merge_bars([], to_bars(source()), at, cfg["bar_minutes"], cfg["history_bars"])
    block = confirmation.build(confirmation.Inputs(direction=1, at=at, bars=bars, prev=None, kind="OPTION"), cfg)
    readings = block["groups"]["direction"]["indicators"]
    assert readings["vwap_side"]["state"] == confirmation.NO_DATA   # old code: an "ok" reading on the future's volume
    assert readings["relative_volume"]["state"] == confirmation.NO_DATA
    assert any(m.startswith("Direction: VWAP") for m in block["missing"])   # named, never judged on a volume it lacks


def test_a_test_a_day_replay_of_a_recorded_index_day_reads_no_volume(monkeypatch):
    """The recorded index day holds the future's volume (collector store, T-3002); the sandbox port follows the rule."""
    recorded = minutes(30, 5000)

    class Recorded:
        session = OPEN.date()

        def minute(self, _name):
            return recorded

    now = OPEN + timedelta(minutes=30)
    monkeypatch.setattr(sandbox_ports.clk, "now", lambda *_a, **_k: now.astimezone(UTC))
    port = sandbox_ports.ReplayBars(Recorded(), {NIFTY: "NIFTY 50", STOCK: "RELIANCE"})
    start = OPEN.astimezone(UTC)
    assert {c.volume for c in asyncio.run(port.candles(NIFTY, "5m", start, now.astimezone(UTC)))} == {0}
    assert {c.volume for c in asyncio.run(port.candles(STOCK, "5m", start, now.astimezone(UTC)))} == {25000}
