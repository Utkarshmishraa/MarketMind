"""T-1176 one candle owner: the Orchestrator reads intraday bars through ONE path (orchestrator.bar_source).

Engine 1m bars (resampled) when the engine holds the token and covers the window, else the insight_data history
endpoint with its typed failures unchanged; the NIFTY pipeline asks only for bars after its last closed one.
Fakes only: no engine, no Insight, never Kite.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from orchestrator import bar_source
from orchestrator.bar_source import EngineBars, read_candles, resample
from orchestrator.candles import IST, Candle, CandleManager, KiteHistoryError

UTC = timezone.utc
DAY = (2026, 10, 20)


def ist(hh: int, mm: int) -> datetime:
    return datetime(*DAY, hh, mm, tzinfo=IST)


def one_min(start: datetime, n: int, price: float = 100.0) -> list[Candle]:
    out = []
    for i in range(n):
        o = start.astimezone(UTC) + timedelta(minutes=i)
        out.append(Candle(o, o + timedelta(minutes=1), price + i, price + i + 1, price + i - 1, price + i + 0.5, 10,
                          True, "1m"))
    return out


def engine_body(bars: list[Candle], covers_from: datetime | None, through: datetime) -> dict:
    return {"token": 256265, "tf": "1m", "covers_from": covers_from.isoformat() if covers_from else None,
            "complete_through": through.isoformat(),
            "bars": [{"ts_open": b.open_time.isoformat(), "o": b.open, "h": b.high, "l": b.low, "c": b.close,
                      "v": b.volume} for b in bars]}


class FakeResponse:
    def __init__(self, status: int, body) -> None:
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeEngineClient:
    def __init__(self, *responses) -> None:
        self.responses, self.calls = list(responses), []

    async def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


class FakeHistory:
    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.calls, self.result, self.error = [], result or [], error

    async def __call__(self, token, interval, start, end):
        self.calls.append((token, interval, start, end))
        if self.error is not None:
            raise self.error
        return list(self.result)


def run(coro):
    return asyncio.run(coro)


# ----------------------------------------------------------------------------- resampler

def test_resample_builds_0915_anchored_buckets_and_never_returns_an_open_one():
    bars = one_min(ist(9, 15), 12)                                 # 09:15 .. 09:26 closed
    out = resample(bars, "5m", through=ist(9, 27).astimezone(UTC))
    assert [c.open_time.astimezone(IST).strftime("%H:%M") for c in out] == ["09:15", "09:20"]   # 09:25 still open
    first = out[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (100.0, 105.0, 99.0, 104.5, 50)
    assert all(c.is_closed and c.interval == "5m" for c in out)
    assert resample(bars, "15m", through=ist(9, 27).astimezone(UTC)) == []


def test_resample_builds_a_bucket_from_the_minutes_that_traded_like_kite():
    bars = [b for i, b in enumerate(one_min(ist(9, 15), 5)) if i != 2]   # no trade in 09:17
    out = resample(bars, "5m", through=ist(9, 20).astimezone(UTC))
    assert len(out) == 1 and out[0].volume == 40


# ----------------------------------------------------------------------------- one read: engine first, history second

def test_engine_bars_answer_a_window_the_engine_covers_without_a_history_call():
    now = ist(9, 31).astimezone(UTC) + timedelta(seconds=5)
    client = FakeEngineClient(FakeResponse(200, engine_body(one_min(ist(9, 15), 16), ist(9, 15), ist(9, 31))))
    history, engine = FakeHistory(), EngineBars(base="http://engine.test")
    out = run(read_candles(256265, "5m", ist(9, 20).astimezone(UTC), now, history=history, engine=engine,
                           client=client))
    assert [c.open_time.astimezone(IST).strftime("%H:%M") for c in out] == ["09:20", "09:25"]
    assert history.calls == [] and engine.counters["engine_served"] == 1
    assert client.calls[0][0] == "http://engine.test/bars/256265"


@pytest.mark.parametrize("response, why", [
    (FakeResponse(404, {"error": "UNKNOWN_TOKEN"}), "engine does not hold the token"),
    (FakeResponse(404, {"detail": "Not Found"}), "engine has no /bars route yet"),
    (FakeResponse(503, {"error": "warming"}), "engine not ready"),
    (FakeResponse(200, {"tf": "1m", "bars": "nope"}), "malformed body"),
    (FakeResponse(200, ValueError("not json")), "unreadable body"),
])
def test_anything_but_a_valid_engine_answer_falls_back_to_the_insight_history_endpoint(response, why):
    now = ist(10, 1).astimezone(UTC)
    fallback = one_min(ist(9, 15), 3)
    history = FakeHistory(result=fallback)
    out = run(read_candles(1, "5m", ist(9, 15).astimezone(UTC), now, history=history,
                           engine=EngineBars(base="http://engine.test"), client=FakeEngineClient(response)))
    assert out == fallback and len(history.calls) == 1, why


def test_engine_series_that_does_not_reach_back_or_is_behind_is_not_an_answer():
    now = ist(10, 1).astimezone(UTC)
    late_start = FakeEngineClient(FakeResponse(200, engine_body(one_min(ist(9, 40), 20), ist(9, 40), ist(10, 0))))
    stalled = FakeEngineClient(FakeResponse(200, engine_body(one_min(ist(9, 15), 20), ist(9, 15), ist(9, 35))))
    for client in (late_start, stalled):
        history = FakeHistory()
        run(read_candles(1, "5m", ist(9, 15).astimezone(UTC), now, history=history,
                         engine=EngineBars(base="http://engine.test"), client=client))
        assert len(history.calls) == 1


def test_a_missing_engine_route_is_asked_again_only_after_the_back_off():
    clock = [1000.0]
    engine = EngineBars(base="http://engine.test", clock=lambda: clock[0])
    client = FakeEngineClient(FakeResponse(404, {"detail": "Not Found"}))
    history = FakeHistory()
    for _ in range(3):
        run(read_candles(1, "5m", ist(9, 15).astimezone(UTC), ist(10, 0).astimezone(UTC), history=history,
                         engine=engine, client=client))
    assert len(client.calls) == 1 and len(history.calls) == 3
    clock[0] += bar_source.ENDPOINT_BACKOFF_S + 1
    run(read_candles(1, "5m", ist(9, 15).astimezone(UTC), ist(10, 0).astimezone(UTC), history=history,
                     engine=engine, client=client))
    assert len(client.calls) == 2


def test_day_bars_and_a_disabled_engine_always_use_the_history_endpoint(monkeypatch):
    client = FakeEngineClient(FakeResponse(200, engine_body([], ist(9, 15), ist(10, 0))))
    history = FakeHistory()
    run(read_candles(1, "day", ist(9, 15).astimezone(UTC), ist(10, 0).astimezone(UTC), history=history,
                     engine=EngineBars(base="http://engine.test"), client=client))
    assert client.calls == [] and len(history.calls) == 1
    monkeypatch.setenv(bar_source.ENABLED_ENV, "false")
    assert bar_source.default_engine() is None


def test_history_typed_failures_propagate_unchanged_when_the_engine_cannot_answer():
    for error in (KiteHistoryError("HTTP 429"), PermissionError("Kite rejected the token")):
        with pytest.raises(type(error)):
            run(read_candles(1, "5m", ist(9, 15).astimezone(UTC), ist(10, 0).astimezone(UTC),
                             history=FakeHistory(error=error), engine=EngineBars(base="http://engine.test"),
                             client=FakeEngineClient(FakeResponse(404, {"error": "UNKNOWN_TOKEN"}))))


# ----------------------------------------------------------------------------- ideas service uses the one path

def test_ideas_history_reads_engine_bars_first_then_falls_back_to_insight(monkeypatch):
    from orchestrator.ideas import service as service_module

    kite = AsyncMock(return_value=one_min(ist(9, 15), 5))
    monkeypatch.setattr(service_module, "fetch_zerodha_candles", kite)
    waits = []

    class Limiter:
        async def wait(self, urgent=True, deadline=None):
            waits.append(urgent)

    client = FakeEngineClient(FakeResponse(200, engine_body(one_min(ist(9, 15), 16), ist(9, 15), ist(9, 31))))
    fake = SimpleNamespace(manager=SimpleNamespace(zerodha_credentials=lambda: ("k", "t"), client=client),
                           settings=SimpleNamespace(zerodha_api_base_url="https://kite.invalid"), limiter=Limiter(),
                           engine_bars=EngineBars(base="http://engine.test"), history_calls=defaultdict(int))
    now = ist(9, 31).astimezone(UTC) + timedelta(seconds=5)
    bars = run(service_module.IdeasService._history(fake, 256265, "5m", ist(9, 15).astimezone(UTC), now))
    assert len(bars) == 3 and kite.await_count == 0 and waits == []     # engine answered: no limiter slot, no Kite
    assert sum(fake.history_calls.values()) == 0                         # T-1429: only a history read is counted

    fake.manager.client = FakeEngineClient(FakeResponse(404, {"error": "UNKNOWN_TOKEN"}))
    bars = run(service_module.IdeasService._history(fake, 99, "5m", ist(9, 15).astimezone(UTC), now))
    assert len(bars) == 5 and kite.await_count == 1 and waits == [True]
    assert sum(fake.history_calls.values()) == 1
    assert kite.await_args.kwargs["strict"] is True and kite.await_args.kwargs["instrument_token"] == 99


# ----------------------------------------------------------------------------- NIFTY pipeline asks only for new bars

def test_pipeline_fetches_the_full_window_once_then_only_bars_after_its_last_closed_one():
    from orchestrator import pipeline

    manager = CandleManager()
    first = [Candle(c.open_time, c.open_time + timedelta(minutes=5), c.open, c.high, c.low, c.close, c.volume, True,
                    "5m") for c in one_min(ist(9, 15), 1)]
    fetch = AsyncMock(return_value=first)
    now = ist(9, 21).astimezone(UTC)
    kw = dict(http_client=None)
    with patch("orchestrator.pipeline.fetch_zerodha_candles", fetch):
        run(pipeline.refresh_closed(manager, "5m", 14 * 24 * 60, now, **kw))
        assert fetch.await_args.kwargs["from_dt"] == now - timedelta(days=14)
        assert fetch.await_args.kwargs["strict"] is True

        run(pipeline.refresh_closed(manager, "5m", 14 * 24 * 60, ist(9, 24).astimezone(UTC), **kw))
        assert fetch.await_count == 1                      # 09:20 bar cannot have closed by 09:24: no request

        fetch.return_value = []
        run(pipeline.refresh_closed(manager, "5m", 14 * 24 * 60, ist(9, 26).astimezone(UTC), **kw))
        assert fetch.await_count == 2
        assert fetch.await_args.kwargs["from_dt"] == ist(9, 20).astimezone(UTC)   # only bars after the last one
    assert manager.buffer("5m").count() == 1


def test_pipeline_fails_closed_when_the_incremental_read_fails(tmp_path):
    from orchestrator import pipeline

    manager = CandleManager()
    with patch("orchestrator.pipeline.fetch_zerodha_candles", AsyncMock(side_effect=KiteHistoryError("HTTP 502"))), \
            patch("orchestrator.pipeline.current_kite_credentials", lambda settings: ("k", "t")):
        out = run(pipeline.run_analysis(http_client=None, settings=SimpleNamespace(candle_history_minutes=0,
                                                                                  zerodha_api_base_url="x"),
                                        repo=None, candle_manager=manager, forecast_engine=None, risk_engine=None,
                                        level_tracker=None, provider_agreement=False))
    assert "No 5m candles" in str(out)
