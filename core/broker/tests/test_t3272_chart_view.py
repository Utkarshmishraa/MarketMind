"""T-3272 Charts rebuild (owner 8 Nov 2026): the Charts page's ONE prepared read, GET /zerodha/chart/view.

These fail on the old shape, where the page chained list -> candles -> trade journal -> OI reads and turned a failed
journal read into an empty "no trades": the view returns every part in one answer, prepares each part once and serves
it from memory, shares one build between two reads at once, and names the reason of a failed part. The timing test runs
the real chart_history pipeline on a SIMULATED cache file (no Kite, no network). Every candle and fill is SIMULATED."""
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
from src.services import chart_view as cv  # noqa: E402

BUDGET = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
ROUTE_BUDGET_MS = 300   # owner 8 Nov 2026: the route under 300 ms
FIRST_VIEW_MS = 1000    # owner 8 Nov 2026: the first full view under 1 s


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _candles(symbol, n=5, start=1_762_400_000):
    return [{"time": start + i * 900, "open": 100 + i, "high": 101 + i, "low": 99 + i, "close": 100.5 + i, "volume": 10}
            for i in range(n)]


class History:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    async def __call__(self, symbol, interval, range_key, *, exchange="", before=None, days=None):
        self.calls.append((symbol, exchange, interval, range_key))
        if symbol in self.fail:
            raise svc.KiteHistoryError("Kite login expired", 503)
        rows = _candles(symbol, 40, start=before - 40 * 900) if before else _candles(symbol)
        return {"candles": rows, "indicators": {"ema20": []}, "levels": {}, "is_index": symbol == "NIFTY", "source": "KITE"}


IDEAS = {"ideas": [
    {"idea_id": 1, "symbol": "NIFTY", "kind": "OPTION", "contract": {"tradingsymbol": "NIFTY26N1125600CE"}, "underlying_invalidation": 25400},
    {"idea_id": 2, "symbol": "RELIANCE", "kind": "EQUITY", "entry": 1400, "stop": 1380},
]}
OI_BODY = {"symbol": "NIFTY", "max_pain": 25500}


def fetcher(calls, fail=()):
    async def fetch(url):
        calls.append(url)
        if any(f in url for f in fail):
            raise RuntimeError("answered HTTP 503")
        return OI_BODY if "/api/oi/" in url else IDEAS
    return fetch


def journal_ok():
    return {"status": "AVAILABLE", "captured_at": "2026-11-06T10:00:00+00:00", "last_capture": {"status": "AVAILABLE"},
            "items": [{"symbol": "NIFTY26N1125600CE", "side": "BUY", "quantity": 75, "price": 120.5, "at": "2026-11-06T09:30:00+05:30"},
                      {"symbol": "RELIANCE", "side": "BUY", "quantity": 1, "price": 1401, "at": "2026-11-06T09:31:00+05:30"}]}


def view(history, fetch, clock, store, **kw):
    kw.setdefault("journal", journal_ok)
    return asyncio.run(cv.chart_view("NIFTY26N1125600CE", "15minute", "5D", exchange="NFO", underlying="NIFTY",
                                     history=history, fetch_json=fetch, clock=clock, store=store, **kw))


def test_one_answer_carries_both_panes_the_ideas_on_this_chart_the_fills_and_the_oi():
    history, calls, clock = History(), [], Clock()
    body = view(history, fetcher(calls), clock, cv._Store(), mine=True, oi="NIFTY")
    assert body["chart"]["candles"] and body["underlying"]["status"] == "AVAILABLE" and body["underlying"]["candles"]
    assert [i["idea_id"] for i in body["alerts"]["items"]] == [1]   # the RELIANCE idea is not on this chart
    assert body["journal"]["status"] == "AVAILABLE" and [f["symbol"] for f in body["journal"]["items"]] == ["NIFTY26N1125600CE"]
    assert body["oi"]["status"] == "AVAILABLE" and body["oi"]["body"] == OI_BODY
    assert sorted(c[0] for c in history.calls) == ["NIFTY", "NIFTY26N1125600CE"]


