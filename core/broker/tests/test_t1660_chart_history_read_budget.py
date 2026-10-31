"""T-1660 (owner 24 Oct 2026: "pages still slow"; Dashboard candles/history 0.7-0.85 s live, off-market, Kite logged out).

Root cause: every chart read parsed and normalised the whole display cache file (NIFTY 5minute: 11 MB, ~80 000 rows
since 2022) and wrote all of it back, although the gateway's tail answer was the closed market's last candle again
(~350 ms CPU per read, measured on a copy of the live file). These tests fail on that code: a repeat read re-parsed and
rewrote the file. The budget is the server's per-endpoint p95 in core/config/ui/perf-budget.json (apiP95Ms.server; one
config, no literal here). Every candle is SIMULATED; no Kite, no network."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from src.services import chart_history_service as svc  # noqa: E402

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
SERVER_P95_MS = BUDGET["apiP95Ms"]["server"]
IST = svc.IST
NOW = datetime(2026, 10, 24, 4, 0, tzinfo=timezone.utc)   # Saturday 09:30 IST: the market is closed


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class Gateway:
    """The insight history gateway on a closed market: every window answers with the last session's last candle."""

    def __init__(self, last_row):
        self.last_row, self.calls = last_row, 0

    async def get(self, url, headers=None, params=None):
        self.calls += 1
        return _Resp({"provider": "KITE", "candles": [self.last_row]})

    async def aclose(self):
        pass


def _seed(base: Path, sessions: int = 230) -> list:
    """SIMULATED 5-minute candles for `sessions` weekdays ending Fri 23 Oct 2026 (75 per session) in the cache file."""
    rows, day, made = [], datetime(2026, 10, 23, tzinfo=IST), 0
    while made < sessions:
        if day.weekday() < 5:
            t = day.replace(hour=9, minute=15)
            for i in range(75):
                p = 25000 + (made % 40) + i * 0.5
                rows.append({"time": int(t.timestamp()), "date": t.isoformat(), "open": p, "high": p + 3, "low": p - 3,
                             "close": p + 1, "volume": 0})
                t += timedelta(minutes=5)
            made += 1
        day -= timedelta(days=1)
    rows.sort(key=lambda c: c["time"])
    base.mkdir(parents=True, exist_ok=True)
    svc.cache_path("NIFTY", "5minute", base).write_text(json.dumps(rows), encoding="utf-8")
    last = rows[-1]
    return [datetime.fromtimestamp(last["time"], IST).strftime("%Y-%m-%dT%H:%M:%S+0530"), last["open"], last["high"],
            last["low"], last["close"], last["volume"]]


@pytest.fixture(autouse=True)
def _index_token(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._PARSED.clear()
    yield
    svc._PARSED.clear()


def _read(base, gateway):
    return asyncio.run(svc.chart_history("NIFTY", "5minute", "1D", now=NOW, client_factory=lambda: gateway, cache_base=base))


def test_an_unchanged_closed_market_tail_neither_rewrites_nor_reparses_the_cache(tmp_path, monkeypatch):
    gateway = Gateway(_seed(tmp_path))
    path = svc.cache_path("NIFTY", "5minute", tmp_path)
    first = _read(tmp_path, gateway)
    assert first["count"] == 75 and gateway.calls >= 1
    stamp = path.stat().st_mtime_ns
    parses = []
    real_loads = json.loads
    monkeypatch.setattr(svc.json, "loads", lambda text, *a, **k: parses.append(len(text)) or real_loads(text, *a, **k))
    again = _read(tmp_path, gateway)
    assert again["candles"] == first["candles"] and again["levels"] == first["levels"]
    assert path.stat().st_mtime_ns == stamp, "the unchanged tail rewrote the whole cache file"
    assert not any(n > 1_000_000 for n in parses), "the repeat read parsed the whole cache file again"


def test_a_new_candle_is_merged_and_another_writer_is_seen(tmp_path):
    last = _seed(tmp_path)
    _read(tmp_path, Gateway(last))
    newer = list(last)
    newer[0] = newer[0].replace("T15:25:00", "T15:30:00")
    out = asyncio.run(svc.get_candles("NIFTY", "5minute", NOW - timedelta(days=2), NOW, client_factory=lambda: Gateway(newer),
                                      cache_base=tmp_path))
    assert out["candles"][-1]["date"].endswith("15:30:00+05:30")
    assert json.loads(svc.cache_path("NIFTY", "5minute", tmp_path).read_text())[-1]["date"].endswith("15:30:00+05:30")
    # another writer replaces the file: the next read serves its rows, not the parsed copy
    path = svc.cache_path("NIFTY", "5minute", tmp_path)
    rows = json.loads(path.read_text())[:-10]
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert svc.load_cache("NIFTY", "5minute", tmp_path)[-1]["time"] == rows[-1]["time"]


def test_closed_market_chart_read_answers_inside_the_server_budget(tmp_path):
    gateway = Gateway(_seed(tmp_path, sessions=1070))   # the live NIFTY 5minute file's size: ~80 000 rows
    _read(tmp_path, gateway)                        # the first read after a restart parses the file once
    samples = []
    for _ in range(8):
        t = time.perf_counter()
        _read(tmp_path, gateway)
        samples.append((time.perf_counter() - t) * 1000)
    p95 = sorted(samples)[max(0, round(0.95 * len(samples)) - 1)]
    assert p95 <= SERVER_P95_MS, f"candles/history p95 {p95:.0f} ms > {SERVER_P95_MS} ms: {[round(s) for s in samples]}"
