import asyncio
import json
from datetime import date, datetime, timedelta

import httpx
import pytest

from signal_engine.bars import IST, aggregate
from signal_engine.warmup import (HistoricalFetchError, RateLimiter, fetch_today_minutes, load_minute_history,
                                  parse_kite_ts)


def candles(day, n=375, base=100):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    out = []
    for i in range(n):
        ts = (t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530")      # Kite's own format
        out.append([ts, base + i, base + i + 2, base + i - 1, base + i + 1, 10 * (i + 1)])
    return out


def write_history(path, days, n=375):
    cs = []
    for d in days:
        cs += candles(d, n)
    path.write_text(json.dumps({"symbol": "NIFTY 50", "kind": "INDEX", "instrument_token": 256265,
                                "interval": "minute", "candles": cs}))


def test_parse_kite_ts_variants():
    want = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
    for v in ("2026-10-01T09:15:00+0530", "2026-10-01T09:15:00+05:30", "2026-10-01 09:15:00",
              want.timestamp(), "2026-10-01T03:45:00+00:00"):
        assert parse_kite_ts(v) == want


def test_load_history_excludes_today_caps_sessions_and_buckets_like_kite(tmp_path):
    f = tmp_path / "NIFTY_50.json"
    # pre-CAS sessions (before 3 Aug 2026): 375 continuous minutes
    write_history(f, [date(2026, 7, 27), date(2026, 7, 28), date(2026, 7, 29), date(2026, 7, 30)])
    bars = load_minute_history(f, upto=date(2026, 7, 30))
    assert len(bars) == 3 * 375 and bars[0].symbol == "NIFTY 50" and bars[0].source == "HIST"
    assert max(b.ts_open for b in bars).date() == date(2026, 7, 29)
    assert len(load_minute_history(f, upto=date(2026, 7, 30), max_sessions=1)) == 375
    one_day = [b for b in bars if b.ts_open.date() == date(2026, 7, 27)]
    five, fifteen, sixty = (aggregate(one_day, tf) for tf in ("5m", "15m", "60m"))
    assert (len(five), len(fifteen), len(sixty)) == (75, 25, 7)
    assert [b.ts_open.strftime("%H:%M") for b in sixty][-2:] == ["14:15", "15:15"]
    assert sixty[0].o == 100 and sixty[0].c == 160 and sixty[0].v == 18300
    assert all(b.source == "HIST" for b in sixty)


def test_cas_era_history_drops_auction_minutes_and_reports_the_raw_last_bar(tmp_path):
    # T-360: since 3 Aug 2026 the continuous session ends at 15:15; a file holding minutes to 15:29 keeps 360 per day
    # for the engine, while ``observe`` reports the RAW last minute (15:29) so the schedule check can see it.
    f = tmp_path / "X.json"
    write_history(f, [date(2026, 10, 1), date(2026, 10, 5)])
    seen = {}
    bars = load_minute_history(f, upto=date(2026, 10, 6), observe=seen)
    assert len(bars) == 2 * 360 and max(b.ts_open for b in bars).strftime("%H:%M") == "15:14"
    assert seen == {"date": date(2026, 10, 5), "last_bar_open": datetime(2026, 1, 1, 15, 29).time(), "bars": 375}


def test_load_history_ignores_garbage_and_missing_files(tmp_path):
    assert load_minute_history(tmp_path / "nope.json", date(2026, 10, 6)) == []
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert load_minute_history(bad, date(2026, 10, 6)) == []
    odd = tmp_path / "odd.json"
    odd.write_text(json.dumps({"symbol": "Z", "candles": [["x", 1, 2, 3, 4, 5], ["2026-10-01T08:00:00+0530", 1, 1, 1, 1, 1],
                                                           ["2026-10-01T09:15:00+0530", 1, 2, 0.5, 1.5, 7]]}))
    (b,) = load_minute_history(odd, date(2026, 10, 6))                           # bad ts and pre-open candle dropped
    assert b.symbol == "Z" and b.v == 7


def mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_fetch_today_minutes_builds_the_request_and_parses_candles():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["ver"] = request.headers.get("x-kite-version")
        return httpx.Response(200, json={"status": "success", "data": {"candles": candles(date(2026, 10, 6), 3)}})

    async def go():
        async with mock_client(handler) as c:
            return await fetch_today_minutes(c, "https://api.kite.trade", "token k:secret", 256265, "NIFTY 50",
                                             datetime(2026, 10, 6, 9, 15, tzinfo=IST),
                                             datetime(2026, 10, 6, 9, 18, tzinfo=IST), RateLimiter(1000))

    bars = asyncio.run(go())
    assert [b.ts_open.minute for b in bars] == [15, 16, 17] and all(b.source == "HIST" for b in bars)
    assert "/instruments/historical/256265/minute" in seen["url"]
    assert "from=2026-10-06+09%3A15%3A00" in seen["url"] or "from=2026-10-06%2009%3A15%3A00" in seen["url"]
    assert seen["auth"] == "token k:secret" and seen["ver"] == "3"


@pytest.mark.parametrize("status", [403, 429, 500])
def test_fetch_errors_carry_the_status_and_no_secret(status):
    async def go():
        async with mock_client(lambda r: httpx.Response(status, text="denied token k:secret")) as c:
            await fetch_today_minutes(c, "https://x", "token k:secret", 1, "A", datetime(2026, 10, 6, 9, 15, tzinfo=IST),
                                      datetime(2026, 10, 6, 9, 20, tzinfo=IST), None)

    with pytest.raises(HistoricalFetchError) as ei:
        asyncio.run(go())
    assert ei.value.status == status and "secret" not in str(ei.value)


def test_transport_error_and_malformed_body_raise_historical_fetch_error():
    def boom(request):
        raise httpx.ConnectError("no route", request=request)

    async def go(handler):
        async with mock_client(handler) as c:
            await fetch_today_minutes(c, "https://x", "a", 1, "A", datetime(2026, 10, 6, 9, 15, tzinfo=IST),
                                      datetime(2026, 10, 6, 9, 20, tzinfo=IST), None)

    for h in (boom, lambda r: httpx.Response(200, json={"oops": 1})):
        with pytest.raises(HistoricalFetchError):
            asyncio.run(go(h))


def test_rate_limiter_spaces_calls():
    now = [0.0]
    slept = []

    async def sleep(s):
        slept.append(round(s, 6))
        now[0] += s

    lim = RateLimiter(2.5, clock=lambda: now[0], sleep=sleep)

    async def go():
        for _ in range(4):
            await lim.acquire()

    asyncio.run(go())
    assert slept == [0.4, 0.4, 0.4] and lim.calls == 4
