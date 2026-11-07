"""T-3186 (owner 7 Nov): what the capture check finds missing is filled from Kite history by itself. Old behaviour: nothing ran.
SIMULATED market-data (httpx.MockTransport), a fixed clock, the real session calendar (Fri 6 Nov 2026)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

import httpx
import pytest

import shared.session
from backtest.kite_session import KiteSessionInvalid
from backtest.tools import capture_recover as job
from backtest.tools import fetch_minute_history as archive

IST = shared.session.IST
SESSION = "2026-11-06"
EVENING = datetime(2026, 11, 6, 17, 0, tzinfo=IST)
IN_FREEZE = datetime(2026, 11, 9, 11, 0, tzinfo=IST)


def minute_row(hhmm: str, close: float = 100.0) -> list:
    return [f"{SESSION}T{hhmm}:00+0530", close, close + 1, close - 1, close, 10]


def capture(data, **over) -> dict:
    body = {"session": SESSION, "verdict": "COMPLETE", "plain": "Fri 6 Nov: complete", "indices": {"absent": [], "lost": {}},
            "stocks": {"absent": [], "lost": {}}, "stream_only": {"absent": [], "in_outage": []}, **over}
    folder = data / "reconcile"
    folder.mkdir(exist_ok=True)
    (folder / f"capture-{SESSION}.json").write_text(json.dumps(body), encoding="utf-8")
    return body


def archived(data, symbol, rows, kind="STOCK"):
    folder = data / "minute_history" / "minute"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "kind": kind, "candles": rows}), encoding="utf-8")


def saved(data) -> dict:
    return json.loads((data / "reconcile" / f"capture-{SESSION}.json").read_text(encoding="utf-8"))


def factory(rows, seen, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if status != 200:
            return httpx.Response(status, json={"detail": {"code": "TOKEN_EXPIRED"}})
        return httpx.Response(200, json={"provider": "KITE", "candles": rows})
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    async def fake(_client, jobs):
        return {j.symbol: 7 for j in jobs}
    monkeypatch.setattr(archive, "live_tokens", fake)
    monkeypatch.setattr(archive.asyncio, "sleep", lambda _s: asyncio.sleep(0))


def _run(data, rows=(), seen=None, now=EVENING, status=200, nightly=None):
    seen = [] if seen is None else seen
    return asyncio.run(job.recover(data, SESSION, client_factory=factory(list(rows), seen, status), clock=lambda: now, nightly=nightly))


def test_a_complete_day_costs_no_read(tmp_path):
    capture(tmp_path)
    seen: list = []
    out = _run(tmp_path, seen=seen)
    assert out["state"] == job.NOTHING and out["reads"] == 0 and seen == []


def test_a_lost_minute_the_archive_holds_is_recovered_with_no_read(tmp_path):
    capture(tmp_path, verdict="LOSS", plain="Data lost on Fri 6 Nov: 1 minutes lost", stocks={"absent": [], "lost": {"SBIN": ["11:03"]}})
    archived(tmp_path, "SBIN", [minute_row("11:03")])
    seen: list = []
    out = _run(tmp_path, seen=seen)
    assert out["state"] == job.RECOVERED and seen == [] and out["reads"] == 0
    after = saved(tmp_path)
    assert after["recovery"]["source"] == "KITE_HISTORICAL" and "minute archive" in after["plain"]


def test_a_name_the_archive_lacks_goes_through_the_nightly_read(tmp_path):
    capture(tmp_path, verdict="LOSS", plain="Data lost", stocks={"absent": ["TCS"], "lost": {}})
    calls = []

    async def nightly(first, last, _days, **_):
        calls.append((first, last))
        archived(tmp_path, "TCS", [minute_row("09:15")])

    out = _run(tmp_path, nightly=nightly)
    assert len(calls) == 1 and out["state"] == job.RECOVERED


def test_what_kite_cannot_give_stays_not_recovered(tmp_path):
    capture(tmp_path, verdict="LOSS", plain="Data lost", stocks={"absent": ["TCS"], "lost": {}})

    async def nightly(*_a, **_k):
        return None

    out = _run(tmp_path, nightly=nightly)
    assert out["state"] == job.PARTLY and out["not_recovered"] == ["TCS"] and "not recovered" in saved(tmp_path)["plain"]


def test_a_stream_only_stock_uses_the_backfill_and_its_ledger_and_is_not_read_twice(tmp_path):
    capture(tmp_path, verdict="PARTIAL", stream_only={"absent": ["THINCO"], "in_outage": []})
    seen: list = []
    out = _run(tmp_path, [minute_row("09:15"), minute_row("09:16")], seen=seen)
    assert out["reads"] == 1 and out["state"] == job.RECOVERED
    stored = json.loads((tmp_path / "minute_history" / "minute" / "THINCO.json").read_text(encoding="utf-8"))
    assert stored["kind"] == archive.NON_FNO_KIND and stored["source"] == "KITE_HISTORICAL" and len(stored["candles"]) == 2
    ledger = archive.load_ledger(tmp_path / "minute_history" / archive.LEDGER_FILE)
    assert SESSION in ledger["rows"][f"{archive.NON_FNO}:THINCO"]["sessions"]
    seen.clear()
    assert _run(tmp_path, seen=seen)["reads"] == 0 and not [p for p in seen if "historical" in p]


def test_no_login_keeps_the_work_and_says_so_for_the_next_login(tmp_path):
    capture(tmp_path, verdict="PARTIAL", stream_only={"absent": ["A1", "B1"], "in_outage": []})
    with pytest.raises(KiteSessionInvalid):
        _run(tmp_path, status=401)
    assert saved(tmp_path)["recovery"]["stream_left"] == ["A1", "B1"]


def test_the_change_freeze_refuses_every_read(tmp_path):
    capture(tmp_path, verdict="PARTIAL", stream_only={"absent": ["THINCO"], "in_outage": []})
    seen: list = []
    out = _run(tmp_path, seen=seen, now=IN_FREEZE)
    assert out["state"] == job.WAITING and out["reads"] == 0 and seen == [] and out["stopped"]


def test_reads_are_capped_per_run_and_the_rest_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(job, "MAX_READS_PER_RUN", 2)
    capture(tmp_path, verdict="PARTIAL", stream_only={"absent": ["A1", "B1", "C1"], "in_outage": []})
    out = _run(tmp_path, [minute_row("09:15")])
    assert out["reads"] == 2 and out["stream_left"] == ["C1"] and out["state"] == job.WAITING
