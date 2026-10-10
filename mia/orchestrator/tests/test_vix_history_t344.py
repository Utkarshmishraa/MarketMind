"""T-344: India VIX history. Fake Kite (httpx.MockTransport); no network, no credentials."""
from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import httpx

from replay_lab.tools import vix_history as vh

SETTINGS = SimpleNamespace(zerodha_api_key="dummy", zerodha_access_token="dummy", zerodha_api_base_url="https://kite.test")
NSE_ROWS = [{"instrument_token": 264969, "tradingsymbol": "INDIA VIX", "segment": "INDICES"},
            {"instrument_token": 256265, "tradingsymbol": "NIFTY 50", "segment": "INDICES"}]


def day(d, v=15.0):
    return [f"{d}T00:00:00+0530", v, v + 1, v - 1, v, 0]


def fake_factory(candles_by_interval, calls):
    def handler(request):
        if request.url.path.startswith("/api/market/historical/"):
            calls.append(request.url.path)
            interval = request.url.path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"provider": "KITE", "candles": candles_by_interval[interval]})
        if request.url.path == "/api/market/instruments/NSE":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NSE", "instruments": NSE_ROWS})
        return httpx.Response(404)
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(tmp_path, candles, calls):
    return asyncio.run(vh.main(date(2026, 10, 5), date(2026, 10, 6), settings=SETTINGS,
                               client_factory=fake_factory(candles, calls), out=tmp_path))


def test_idempotent_and_never_overwrites(tmp_path):
    calls = []
    candles = {"day": [day("2026-10-05", 15.0), day("2026-10-06", 16.0)],
               "5minute": [["2026-10-06T09:15:00+0530", 16, 16.2, 15.9, 16.1, 0]]}
    first = run(tmp_path, candles, calls)
    assert first["day"]["added"] == 2 and first["5minute"]["added"] == 1
    assert len([c for c in calls if c.endswith("/day")]) == 1          # one daily request
    candles["day"] = [day("2026-10-06", 99.0)]                         # re-run with a different value
    second = run(tmp_path, candles, calls)
    assert second["day"]["added"] == 0 and second["day"]["stored"] == 2
    rows = vh.load_vix("2026-10-05", "2026-10-06", out=tmp_path)
    assert [r["close"] for r in rows] == [15.0, 16.0]                  # stored value kept
    assert rows[0]["ts"].utcoffset().total_seconds() == 19800          # tz-aware IST


def test_bad_values_rejected(tmp_path):
    bars = [day("2026-10-05", 4.0), day("2026-10-06", 100.0), ["2026-10-07T00:00:00+0530", 15, 14, 16, 15, 0],
            ["2026-10-08T00:00:00+0530", None, 1, 1, 1, 0], day("2026-10-09", 18.0)]
    stats = vh.append_bars("day", bars, tmp_path)
    assert stats == {"added": 1, "rejected": 4, "stored": 1}


def test_gap_detection(tmp_path):
    vh.append_bars("day", [day("2026-10-05"), day("2026-10-07")], tmp_path)    # 6 Oct (Tue) missing
    assert vh.find_gaps(tmp_path) == ["2026-10-06"]
    vh.append_bars("day", [day("2026-10-06")], tmp_path)
    assert vh.find_gaps(tmp_path) == []


def test_loader_missing_and_range(tmp_path):
    assert vh.load_vix("2026-10-01", "2026-10-31", out=tmp_path) is None
    vh.append_bars("day", [day("2026-10-05")], tmp_path)
    assert vh.load_vix("2026-11-01", "2026-11-30", out=tmp_path) is None
    assert len(vh.load_vix(date(2026, 10, 1), date(2026, 10, 31), out=tmp_path)) == 1


def test_regime_option():
    assert [vh.vix_regime(v) for v in (12, 16, 25)] == ["LOW", "NORMAL", "HIGH"]