def test_a_one_day_intraday_view_carries_the_sessions_before_it_in_the_same_answer():
    history = History()
    body = asyncio.run(cv.chart_view("NIFTY", "15minute", "1D", history=history, fetch_json=fetcher([]), clock=Clock(),
                                     store=cv._Store(), journal=journal_ok))
    rows = body["chart"]["candles"]
    assert len(rows) == 45 and body["chart"]["range_start"] == 1_762_400_000 and rows[0]["time"] < body["chart"]["range_start"]
    assert [c[3] for c in history.calls] == ["1D", "MAX"] and "indicators" not in body["chart"]
    five = asyncio.run(cv.chart_view("NIFTY", "15minute", "5D", history=History(), fetch_json=fetcher([]), clock=Clock(),
                                     store=cv._Store(), journal=journal_ok))
    assert len(five["chart"]["candles"]) == 5   # a longer range reads no older page


def test_the_public_view_has_no_fills():
    body = view(History(), fetcher([]), Clock(), cv._Store())
    assert body["journal"] is None and body["oi"] is None


def test_a_repeat_read_is_served_from_memory_and_a_stale_part_is_refreshed():
    history, calls, clock, store = History(), [], Clock(), cv._Store()
    view(history, fetcher(calls), clock, store, mine=True)
    first = len(history.calls)
    again = view(history, fetcher(calls), clock, store, mine=True)
    assert len(history.calls) == first and set(again["served"].values()) == {"memory"}
    clock.t += cv.FRESH_SECONDS["chart"] + 0.1
    later = view(history, fetcher(calls), clock, store, mine=True)
    # owner 10 Nov 2026: inside its bar a stale part is served at once and rebuilt behind the read (the same two reads)
    assert len(history.calls) == first + 2 and later["served"]["chart"] == "stale"
    assert later["served"]["alerts"] == "memory"   # the ideas part keeps its own, longer freshness


def test_two_reads_at_once_share_one_build():
    class Slow(History):
        async def __call__(self, *a, **k):
            await asyncio.sleep(0.02)
            return await super().__call__(*a, **k)
    history, store = Slow(), cv._Store()

    async def both():
        args = dict(history=history, fetch_json=fetcher([]), clock=Clock(), store=store, journal=journal_ok)
        return await asyncio.gather(cv.chart_view("NIFTY", "15minute", "5D", **args), cv.chart_view("NIFTY", "15minute", "5D", **args))
    a, b = asyncio.run(both())
    assert len(history.calls) == 1 and {a["served"]["chart"], b["served"]["chart"]} == {"built", "shared"}


@pytest.mark.parametrize("stored, words", [
    ({"status": "NOT_CAPTURED_YET", "items": []}, "no fills captured"),
    ({"status": "UNAVAILABLE", "error_class": "TokenException", "items": []}, "TokenException"),
])
def test_a_journal_that_could_not_be_read_says_why_never_an_empty_no_trades(stored, words):
    body = view(History(), fetcher([]), Clock(), cv._Store(), mine=True, journal=lambda: stored)
    assert body["journal"]["status"] != "AVAILABLE" and words in body["journal"]["reason"]


def test_a_journal_read_that_raises_is_unavailable_with_its_reason():
    def broken():
        raise OSError("database is locked")
    body = view(History(), fetcher([]), Clock(), cv._Store(), mine=True, journal=broken)
    assert body["journal"]["status"] == "UNAVAILABLE" and "database is locked" in body["journal"]["reason"]


def test_failed_side_parts_name_their_reason_and_the_chart_still_draws():
    body = view(History(fail={"NIFTY"}), fetcher([], fail=("/api/ideas/", "/api/oi/")), Clock(), cv._Store(), oi="NIFTY")
    assert body["chart"]["candles"]
    assert body["underlying"]["status"] == "UNAVAILABLE" and "Kite login expired" in body["underlying"]["reason"]
    assert body["alerts"]["status"] == "UNAVAILABLE" and "503" in body["alerts"]["reason"] and body["alerts"]["items"] == []
    assert body["oi"]["status"] == "UNAVAILABLE" and "503" in body["oi"]["reason"]


def test_a_failed_main_chart_fails_the_answer_with_its_status():
    with pytest.raises(svc.KiteHistoryError) as raised:
        view(History(fail={"NIFTY26N1125600CE"}), fetcher([]), Clock(), cv._Store())
    assert raised.value.status == 503


