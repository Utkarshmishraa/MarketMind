"""R-095: one idempotent REST re-warm after a late Kite login; slow session_invalid retry outside the session."""
import asyncio
from datetime import datetime, timezone

import httpx

import pyarrow  # noqa: F401
import duckdb  # noqa: F401

from collector import service
from collector.tests.fake_ticker import FakeTicker
from collector.tests.test_collector import make as make_collector
from collector.tests.test_service import CAL, FakeGateway, at, make_cfg, write_history


def engine(tmp_path, clock, creds):
    hist = tmp_path / "hist"
    write_history(hist)
    return service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: creds[0],
                          now=lambda: clock[0], gateway=FakeGateway(), history_dir=hist, calendar=CAL, auto_backfill=True,
                          collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01, "in_session": lambda e: True})


def drive(tmp_path, creds, steps, monkeypatch):
    clock = [at(9, 46)]
    calls = []
    monkeypatch.setattr(httpx, "get", lambda *_args, **_kwargs: type("Health", (), {
        "status_code": 200, "json": lambda self: {"kite_logged_in": bool(creds[0][0])}})())

    async def run():
        eng = engine(tmp_path, clock, creds)
        await eng.start()

        async def fake_backfill(symbols, day, full_day=False, **_kwargs):
            calls.append((len(symbols), day, full_day))
        await eng._session_tick()                               # warm-up (REST fails: no credential / or ok)
        eng._backfill = fake_backfill
        out = []
        for hh, mm, new_creds in steps:
            clock[0] = at(hh, mm)
            if new_creds is not None:
                creds[0] = new_creds
            await eng._session_tick()
            out.append(len(calls))
        return eng, out

    return asyncio.run(run()), calls


def test_late_login_rewarms_once(tmp_path, monkeypatch):
    creds = [(None, None)]
    (eng, counts), calls = drive(tmp_path, creds, [(9, 50, None), (10, 0, ("k", "t")), (10, 1, None), (10, 30, None)], monkeypatch)
    assert counts == [0, 1, 1, 1]                               # nothing without a credential, exactly one run after login
    assert calls[0][2] is True and calls[0][0] == len(eng.runtimes)


def test_no_rewarm_when_the_token_was_there_at_warmup(tmp_path, monkeypatch):
    (eng, counts), calls = drive(tmp_path, [("k", "t")], [(10, 0, None), (10, 5, None)], monkeypatch)
    assert counts == [0, 0] and eng._warm_cred_missing is False


def test_rewarm_waits_for_a_closed_minute_and_stops_at_the_close(tmp_path, monkeypatch):
    creds = [(None, None)]
    (eng, counts), calls = drive(tmp_path, creds, [(9, 15, ("k", "t")), (9, 16, None)], monkeypatch)
    assert counts == [0, 1]
    creds2 = [(None, None)]
    (eng2, counts2), _ = drive(tmp_path / "b", creds2, [(15, 40, ("k", "t"))], monkeypatch)
    assert counts2 == [0]                                       # after idle_after nothing is re-warmed


def test_the_login_check_never_runs_on_the_event_loop(tmp_path, monkeypatch):
    """T-3864: the check is a blocking read of market-data's /health (3 s timeout), asked at the session start and then
    every session tick while a late login is awaited. Old code: it ran on the event loop, so a slow or restarting
    market-data stopped every tick and every answer of the collector for up to 3 s each time."""
    import threading
    seen = []
    clock = [at(9, 46)]

    def get(*_args, **_kwargs):
        seen.append(threading.current_thread())
        return type("Health", (), {"status_code": 200, "json": lambda self: {"kite_logged_in": False}})()
    monkeypatch.setattr(httpx, "get", get)

    async def run():
        eng = engine(tmp_path, clock, [(None, None)])
        await eng.start()
        await eng._session_tick()                               # the session start asks once
        clock[0] = at(10, 0)
        await eng._session_tick()                               # the late-login check
        await eng.shutdown()
        return threading.current_thread()

    loop_thread = asyncio.run(run())
    assert len(seen) >= 2 and loop_thread not in seen


def test_retry_window_uses_the_calendar():
    ts = lambda d, h, m: datetime(2026, 10, d, h, m, tzinfo=service.IST).timestamp()   # noqa: E731
    assert service.retry_window_open(ts(6, 8, 45), CAL) and service.retry_window_open(ts(6, 15, 44), CAL)
    assert not service.retry_window_open(ts(6, 8, 29), CAL) and not service.retry_window_open(ts(6, 15, 45), CAL)
    assert not service.retry_window_open(ts(2, 10, 0), CAL)     # 2 Oct is a holiday in the test calendar
    assert not service.retry_window_open(ts(10, 10, 0), CAL)    # Saturday


def test_session_invalid_retry_backs_off_outside_the_window(tmp_path):
    c, fake, _ = make_collector(tmp_path, credentials=lambda: (None, None), idle_retry_s=900.0,
                                retry_window=lambda now: False)
    assert c._invalid_retry_delay(1000.0) == 900.0
    c2, _, _ = make_collector(tmp_path / "w", credentials=lambda: (None, None), idle_retry_s=900.0,
                              retry_window=lambda now: True)
    assert c2._invalid_retry_delay(1000.0) == 0.1               # inside the window: the normal fast retry
    c3, _, _ = make_collector(tmp_path / "x", credentials=lambda: (None, None))
    assert c3._invalid_retry_delay(1000.0) == 0.1               # default (no idle config): unchanged


def test_a_refused_session_during_the_rewarm_leaves_the_rest_to_be_asked_again(tmp_path, monkeypatch):
    """Late-login readiness (owner 20 Nov 2026: he logs in at 15:00 and the day must still fill). The re-warm clears its
    flag before it runs. Old code: when Kite refused the session at the first symbol the loop stopped and no symbol was
    ever asked again (nothing re-armed the flag, and a full-day fill queued no retry), so every symbol stayed gap-open
    until the evening. Now the symbols not filled go to the gap-refill queue."""
    clock = [at(9, 46)]
    creds = [(None, None)]
    monkeypatch.setattr(httpx, "get", lambda *_a, **_k: type("Health", (), {
        "status_code": 200, "json": lambda self: {"kite_logged_in": bool(creds[0][0])}})())

    class Refused(Exception):
        session_invalid = True

    async def run():
        eng = engine(tmp_path, clock, creds)
        await eng.start()
        await eng._session_tick()                               # warm-up with no login
        assert eng._warm_cred_missing is True

        async def refuse(*_args, **_kwargs):
            raise Refused("Kite session expired")
        eng._fetch = refuse
        clock[0] = at(10, 0)
        creds[0] = ("k", "t")
        await eng._session_tick()                               # the late-login re-warm: refused at the first symbol
        waiting = dict(eng._refill_due)
        await eng.shutdown()
        return eng, waiting

    eng, waiting = asyncio.run(run())
    assert eng._warm_cred_missing is False                      # the flag stays spent: no second full-day run
    assert set(waiting) == set(eng.runtimes)                    # every symbol (failed and not reached) waits for a retry
    assert all(entry["day"] == at(10, 0).date() for entry in waiting.values())
