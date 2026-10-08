"""T-410: the engine wrote no signal in any session because every 5m bar ended in WARMUP (the nightly minute history
held 7 sessions; the 15m EMA200 needs 3 x 200 = 600 closed 15m bars, about 25 sessions) while /health said READY and
nothing was logged. These tests pin the observable contract: /health carries ``signal_readiness`` and the session start
logs ``signal_warmup_short`` when symbols cannot be evaluated. No rule threshold is involved."""
import asyncio
import json
from datetime import date, datetime, timedelta

import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

from signal_engine import service
from signal_engine.tests.fake_ticker import FakeTicker
from signal_engine.tests.test_service import CAL, DAY, IST, FakeGateway, at, make_cfg


def _sessions_before(day: date, n: int) -> list[date]:
    out, d = [], day
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in CAL["holidays"]:
            out.append(d)
    return sorted(out)


def _write(path, days, symbol="AAA", token=11):
    candles = []
    for d in days:
        for i in range(375):
            t = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST) + timedelta(minutes=i)
            px = 100 + (i % 10) * 0.1 + (d.toordinal() % 7) * 0.3
            candles.append([t.isoformat(), px, px + 0.2, px - 0.2, px, 1000])
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "kind": "STOCK", "instrument_token": token,
                                                      "candles": candles}), encoding="utf-8")


def _run(tmp_path, monkeypatch, n_sessions):
    hist = tmp_path / "hist"
    _write(hist, _sessions_before(DAY, n_sessions))
    events = []
    real_emit = service.emit
    monkeypatch.setattr(service, "emit", lambda ev, **f: (events.append((ev, f)), real_emit(ev, **f)))
    clock = [at(9, 0)]

    async def go():
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: ("k", "t"),
                             now=lambda: clock[0], gateway=FakeGateway(), history_dir=hist, calendar=CAL,
                             auto_backfill=False, collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01,
                                                                    "in_session": lambda e: True})
        await eng.start()
        assert not eng.disabled, eng.universe_error
        before = eng.signal_readiness()
        await eng.start_session(DAY)
        out = eng.signal_readiness(), eng.health(), before
        await eng.shutdown()
        return out

    ready, health, before = asyncio.run(go())
    return ready, health, before, events


def test_short_history_is_reported_not_silent(tmp_path, monkeypatch):
    ready, health, before, events = _run(tmp_path, monkeypatch, 7)          # what the live machine held on 8 Oct
    assert before["evaluable"] == 0 and before["history_sessions"]["min"] is None
    assert ready["symbols"] == 1 and ready["evaluable"] == 0 and ready["signals_possible"] is False
    assert ready["warm"]["15m"] == 0 and ready["bars_needed"]["15m"] == 600       # 3 x EMA200, from config, unchanged
    assert ready["history_sessions"]["min"] == 7 and ready["history_sessions"]["needed"] >= 25
    assert ready["reason"].startswith("WARMUP") and "15m needs 600 bars" in ready["reason"]
    assert health["signal_readiness"] == ready
    short = [f for ev, f in events if ev == "signal_warmup_short"]
    assert len(short) == 1 and short[0]["evaluable"] == 0 and short[0]["history_sessions"]["min"] == 7


def test_deep_history_is_evaluable_and_quiet(tmp_path, monkeypatch):
    ready, health, _before, events = _run(tmp_path, monkeypatch, 27)
    assert ready["warm"] == {"5m": 1, "15m": 1, "60m": 1}
    assert ready["evaluable"] == 1 and ready["signals_possible"] is True and ready["reason"] is None
    assert ready["history_sessions"]["min"] >= ready["history_sessions"]["needed"] - 1
    assert health["signal_readiness"]["signals_possible"] is True
    assert not [ev for ev, _ in events if ev == "signal_warmup_short"]
