"""T-2124 (owner 28 Oct 2026): System > Health "Data collection": per dataset sessions held, gaps in the last 20
trading sessions (shared.session), today's ticks accepted / rejected with the reasons in words, one plain verdict.

Before this there was no such read (GET /api/ideas/operations/data-collection did not exist), so a missing session of the
tick tape or of the Kite history was found only by a failed replay. Fixed clock; the session calendar is the real one
(Dussehra Tue 20 Oct 2026 is a holiday, never a gap); a temporary data folder; no Kite, no network, no orders.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import shared.session
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import data_collection as dc
from ideas.clock import IST

SCHEDULE = shared.session.load()
CLOSED = datetime(2026, 10, 28, 20, 0, tzinfo=IST)        # Wed 28 Oct, after the close
IN_SESSION = datetime(2026, 10, 29, 11, 0, tzinfo=IST)    # Thu 29 Oct, continuous session
WINDOW = dc.window_of(datetime(2026, 10, 28).date(), SCHEDULE)
GAP = "2026-10-21"


def _hive(base: Path, days, symbols=("AAA", "BBB")) -> None:
    for symbol in symbols:
        for day in days:
            (base / f"symbol={symbol}" / f"date={day}").mkdir(parents=True)


def _layer(days: dict, *, rule="median", with_data=3, first="2016-10-18") -> dict:
    return {"rule": rule, "with_data": with_data, "first_session": first, "newest_session": max(days),
            "recent_sessions": days}


def _record(**over) -> dict:
    full = {d: 3 for d in WINDOW}
    layers = {k: _layer(full) for k in dc.HISTORY}
    layers["stock_5minute"] = _layer({**full, GAP: 1})                         # 1 of 3 stocks: below half, a gap
    layers["stock_15minute"] = _layer({**full, GAP: 2})                        # 2 of 3: the layer holds it
    layers["index_day"] = _layer({**full, GAP: 2}, rule="all")                 # index: every series must hold it
    layers["vix_day"] = _layer({d: 1 for d in WINDOW[:-1]}, rule="all", with_data=1)   # stops at Tue 27 Oct
    layers.update(over)
    return {"written_at": "2026-10-28T21:30:00+00:00", "layers": layers}


ENGINE_CLOSED = {"ws": {"state": "idle"}, "last_tick_age_s": 16000.0,
                 "ticks_today": {"session": "2026-10-28", "accepted": 0, "rejected": 0, "reasons": {}},
                 "ticks_latest_day": {"session": "2026-10-28", "accepted": 812345, "rejected": 7,
                                      "reasons": {"bad_ltp": 5, "bad_token": 1, "bad_quantity": 1}}}


def _view(tmp_path, now=CLOSED, engine=ENGINE_CLOSED, record=None, night=None, tape=True):
    store = tmp_path / "market_minds"
    _hive(store / "ticks", [d for d in WINDOW if d != GAP])
    _hive(store / "bars_1m", WINDOW)
    tape_root = tmp_path / "live_sessions" if tape else None
    if tape:
        for day in WINDOW[-5:]:
            (tape_root / day).mkdir(parents=True)
            (tape_root / day / "option_quotes.ndjson").write_text("{}\n", encoding="utf-8")
    return dc.build_view(now, schedule=SCHEDULE, live=dc.read_live(tmp_path, tape_root),
                         record=_record() if record is None else record, record_error=None,
                         engine=engine, engine_error=None if engine else "ConnectError",
                         night=night or datetime(2026, 10, 28).date())


def _rows(view) -> dict:
    return {r["id"]: r for r in view["datasets"]}


def test_off_market_gaps_stale_layers_and_last_good_ticks_in_words(tmp_path):
    view = _view(tmp_path)
    rows = _rows(view)
    assert view["phase"] == "closed" and view["phase_text"].startswith("Market closed")
    assert "2026-10-20" not in WINDOW and len(WINDOW) == 20 and WINDOW[-1] == "2026-10-28"   # Dussehra is no session
    # owner 10 Nov 2026: a tick gap older than the latest sessions cannot be filled (no Kite tick history): info, the count only
    assert rows["ticks"]["gaps"] == [GAP] and rows["ticks"]["word"] == "1 old gap" and rows["ticks"]["tone"] == "ok"
    assert rows["ticks"]["sessions"] == 19 and rows["ticks"]["count_basis"] == "held"
    assert rows["bars_1m"]["word"] == "Healthy" and rows["bars_1m"]["first_session"] == WINDOW[0]
    # the tape started 5 sessions ago: the sessions before its first are not gaps
    assert rows["quote_tape"]["word"] == "Healthy" and rows["quote_tape"]["sessions"] == 5
    assert rows["stock_5minute"]["gaps"] == [GAP] and rows["stock_15minute"]["gaps"] == []
    assert rows["index_day"]["gaps"] == [GAP]
    assert rows["vix_day"]["word"] == "Stale" and rows["vix_day"]["tone"] == "act"
    assert "newest session Tue 27 Oct" in rows["vix_day"]["text"]
    assert rows["stock_day"]["count_basis"] == "span" and rows["stock_day"]["sessions"] > 2000
    assert view["level"] == "act" and view["headline"] == "Act now: INDIA VIX (daily)"
    ticks = view["ticks"]
    assert ticks["state"] == "last_good" and ticks["label"] == "today" and ticks["accepted"] == 812345
    assert ticks["reasons"][0] == {"text": "price missing or not above zero", "count": 5}
    assert all("bad_" not in r["text"] for r in ticks["reasons"])               # plain words, no raw codes


def test_history_window_waits_for_the_night_run(tmp_path):
    """Before the night jobs are due, the history layers are judged up to the session they must hold (Tue 27 Oct)."""
    rows = _rows(_view(tmp_path, night=datetime(2026, 10, 27).date()))
    assert rows["vix_day"]["word"] == "Healthy"


def test_in_session_live_datasets_say_collecting_now_or_not_collecting(tmp_path):
    engine = {"ws": {"state": "connected"}, "last_tick_age_s": 0.4,
              "ticks_today": {"session": "2026-10-29", "accepted": 120000, "rejected": 2, "reasons": {"bad_ltp": 2}}}
    view = _view(tmp_path, now=IN_SESSION, engine=engine)
    rows = _rows(view)
    assert view["phase"] == "session" and view["window"]["to"] == "2026-10-28"
    assert rows["ticks"]["word"] == "Collecting now" and "missing Wed 21 Oct" in rows["ticks"]["text"]
    assert rows["bars_1m"]["word"] == "Collecting now"
    assert view["ticks"]["label"] == "today so far" and view["ticks"]["rejected"] == 2
    down = _rows(_view(tmp_path / "b", now=IN_SESSION, engine=None))
    assert down["ticks"]["word"] == "Not collecting" and down["ticks"]["tone"] == "act"


def test_unverified_day_holds_the_verdict_back(tmp_path):
    view = _view(tmp_path, now=datetime(2031, 3, 4, 11, 0, tzinfo=IST))      # a year no holiday list covers
    assert view["phase"] == "unverified"
    assert {r["word"] for r in view["datasets"]} <= {"Calendar not verified", "Unavailable"}
    assert view["level"] != "ok"


def test_missing_record_and_engine_are_stated_never_healthy(tmp_path):
    view = dc.build_view(CLOSED, schedule=SCHEDULE, live=dc.read_live(None, None), record=None,
                         record_error="no data coverage record yet", engine=None, engine_error="ConnectError",
                         night=None)
    rows = _rows(view)
    assert rows["ticks"]["word"] == "Unavailable" and rows["stock_day"]["text"] == "no data coverage record yet"
    assert view["ticks"]["state"] == "unavailable" and "ConnectError" in view["ticks"]["text"]
    assert view["level"] == "check"


def test_route_serves_the_cached_view_once_a_minute(tmp_path):
    calls = []

    def build(now):
        calls.append(now)
        return {"schema": dc.SCHEMA, "datasets": []}

    clock = {"t": 0.0}
    view = dc.DataCollectionView(build, now=lambda: CLOSED, monotonic=lambda: clock["t"])
    app = FastAPI()
    app.include_router(dc.build_router(view))
    client = TestClient(app)
    assert client.get("/api/ideas/operations/data-collection").json()["schema"] == dc.SCHEMA
    clock["t"] = 30.0
    assert client.get("/api/ideas/operations/data-collection").json()["cache_age_seconds"] == 30.0
    assert len(calls) == 1


def test_t2254_an_expired_view_is_served_at_once_while_one_background_build_runs():
    """Live 29-30 Oct (0.5-0.85 s on every probe): the read after the minute rebuilt the view inline (engine /health
    over HTTP + coverage files). Old code: these reads wait for the slow build (wait_for times out)."""
    import asyncio
    import threading
    calls, gate = [], threading.Event()

    def build(now):
        calls.append(now)
        if len(calls) > 1:
            gate.wait(5)
        return {"schema": dc.SCHEMA, "datasets": [], "build": len(calls)}

    clock = {"t": 0.0}
    view = dc.DataCollectionView(build, now=lambda: CLOSED, monotonic=lambda: clock["t"])

    async def run():
        first = await view.get()
        clock["t"] = 61.0
        during = await asyncio.wait_for(asyncio.gather(view.get(), view.get()), 1.0)
        assert view._timed.refreshing
        gate.set()
        await view._timed._refresh
        return first, during, await view.get()
    first, during, after = asyncio.run(run())
    assert first["build"] == 1 and first["cache_age_seconds"] == 0.0
    assert [d["build"] for d in during] == [1, 1] and all(d["cache_age_seconds"] == 61.0 and d["refreshing"] for d in during)
    assert after["build"] == 2 and after["refreshing"] is False and len(calls) == 2   # ONE background build


def test_engine_health_503_still_returns_its_counts(monkeypatch):
    """T-2067: live-signals answers 503 while capture is down in session; its body still carries today's tick counts."""
    import httpx
    from ideas import data_collection as dc

    class Reply:
        status_code = 503

        def raise_for_status(self):
            raise httpx.HTTPStatusError("503", request=None, response=None)

        def json(self):
            return {"capture": {"connected": False}, "ticks_today": {"accepted": 5, "rejected": {}}}

    monkeypatch.setattr(httpx, "get", lambda *a, **k: Reply())
    body, error = dc._engine_health()
    assert error is None and body["ticks_today"]["accepted"] == 5
