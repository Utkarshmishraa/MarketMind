"""T-3186: the backtest and replay day stores take Kite's corrected close by themselves, once, before the pre-open.

SIMULATED market-data (httpx.MockTransport), a fixed clock, the real session calendar. Old behaviour: no such job; 6 Nov 2026
held 3,261 for M&M in backtest/day and universe/day until a later chain."""
from __future__ import annotations

import asyncio
import gzip
import json
from datetime import datetime

import httpx

import shared.session
from backtest.tools import day_close_reread as job

IST = shared.session.IST
LOGIN = datetime(2026, 11, 8, 13, 10, tzinfo=IST)
LIVE = datetime(2026, 11, 8, 18, 30, tzinfo=IST)
CONFIG = {"data": {"cache_dir": "backtest"}}


def row(day: str, close: float, open_: float = 3200.0) -> list:
    return [f"{day}T00:00:00+0530", open_, 3290.0, 3190.0, close, 100]


def _seed(root, symbol="ACC", stored=None):
    stored = stored or [row("2026-11-05", 3250.0), row("2026-11-06", 3261.0)]
    part = root / "backtest" / "day" / symbol
    part.mkdir(parents=True)
    with gzip.open(part / "2026.json.gz", "wt", encoding="utf-8") as handle:
        json.dump({"year": 2026, "candles": stored}, handle)
    (part / "meta.json").write_text(json.dumps({"to": "2026-11-06T09:15:00+05:30"}), encoding="utf-8")
    uni = root / "universe" / "day"
    uni.mkdir(parents=True, exist_ok=True)
    (uni / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "candles": stored}), encoding="utf-8")
    return part, uni / f"{symbol}.json"


def _client(candles, *, status=200, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if "/historical/" not in request.url.path:
            return httpx.Response(200, json={"rows": [], "instruments": [
                {"tradingsymbol": "ACC", "segment": "NSE", "instrument_token": 1, "exchange": "NSE"}]})
        if seen is not None:
            seen.append(dict(request.url.params))
        if status != 200:
            return httpx.Response(status, json={"detail": {"code": "TOKEN_EXPIRED"}})
        return httpx.Response(200, json={"provider": "KITE", "candles": candles})
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _run(tmp_path, factory, now=LOGIN, monkeypatch=None):
    if monkeypatch is not None:
        async def fake_instruments(_client, _exchange):
            return [{"tradingsymbol": "ACC", "segment": "NSE", "instrument_token": 1}]
        monkeypatch.setattr(job, "instruments", fake_instruments)
    return asyncio.run(job.run(tmp_path, CONFIG, now=lambda: now, client_factory=factory))


def _partition_rows(part):
    with gzip.open(part / "2026.json.gz", "rt", encoding="utf-8") as handle:
        return json.load(handle)["candles"]


def test_both_stores_take_the_corrected_close_and_the_coverage_stays(tmp_path, monkeypatch):
    part, uni = _seed(tmp_path)
    meta = json.loads((part / "meta.json").read_text(encoding="utf-8"))
    seen: list = []
    code, out = _run(tmp_path, _client([row("2026-11-05", 3250.0), row("2026-11-06", 3287.2)], seen=seen),
                     monkeypatch=monkeypatch)
    assert code == 0 and out["state"] == "COMPLETE" and out["closes_moved"] == 2
    assert seen[0]["close_reread"] == "true" and len(seen) == 1
    assert [r[4] for r in _partition_rows(part)] == [3250.0, 3287.2]
    assert [r[4] for r in json.loads(uni.read_text(encoding="utf-8"))["candles"]] == [3250.0, 3287.2]
    assert json.loads((part / "meta.json").read_text(encoding="utf-8")) == meta      # the night fetch still re-reads the session


def test_a_finished_session_reads_nothing_again(tmp_path, monkeypatch):
    _seed(tmp_path)
    factory = _client([row("2026-11-06", 3287.2)])
    assert _run(tmp_path, factory, monkeypatch=monkeypatch)[0] == 0
    seen: list = []
    code, _ = _run(tmp_path, _client([row("2026-11-06", 1.0)], seen=seen), monkeypatch=monkeypatch)
    assert code == 0 and seen == []


def test_no_login_writes_nothing_and_asks_to_be_tried_again(tmp_path, monkeypatch):
    part, _ = _seed(tmp_path)
    code, _ = _run(tmp_path, _client([], status=401), monkeypatch=monkeypatch)
    assert code == job.NO_LOGIN
    assert [r[4] for r in _partition_rows(part)] == [3250.0, 3261.0]


def test_a_readjusted_name_is_left_whole_for_the_night_fetch(tmp_path, monkeypatch):
    part, _ = _seed(tmp_path)
    split = [row("2026-11-05", 1625.0, open_=1600.0), row("2026-11-06", 1643.6, open_=1600.0)]
    code, out = _run(tmp_path, _client(split), monkeypatch=monkeypatch)
    assert code == 0 and out["readjusted"] == ["ACC"]
    assert [r[4] for r in _partition_rows(part)] == [3250.0, 3261.0]


def test_a_missing_next_session_is_added_but_a_hole_is_not_bridged(tmp_path, monkeypatch):
    part, _ = _seed(tmp_path, stored=[row("2026-11-05", 3250.0)])
    code, _ = _run(tmp_path, _client([row("2026-11-05", 3250.0), row("2026-11-06", 3287.2)]), monkeypatch=monkeypatch)
    assert code == 0 and [r[4] for r in _partition_rows(part)] == [3250.0, 3287.2]
    assert job.mergeable([row("2026-11-03", 1.0)], [row("2026-11-06", 2.0)]) == []


def test_outside_the_window_it_reads_nothing(tmp_path, monkeypatch):
    _seed(tmp_path)
    seen: list = []
    code, out = _run(tmp_path, _client([row("2026-11-06", 1.0)], seen=seen), now=LIVE, monkeypatch=monkeypatch)
    assert code == 0 and out["status"] == "OUTSIDE_WINDOW" and seen == []
