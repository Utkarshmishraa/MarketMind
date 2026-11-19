"""5 Nov 2026 in session (owner, System page Overall: Slow): market-data reads over budget, the ATM board stale, memory
445 of 640 MB. One test per root cause; each fails on the code before it. SIMULATED Kite (an httpx mock transport answering
every name with a fixed body), the shared limiter stubbed, temporary SQLite stores, fixed clocks; no Kite, no sleeps.

1. Option chain (incident 1.3 s; orchestrator-liquidity p95 2.9 s): decisions ask ``?expiry=<front expiry>``, a cache key
   of its own beside the Recorder's front key for the SAME chain: never on the Recorder's schedule, rebuilt by its
   readers (two Kite /quote calls each).
2. The Recorder built each index's next-expiry chain after its front chain: one more Kite /quote call per pass.
3. Every option-quote body stayed in memory for the life of the process (one per contract ever asked).
4. Snapshot day reads under an older snapshot version were held until the LRU bound pushed them out.
5. ATM board (T-2904): one index whose model raised froze all four indices at the last good answer, unlogged."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

import shared.session
from market_data import atm_api, chain as chain_mod
from market_data import kite as kite_mod
from market_data import signals as sg
from market_data import signals_api as api
from market_data import snapshots
from market_data.chain import InsightData
from market_data.options import IST
from market_data.tests.test_signals import DAY, build_store
from market_data.tests.test_t2600_recorder_quote_batches import AT, EXPIRIES, SYMBOLS, _body, _data, _rows


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def no_wait(_family):
        return None
    monkeypatch.setattr("kite_limiter.acquire", no_wait)
    calls: list[list[str]] = []

    async def handler(request):
        names = request.url.params.get_list("i")
        calls.append(names)
        await asyncio.sleep(0)
        return httpx.Response(200, json={"status": "success", "data": {n: _body(n) for n in names}})

    client = kite_mod.KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return client, calls


# ── 1. the front expiry asked by date is the Recorder's chain ─────────────────────────────────────────────────────────
def test_the_front_expiry_asked_by_date_is_served_from_the_recorded_front_chain(kite):
    client, calls = kite
    data = _data(client)
    front, second = EXPIRIES[0].isoformat(), EXPIRIES[1].isoformat()

    async def run():
        recorded = await data.option_chain("NIFTY", recorded=True)          # the Recorder's minute build
        built = len(calls)
        asked = await data.option_chain_served("NIFTY", front)              # decisions' liquidity read
        key, _ = await data.chain_key("NIFTY", front)
        return recorded, asked, built, len(calls), data._on_record_schedule(key)

    recorded, asked, built, total, on_schedule = asyncio.run(run())
    # old code: "chain:NIFTY:2026-10-06" was a key of its own: built again inline (index + options: 2 Kite calls) and
    # never on the Recorder's schedule (so rebuilt by its readers every 30 s)
    assert total == built and on_schedule
    assert asked["built_at"] == recorded["built_at"] and asked["expiry"] == front
    assert [(r["strikePrice"], r["CE"]["lastPrice"], r["PE"]["openInterest"]) for r in asked["strikes"]] == \
        [(r["strikePrice"], r["CE"]["lastPrice"], r["PE"]["openInterest"]) for r in recorded["strikes"]]

    async def keys():
        return [await data.chain_key("NIFTY", e) for e in (None, front, second, "current")]
    assert asyncio.run(keys()) == [("chain:NIFTY:", None), ("chain:NIFTY:", None),
                                   (f"chain:NIFTY:{second}", second), ("chain:NIFTY:", None)]


def test_a_named_expiry_chain_is_answered_from_its_last_build_while_one_refresh_runs(kite, monkeypatch):
    """The Desk watch read (3.5 s): a later series read about once a minute always found its build past the 30 s window
    and waited for an inline Kite build. Old code: the 60 s old read waits (two Kite calls before it answers)."""
    monkeypatch.setattr(shared.session, "quiet_since", lambda now, schedule=None: None)   # in session
    monkeypatch.setattr(shared.session, "settled_since", lambda now: None)
    client, calls = kite
    data = _data(client)
    later = EXPIRIES[1].isoformat()                                         # not on the Recorder's schedule here

    async def run():
        first = await data.option_chain_served("NIFTY", later)
        key = f"chain:NIFTY:{later}"                                       # the same key before and after the fix
        stamp, value = data._cache[key]
        data._cache[key] = (stamp - 60.0, value)                            # a minute later
        for name in list(client._quote_cache):
            client._quote_cache.pop(name)
        before = len(calls)
        again = await data.option_chain_served("NIFTY", later)
        answered_with = len(calls) - before
        await data._refresh_tasks[key]                                      # the ONE background rebuild
        return first, again, answered_with, data._cache[key][1]

    first, again, answered_with, rebuilt = asyncio.run(run())
    assert answered_with == 0 and again["built_at"] == first["built_at"] and again["cache_age_seconds"] >= 60
    assert again["expiry"] == later and rebuilt["built_at"] > first["built_at"]


def test_a_held_front_chain_of_an_earlier_expiry_is_never_answered_for_the_new_front(kite):
    client, _ = kite
    data = _data(client)
    data._cache["chain:NIFTY:"] = (time.monotonic(), {"expiry": "2026-09-29"})   # yesterday's front, still held
    key = asyncio.run(data.chain_key("NIFTY", EXPIRIES[0].isoformat()))
    assert key == (f"chain:NIFTY:{EXPIRIES[0].isoformat()}", EXPIRIES[0].isoformat())


def test_contracts_are_grouped_once_per_instrument_list(kite):
    client, _ = kite
    rows = [{"name": root, "instrument_type": side, "segment": "NFO-OPT", "expiry": e, "strike": "100",
             "tradingsymbol": f"{root}{e}{side}"}
            for root in ("NIFTY", "BANKNIFTY") for e in ("2099-10-13", "2099-10-06", "2020-09-29")
            for side in ("CE", "PE")] + [{"name": "NIFTY", "instrument_type": "FUT", "segment": "NFO-FUT",
                                          "expiry": "2099-10-27"}]
    reads = {"n": 0}

    async def instruments(exchange="NFO"):
        reads["n"] += 1
        return rows
    client.instruments = instruments
    data = InsightData(client)
    today = datetime.now(IST).date()

    async def run():
        return [await data._root_contracts(r) for r in ("NIFTY", "BANKNIFTY", "NIFTY", "NONE")]
    got = asyncio.run(run())
    for (expiries, group), root in zip(got, ("NIFTY", "BANKNIFTY", "NIFTY", "NONE")):
        ref = [r for r in rows if r["name"] == root and r["instrument_type"] in ("CE", "PE")
               and r["segment"] == "NFO-OPT"]
        assert group == ref
        assert expiries == [e for e in sorted({date.fromisoformat(r["expiry"]) for r in ref}) if e >= today]
    assert data._roots_src is rows and len(data._roots) == 2                     # one grouping for four reads


# ── 2. the Recorder builds both expiries together ─────────────────────────────────────────────────────────────────────
def test_the_minute_pass_builds_both_expiries_together(kite, tmp_path, monkeypatch):
    client, calls = kite
    monkeypatch.setattr(snapshots, "SYMBOLS", SYMBOLS)
    monkeypatch.setattr(kite_mod, "QUOTE_CACHE_TTL", 0.0)    # live: the front build outlasts the 1.5 s quote cache
    store = snapshots.SnapshotStore(tmp_path / "pass.db")
    data = _data(client)
    recorder = snapshots.Recorder(data, store)

    async def two_passes():
        first = await recorder.record_once(AT)
        for key in list(data._cache):                                  # a minute later: every build has expired
            stamp, value = data._cache[key]
            data._cache[key] = (stamp - 60.0, value)
        calls.clear()
        return first, await recorder.record_once(AT + timedelta(minutes=1))
    first, saved = asyncio.run(two_passes())
    assert first == saved == 2 * len(SYMBOLS) and len(_rows(store)) == 16
    assert {e for (_s, e, *_rest) in _rows(store)} == {e.isoformat() for e in EXPIRIES}
    # old code, every pass: index quotes, front options, the next expiry's index quotes, its options = 4 calls; now the
    # index quotes once and the 656 option quotes of both expiries in one batch (2 calls of at most QUOTE_BATCH)
    assert len(calls) == 3, [len(c) for c in calls]
    assert all(len(c) <= kite_mod.QUOTE_BATCH for c in calls)


def test_a_rolled_next_expiry_is_built_after_the_front_as_before(kite, tmp_path, monkeypatch):
    client, _ = kite
    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY",))
    store = snapshots.SnapshotStore(tmp_path / "roll.db")
    recorder = snapshots.Recorder(_data(client), store)
    recorder._next_expiry["NIFTY"] = "2026-09-29"                    # last pass's next expiry: no longer listed
    assert asyncio.run(recorder.record_once(AT)) == 2
    assert sorted({e for (_s, e, *_rest) in _rows(store)}) == [e.isoformat() for e in EXPIRIES]
    assert recorder._next_expiry["NIFTY"] == EXPIRIES[1].isoformat() and recorder.last_error is None


# ── 3. option-quote bodies no read can be answered with leave memory ─────────────────────────────────────────────────
def test_option_quote_bodies_past_every_serve_window_are_dropped(kite, monkeypatch):
    client, calls = kite
    for rule in ("quiet_since", "options_quiet_since"):   # in session (T-3263: option reads use the options rule)
        monkeypatch.setattr(shared.session, rule, lambda now, schedule=None: None)
    monkeypatch.setattr(chain_mod, "OPTION_QUOTE_HELD_MAX", 5)
    data = InsightData(client)
    index = {f"STOCK26NOV{k}CE": {"tradingsymbol": f"STOCK26NOV{k}CE", "segment": "NFO-OPT", "instrument_type": "CE",
                                   "expiry": "2099-11-26", "strike": str(k), "lot_size": "500",
                                   "instrument_token": str(k), "name": "STOCK"} for k in range(100, 120)}

    async def option_index():
        return index
    data._option_index = option_index
    past = chain_mod.REST_SERVE_STALE_MAX + 1.0          # past every window (T-2893's stale copy): never shown again
    old = time.monotonic() - past
    wall = datetime.now(IST) - timedelta(seconds=past)
    for k in range(100, 110):
        data._cache[f"optquote:STOCK26NOV{k}CE"] = (old, {"tradingsymbol": f"STOCK26NOV{k}CE"})
        data._optquote_wall[f"STOCK26NOV{k}CE"] = wall
    wanted = [f"STOCK26NOV{k}CE" for k in range(110, 116)]

    async def run():
        before = {s: data._fresh_quote(s) for s in index}
        first = await data.option_quotes(wanted)
        return before, first, await data.option_quotes(wanted)
    before, first, again = asyncio.run(run())
    assert all(v is None for k, v in before.items() if k < "STOCK26NOV110CE")   # already unanswerable
    assert set(first["quotes"]) == set(wanted) and again["quotes"] == first["quotes"] and len(calls) == 1
    # old code: the ten unanswerable bodies stayed (16 held)
    assert set(data._optquote_wall) == set(wanted)
    assert not [k for k in data._cache if k.startswith("optquote:") and k[9:] not in wanted]


def test_option_quote_bodies_held_after_the_close_stay(kite, monkeypatch):
    client, _ = kite
    close = datetime.now(IST) - timedelta(hours=2)
    for rule in ("quiet_since", "options_quiet_since"):   # T-3263: option reads use the options rule
        monkeypatch.setattr(shared.session, rule, lambda now, schedule=None: close)
    data = InsightData(client)
    for k in range(10):
        data._cache[f"optquote:S{k}"] = (time.monotonic() - 3600.0, {"tradingsymbol": f"S{k}"})
        data._optquote_wall[f"S{k}"] = close + timedelta(minutes=1)              # fetched after the close: held
    data._drop_unservable_quotes()
    assert len(data._optquote_wall) == 10 and all(data._recent_quote(f"S{k}", close) for k in range(10))


# ── 4. day reads under an older snapshot version leave memory ────────────────────────────────────────────────────────
def test_day_reads_under_an_older_snapshot_version_are_dropped(tmp_path):
    store = build_store(tmp_path, 30)
    day = DAY.date().isoformat()
    narrow = store.chain_rows("NIFTY", days=[day], strikes=(22500.0, 22600.0))
    wide = store.chain_rows("NIFTY", days=[day], strikes=(22300.0, 22800.0))
    heads = store.chain_headers("NIFTY", [day])
    assert len(store._day_reads) == 3 and narrow and wide and heads
    with store.connect() as conn:                                              # the next recorded minute
        conn.execute("INSERT INTO chain_snapshots (captured_at, symbol, expiry, source, spot, atm) VALUES (?,?,?,?,?,?)",
                     ((DAY + timedelta(minutes=30)).isoformat(), "NIFTY", "2026-10-06", "KITE_LIVE", 22545.0, 22550.0))
    again = store.chain_rows("NIFTY", days=[day], strikes=(22500.0, 22600.0))
    assert again == narrow                                                      # the same rows (the new one has none)
    # old code: every read of the older version stayed held beside it. The headers of the older version can never be
    # answered again: dropped. T-4145: held option rows are the one exception, because their next read is brought up
    # to the newer version from the new snapshots alone (not a second copy of the day): the wide rows stay held, inside
    # the same row bound, and are extended when asked.
    wide_key, narrow_key = (("rows", "NIFTY", day, None, r) for r in ((22300.0, 22800.0), (22500.0, 22600.0)))
    assert list(store._day_reads) == [wide_key, narrow_key]
    legs = lambda part: sum(len(sides) for by_strike in part.values() for sides in by_strike.values())  # noqa: E731
    assert store._day_rows == legs(wide) + legs(again)
    before = dict(store.day_read_counts)
    assert store.chain_rows("NIFTY", days=[day], strikes=(22300.0, 22800.0)) == wide
    assert store.day_read_counts["extends"] == before["extends"] + 1 and store.day_read_counts["reads"] == before["reads"]
    assert store._day_rows == legs(wide) + legs(again)                          # brought up to date, not held twice


# ── 5. T-2904: one failing index no longer freezes the ATM board ─────────────────────────────────────────────────────
class _Clock:
    at = DAY + timedelta(minutes=151)


class _FakeData:
    batch = "b1"

    def config(self, symbol):
        return {"lot_size": 65, "strike_step": 50}

    async def option_chain_served(self, symbol):
        return {"source": "KITE_STALE", "built_at": self.batch}


def test_t2904_one_failing_index_keeps_its_last_model_and_the_board_refreshes(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": True})

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return _Clock.at if tz is None else _Clock.at.astimezone(tz)
    monkeypatch.setattr(api, "datetime", Fixed)
    monkeypatch.setattr(atm_api, "datetime", Fixed)
    start = _Clock.at = DAY + timedelta(minutes=151)
    real, broken = sg.compute, threading.Event()

    def compute(store, symbol, *a, **k):
        if broken.is_set() and symbol == "BANKNIFTY":
            raise ZeroDivisionError("division by zero")
        return real(store, symbol, *a, **k)
    monkeypatch.setattr(sg, "compute", compute)
    app, data = FastAPI(), _FakeData()
    api.install(app, data, build_store(tmp_path, 150))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            first = (await client.get("/api/signals/atm-signals")).json()
            broken.set()
            data.batch, _Clock.at = "b2", start + timedelta(seconds=30)    # the next quote batch
            await client.get("/api/signals/atm-signals")                   # served at once; the refresh runs
            await asyncio.gather(app.state.atm_board._task, return_exceptions=True)
            return first, (await client.get("/api/signals/atm-signals")).json()
    with caplog.at_level(logging.WARNING, logger="market_data.atm_api"):
        first, after = asyncio.run(run())
    # old code: the whole board stayed at the first answer ('previous', as_of unchanged, refresh_error)
    assert after["served"] == "cached" and after["as_of"] == (start + timedelta(seconds=30)).isoformat()
    assert after["symbol_errors"] == {"BANKNIFTY": "ZeroDivisionError: division by zero"} and "refresh_error" not in after
    by_symbol = {e["symbol"]: e for e in after["data"]}
    assert by_symbol["BANKNIFTY"] == next(e for e in first["data"] if e["symbol"] == "BANKNIFTY")
    assert [r.getMessage() for r in caplog.records].count(
        'atm_board_symbol_failed symbol=BANKNIFTY error=ZeroDivisionError detail="ZeroDivisionError: division by zero" '
        'repeats=counted_until_recovered') == 1


# ── 6. T-2904 (live 6 Nov 12:13): the first read after a quiet spell drew the cards STALE ────────────────────────────
def _quiet_board(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": True})

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return _Clock.at if tz is None else _Clock.at.astimezone(tz)
    monkeypatch.setattr(api, "datetime", Fixed)
    monkeypatch.setattr(atm_api, "datetime", Fixed)
    _Clock.at = DAY + timedelta(minutes=151)
    real, gate = sg.compute, threading.Event()
    gate.set()

    def compute(*a, **k):
        gate.wait(5)
        return real(*a, **k)
    monkeypatch.setattr(sg, "compute", compute)
    app, data = FastAPI(), _FakeData()
    api.install(app, data, build_store(tmp_path, 150))
    return app, data, gate


def test_t2904_the_first_read_after_a_quiet_spell_gets_the_new_answer(tmp_path, monkeypatch):
    """Old code: 'previous', age 557 s, so the page drew Change in positions today and Near-price signals STALE."""
    app, data, _ = _quiet_board(tmp_path, monkeypatch)
    start = _Clock.at

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await client.get("/api/signals/atm-signals")
            data.batch, _Clock.at = "b2", start + timedelta(seconds=557)    # nobody read the board for 9 minutes
            return (await client.get("/api/signals/atm-signals")).json()
    body = asyncio.run(run())
    assert body["served"] == "computed" and body["as_of"] == (start + timedelta(seconds=557)).isoformat()
    assert body["age_seconds"] == 0.0 and body["refreshing"] is False


def test_t2904_a_slow_refresh_past_the_stale_limit_is_a_bounded_wait_with_the_old_answer_labelled(tmp_path, monkeypatch):
    app, data, gate = _quiet_board(tmp_path, monkeypatch)
    monkeypatch.setattr(atm_api, "STALE_READ_WAIT_S", 0.02)
    start = _Clock.at

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await client.get("/api/signals/atm-signals")
            data.batch, _Clock.at = "b2", start + timedelta(seconds=557)
            gate.clear()
            body = await asyncio.wait_for(client.get("/api/signals/atm-signals"), 2)
            gate.set()
            await app.state.atm_board._task
            return body.json()
    body = asyncio.run(run())
    assert body["served"] == "previous" and body["refreshing"] is True and body["age_seconds"] == 557.0
    assert body["as_of"] == start.isoformat()


def test_t2904_an_answer_inside_the_stale_limit_is_still_served_at_once(tmp_path, monkeypatch):
    app, data, gate = _quiet_board(tmp_path, monkeypatch)
    monkeypatch.setattr(atm_api, "STALE_READ_WAIT_S", 30.0)     # a wait here would run into the bound below
    start = _Clock.at
    limit = float(app.state.signal_cfg["stale_after_seconds"])

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await client.get("/api/signals/atm-signals")
            data.batch, _Clock.at = "b2", start + timedelta(seconds=limit)
            gate.clear()
            body = await asyncio.wait_for(client.get("/api/signals/atm-signals"), 5)
            gate.set()
            await app.state.atm_board._task
            return body.json()
    body = asyncio.run(run())
    assert body["served"] == "previous" and body["refreshing"] is True


def test_t3354_a_slow_refresh_past_the_stale_limit_keeps_the_read_inside_its_budget(tmp_path, monkeypatch):
    """T-3354 (perf probe 12-13 Nov in session: atm-signals read 1,057-1,353 ms against 500 ms; a quiet read 13-35 ms):
    the bounded wait itself (1 s) was over the read budget. Old code: the wait (1 s) is over the budget. The real wait is
    used, so the read still ends with the old answer labelled; its bound is the wait, never the wall clock (T-1709)."""
    import json
    from pathlib import Path
    budget_ms = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json")
                           .read_text(encoding="utf-8"))["defaults"]["readMs"]
    app, data, gate = _quiet_board(tmp_path, monkeypatch)
    start = _Clock.at

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            await client.get("/api/signals/atm-signals")
            data.batch, _Clock.at = "b2", start + timedelta(seconds=557)
            gate.clear()                                                    # the refresh cannot finish
            body = await asyncio.wait_for(client.get("/api/signals/atm-signals"), 5)
            gate.set()
            await app.state.atm_board._task
            return body.json()
    body = asyncio.run(run())
    assert atm_api.STALE_READ_WAIT_S * 1000 < budget_ms, "the bounded wait alone is over the read budget"
    assert body["served"] == "previous" and body["refreshing"] is True and body["age_seconds"] == 557.0