def test_the_route_answers_the_view_and_the_mine_route_adds_the_fills(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.controllers.holdings_controller import router
    seen = []

    async def fake(**kw):
        seen.append(kw)
        return {"chart": {"candles": []}, "journal": {"status": "AVAILABLE", "items": []} if kw["mine"] else None}
    monkeypatch.setattr(cv, "chart_view", fake)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    assert client.get("/zerodha/chart/view?symbol=NIFTY&interval=15minute&range=5D").json()["journal"] is None
    assert client.get("/zerodha/chart/view/mine?symbol=NIFTY&interval=15minute&range=5D").json()["journal"]["status"] == "AVAILABLE"
    assert [k["mine"] for k in seen] == [False, True] and seen[0]["range_key"] == "5D"
    assert client.get("/zerodha/chart/view?symbol=NIFTY&exchange=XYZ").status_code == 422


# ---------------------------------------------------------------------------------------------- timing on fixed data

IST = svc.IST
NOW = datetime(2026, 11, 7, 4, 0, tzinfo=timezone.utc)   # Saturday 09:30 IST: the market is closed


class _Resp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class Gateway:
    def __init__(self, last_row):
        self.last_row = last_row

    async def get(self, url, headers=None, params=None):
        return _Resp({"provider": "KITE", "candles": [self.last_row]})

    async def aclose(self):
        pass


def _seed(base: Path, interval="15minute", sessions=250, step=15):
    rows, day, made = [], datetime(2026, 11, 6, tzinfo=IST), 0
    per = 375 // step
    while made < sessions:
        if day.weekday() < 5:
            t = day.replace(hour=9, minute=15)
            for i in range(per):
                p = 25000 + (made % 40) + i * 0.5
                rows.append({"time": int(t.timestamp()), "date": t.isoformat(), "open": p, "high": p + 3, "low": p - 3, "close": p + 1, "volume": 0})
                t += timedelta(minutes=step)
            made += 1
        day -= timedelta(days=1)
    rows.sort(key=lambda c: c["time"])
    base.mkdir(parents=True, exist_ok=True)
    svc.cache_path("NIFTY", interval, base).write_text(json.dumps(rows), encoding="utf-8")
    last = rows[-1]
    return [datetime.fromtimestamp(last["time"], IST).strftime("%Y-%m-%dT%H:%M:%S+0530"), last["open"], last["high"],
            last["low"], last["close"], last["volume"]]


def test_the_view_on_fixed_data_answers_first_under_1_s_and_from_memory_under_300_ms(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._PARSED.clear()
    gateway = Gateway(_seed(tmp_path))
    _seed(tmp_path, interval="day", sessions=300, step=375)

    async def history(symbol, interval, range_key, *, exchange="", **kw):
        return await svc.chart_history(symbol, interval, range_key, exchange=exchange, now=NOW, client_factory=lambda: gateway,
                                       cache_base=tmp_path, **kw)
    store, clock = cv._Store(), Clock()

    def read():
        start = time.perf_counter()
        body = asyncio.run(cv.chart_view("NIFTY", "15minute", "1D", history=history, fetch_json=fetcher([]), clock=clock, store=store,
                                         journal=journal_ok, mine=True, oi="NIFTY"))
        return body, (time.perf_counter() - start) * 1000
    first, first_ms = read()
    assert first["chart"]["count"] > 0 and first["alerts"]["items"]
    memory = sorted(read()[1] for _ in range(8))
    clock.t += cv.FRESH_SECONDS["oi"] + 1   # every part stale: the refresh reads the tail only
    refreshed, refresh_ms = read()
    assert refreshed["served"]["chart"] == "stale"   # owner 10 Nov 2026: served at once, rebuilt behind the read
    with capsys.disabled():
        print(f"\n[T-3272 timing, fixed data] first view {first_ms:.0f} ms, from memory p95 {memory[-1]:.1f} ms, refresh {refresh_ms:.0f} ms")
    assert first_ms < FIRST_VIEW_MS, f"first view {first_ms:.0f} ms"
    assert memory[-1] < ROUTE_BUDGET_MS and refresh_ms < ROUTE_BUDGET_MS, (memory, refresh_ms)
    svc._PARSED.clear()
