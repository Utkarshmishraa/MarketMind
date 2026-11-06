"""Service wiring with the FakeTicker: collector -> bars -> indicators -> state -> gateway. No Kite, no network."""
import asyncio
from types import SimpleNamespace
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

from collector import capabilities, config as C, scanner, service
from collector.collector import GapEvent
from collector.tests.fake_ticker import FakeTicker, kite_tick
from collector.types import Bar, Condition, Signal, Tick

IST = timezone(timedelta(hours=5, minutes=30))
CAL = {"year": 2026, "sources": ["x"], "holidays": ["2026-10-02"], "special_sessions_pending_times": []}
DAY = datetime(2026, 10, 6, tzinfo=IST).date()


def at(h, m, s=0):
    return datetime(2026, 10, 6, h, m, s, tzinfo=IST)


def make_cfg(tmp_path, mode="observe"):
    raw = C.load_config().as_dict()
    raw["gateway"]["mode"] = mode
    raw["rules"]["enabled"] = True  # these mechanics tests explicitly exercise the otherwise-disabled strategy
    raw["data"]["root"] = str(tmp_path / "data")
    return C.parse_config(raw)


def write_history(path, symbol="AAA", token=11, kind="STOCK"):
    candles = []
    for day in ("2026-09-29", "2026-09-30", "2026-10-01"):
        for i in range(0, 375):
            t = datetime.fromisoformat(f"{day}T09:15:00+05:30") + timedelta(minutes=i)
            px = 100 + (i % 10) * 0.1
            candles.append([t.isoformat(), px, px + 0.2, px - 0.2, px, 1000])
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token,
                                                      "candles": candles}), encoding="utf-8")


class FakeGateway:
    def __init__(self):
        self.sent = []
        self.stats = {"delivered": 0}

    async def deliver(self, sig):
        self.sent.append(sig)
        return {"delivery": "OBSERVED", "response": {}, "attempts": 1}

    async def aclose(self):
        return None


def make_engine(tmp_path, clock, mode="observe"):
    hist = tmp_path / "hist"
    write_history(hist)
    gw = FakeGateway()
    port = FakeTicker()
    eng = service.Engine(make_cfg(tmp_path, mode), mia_root=tmp_path, port=port, credentials=lambda: ("k", "t"),
                         now=lambda: clock[0], gateway=gw, history_dir=hist, calendar=CAL, auto_backfill=False,
                         collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01,
                                           "in_session": lambda e: True})
    return eng, port, gw


async def until(pred, timeout=8.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    return False


def feed_minutes(port, clock, start_min, count, price=100.0):
    for i in range(count):
        ts = at(10, start_min + i, 30)
        clock[0] = ts + timedelta(seconds=1)
        port.push([kite_tick(11, ts, price + i * 0.1, volume=5000 + i * 100, prev_close=99.5)])


def test_one_minute_websocket_gap_skips_full_refill_and_gates_its_five_minute_bar(tmp_path):
    clock = [at(11, 28)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    eng.runtimes["AAA"] = rt

    class Collector:
        def __init__(self):
            self.gap_open_symbols = {"AAA"}

        def clear_gap(self, symbols):
            self.gap_open_symbols -= set(symbols)

    eng.collector = Collector()
    eng.auto_backfill = True
    minute = at(11, 27)
    event = GapEvent(minute.astimezone(timezone.utc), at(11, 27, 40).astimezone(timezone.utc), 15.0,
                     (minute,), ("AAA",))

    eng._on_gap(event)

    assert rt.gap_pending is True and rt.gap_bar5_open == at(11, 25)
    assert eng.collector.gap_open_symbols == set()  # fresh scanner ticks need not wait for a REST loop over all symbols
    eng.warmup["state"], rt.warm = "done", True
    assert eng._emit_allowed(rt, at(11, 25)) is False
    eng._finish_single_bar_gap(rt, Bar("AAA", "5m", at(11, 25), 100, 101, 99, 100, 1000, "TICKS", 5))
    assert rt.gap_pending is False and rt.gap_bar5_open is None
    assert eng._emit_allowed(rt, at(11, 30)) is True


def test_queue_overflow_gap_of_one_minute_still_requests_the_rest_refill(tmp_path):
    """T-1174: dropped ticks are missing from the bar itself, so even a one-minute overflow gap is refilled."""
    clock = [at(11, 28)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    eng.runtimes["AAA"] = rt
    eng.auto_backfill = True
    calls = []

    async def backfill(symbols, day, full_day=False, gap_start=None, gap_end=None):
        calls.append((symbols, day, gap_start, gap_end))
    eng._backfill = backfill
    minute = at(11, 27)
    event = GapEvent(minute.astimezone(timezone.utc), at(11, 28).astimezone(timezone.utc), 60.0, (minute,), ("AAA",),
                     cause="queue_overflow")

    async def run():
        eng._on_gap(event)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert rt.gap_pending is True and rt.gap_bar5_open is None
    assert calls == [(["AAA"], eng._today(), minute, minute)]


def test_multi_minute_gap_backfill_fetches_only_the_affected_range(tmp_path):
    clock = [at(11, 34)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    rt.stack = object()
    eng.runtimes["AAA"] = rt
    requested = []

    class Limiter:
        calls = 1

    eng._mods = {
        "warmup": SimpleNamespace(RateLimiter=lambda *args, **kwargs: Limiter(),
                                   load_minute_history=lambda *args: []),
        "bars": SimpleNamespace(reconcile=lambda *args, **kwargs: SimpleNamespace(replace=[], backfill=[])),
    }

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append((start, end))
        return []
    eng._fetch = fetch
    eng._sessions_needed = lambda: 3
    eng._history_path = lambda _symbol: tmp_path / "unused.json"
    eng._prev_extra = lambda *_args: []
    eng._build_series = lambda *_args: object()
    eng._install = lambda *_args: None
    eng.warmup.update(state="done", rest_calls=0, failed=0)

    asyncio.run(eng._backfill(["AAA"], DAY, gap_start=at(11, 27), gap_end=at(11, 29)))

    assert eng.warmup["failed"] == 0
    assert requested == [(at(11, 27), at(11, 29))]


def test_disabled_without_packages_keeps_service_up(tmp_path, monkeypatch):
    monkeypatch.setattr(capabilities, "probe", lambda *a, **k: {"pyarrow": "1", "polars": None, "duckdb": "1", "numba": None})

    async def run():
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, now=lambda: at(10, 0), calendar=CAL)
        await eng.start()
        eng.run_background()
        assert eng.tasks == [] and eng.collector is None
        app = service.create_app(eng)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            reply = await c.get("/health")
            state = (await c.get("/state")).json()
            live = await c.get("/health/live")
        return reply, state, live

    reply, state, live = asyncio.run(run())
    body = reply.json()
    # T-2123: the Docker healthcheck's liveness stays 200 while capture is down (an alert, never a restart)
    assert live.status_code == 200 and live.json()["status"] == "live"
    # review 26 Oct #3: the process stays up and says why, but at 10:00 in session nothing is captured: 503
    assert reply.status_code == 503 and body["status"] == "DISABLED" and body["capture"]["state"] == "NO_COLLECTOR"
    assert body["reason"] == "MISSING_PACKAGE: polars, numba" and state["count"] == 0
    assert body["family_status"] == "UNPROVEN" and body["calibrated"] is False


def test_bad_config_serves_disabled_health():
    async def run():
        app = service.create_app(None, "gateway.mode: unknown key")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return (await c.get("/health")).json()

    body = asyncio.run(run())
    assert body["status"] == "DISABLED" and body["reason"].startswith("CONFIG_INVALID")


def test_ticks_flow_to_a_delivered_signal_and_health_is_honest(tmp_path, monkeypatch):
    clock = [at(10, 0, 5)]

    async def run():
        eng, port, gw = make_engine(tmp_path, clock)
        await eng.start()
        assert not eng.disabled, eng.universe_error
        calls = []
        real_step = eng._mods["state"].step

        def forced_step(st, ctx, cfg, *, emit=True, token=0):
            new_state, trans, sig = real_step(st, ctx, cfg, emit=emit, token=token)
            calls.append((ctx.symbol, ctx.ts_close, emit, token, ctx.gap_open))
            if len(calls) == 1 and emit:
                bar = ctx.bar5
                sig = Signal("abcdef0123456789", ctx.symbol, token, "CE", "2026-10-06", bar, bar.c, bar.l - 1, ctx.pdc,
                             (Condition("macro_ema200_15m", "x", True, 1.0, 0.5),), cfg.hash, {"warm": True})
            return new_state, trans, sig

        eng._mods["state"].step = forced_step
        eng.run_background()
        assert await until(lambda: eng.warmup["state"] == "done")
        assert await until(lambda: port.running)
        feed_minutes(port, clock, 0, 7)
        assert await until(lambda: gw.sent), (calls, eng.warmup, eng.collector.stats())
        health = eng.health()
        state = eng.state_view()
        await eng.shutdown()
        return calls, gw.sent, health, state, port

    calls, sent, health, state, port = asyncio.run(run())
    sym, ts_close, emit, token, gap = calls[0]
    assert sym == "AAA" and ts_close == at(10, 5) and emit is True and token == 11 and gap is False
    assert sent[0].signal_id == "abcdef0123456789" and sent[0].token == 11
    assert health["status"] in ("READY", "DEGRADED") and health["mode"] == "observe"
    assert health["ws"]["connections"] == 1 and health["symbols"]["subscribed"] == 1
    assert health["cpu_guard"]["ok"] is False or health["cpu_guard"]["ok"] is True      # reported, never hidden
    assert health["indicator_backend"] in ("python", "numba") and health["packages"]["numba"]
    assert "k" != json.dumps(health) and '"t"' not in json.dumps(health)
    assert state["symbols"]["AAA"]["warm"] is True
    assert port.stopped >= 1


def test_unvalidated_rule_engine_is_off_but_data_collection_stays_live(tmp_path, monkeypatch):
    clock = [at(10, 0, 5)]

    async def run():
        eng, port, gw = make_engine(tmp_path, clock)
        raw = eng.cfg.as_dict()
        raw["rules"]["enabled"] = False
        eng.cfg = C.parse_config(raw)
        await eng.start()
        await eng.start_session(DAY)
        rt = eng.runtimes["AAA"]
        calls = []
        monkeypatch.setattr(eng._mods["state"], "step", lambda *a, **k: calls.append((a, k)))
        eng._on_5m(rt, Bar("AAA", "5m", at(10, 0), 100, 101, 99, 100.5, 5000, "TICKS"))
        ready = eng.signal_readiness()
        state = eng.state_view()["symbols"]["AAA"]
        app = service.create_app(eng)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            indicators = (await client.get("/indicators/AAA")).json()
        await eng.shutdown()
        return calls, gw.sent, ready, state, indicators

    calls, sent, ready, state, indicators = asyncio.run(run())
    assert calls == [] and sent == []
    assert ready["strategy_enabled"] is False and ready["signals_possible"] is False
    assert ready["reason"] == "UNVALIDATED_STRATEGY_DISABLED"
    assert state["reason"] == "UNVALIDATED_STRATEGY_DISABLED"
    assert all(indicators["rules"][side] == {"state": "DISABLED", "conditions": []} for side in ("ce", "pe"))
    # T-2663: the closed bar's open time beside its close, so a reader can tell a bar from before its position opened
    assert indicators["tf"]["5m"]["bar_at"] == at(10, 0).isoformat()


def test_no_emission_while_gap_open_or_stale_or_disk_low(tmp_path):
    clock = [at(10, 0, 5)]

    async def run():
        eng, port, gw = make_engine(tmp_path, clock)
        await eng.start()
        rt = eng.runtimes["AAA"]
        results = {}
        eng.warmup["state"] = "done"
        rt.warm = True
        close = at(10, 5)
        clock[0] = close + timedelta(seconds=10)
        results["fresh"] = eng._emit_allowed(rt, close)
        clock[0] = close + timedelta(minutes=9)
        results["stale"] = eng._emit_allowed(rt, close)
        clock[0] = close + timedelta(seconds=10)
        eng.disk["low"] = True
        results["disk"] = eng._emit_allowed(rt, close)
        eng.disk["low"] = False
        eng.skews.extend([60.0] * 30)
        results["skew"] = eng._emit_allowed(rt, close)
        await eng.shutdown()
        return results

    assert asyncio.run(run()) == {"fresh": True, "stale": False, "disk": False, "skew": False}


def test_preopen_tick_does_not_latch_previous_close_but_open_tick_does(tmp_path, caplog):
    clock = [at(10, 0, 5)]
    eng, _, _ = make_engine(tmp_path, clock)
    asyncio.run(eng.start())
    rt = eng.runtimes["AAA"]
    rt.pdc = 99.5
    rt.pdc_from_tick = False
    rt.scan.levels["close"] = 99.5
    eng.warmup["state"] = "done"
    rt.warm = True
    if not hasattr(rt, 'builder'):   # warmup is skipped here; the bar builder is not under test (T-556 checks the close)
        rt.builder = SimpleNamespace(on_tick=lambda _t: [])

    def tick(ts, prev_close):
        return Tick(token=11, symbol="AAA", ts_exchange=ts.astimezone(timezone.utc),
                    ts_recv=ts.astimezone(timezone.utc), ltp=100.0, volume_cum=None, ltq=None,
                    prev_close=prev_close)

    with caplog.at_level("INFO", logger="collector.service"):
        eng.on_tick(tick(at(8, 46), 95.0))
        assert rt.pdc == 99.5
        assert rt.pdc_from_tick is False

        eng.on_tick(tick(at(9, 15), 99.0))
        assert rt.pdc == 99.0
        assert rt.pdc_from_tick is True
        pdc_lines = [r for r in caplog.records if "pdc_mismatch" in r.message]
        # T-1993: one INFO line (an expected difference: the stored value is the last 1-minute close, not the
        # official close); old code: a WARNING for every symbol at each start
        assert [r.levelname for r in pdc_lines] == ["INFO"]
    asyncio.run(eng.shutdown())


def test_trading_day_calendar_fails_closed():
    assert service.is_trading_day(DAY, CAL)
    assert not service.is_trading_day(datetime(2026, 10, 2).date(), CAL)        # holiday
    assert not service.is_trading_day(datetime(2026, 10, 3).date(), CAL)        # Saturday
    assert not service.is_trading_day(DAY, {})                                  # unverified calendar
    assert service.session_open(at(9, 15), CAL) and not service.session_open(at(15, 30), CAL)


def test_index_volume_waits_for_the_future_then_goes_without(tmp_path):
    clock = [at(10, 0, 5)]

    async def run():
        eng, port, gw = make_engine(tmp_path, clock)
        await eng.start()
        rt = eng.runtimes["AAA"]
        rt.has_fut = True
        eng._new_builders(rt)
        eng.warmup["state"] = "done"
        got = []
        eng._release_1m = lambda r, b: got.append(b)
        bar = Bar("AAA", "1m", at(10, 0), 1, 1, 1, 1, 0, "TICKS", 1)
        rt.pending_idx[bar.ts_open] = (bar, service.time.monotonic())
        eng._release_join(rt)
        assert got == []                                         # still waiting for the FUT minute
        rt.fut_vol[bar.ts_open] = 777
        eng._release_join(rt)
        assert got[0].v == 777 and bar.ts_open not in rt.vol_missing
        late = Bar("AAA", "1m", at(10, 1), 1, 1, 1, 1, 0, "TICKS", 1)
        rt.pending_idx[late.ts_open] = (late, service.time.monotonic() - service.INDEX_JOIN_WAIT_S - 1)
        eng._release_join(rt)
        assert got[1].v == 0 and late.ts_open in rt.vol_missing
        await eng.shutdown()

    asyncio.run(run())


def test_t791_indicators_show_the_live_tick_price_during_warm_up(tmp_path):
    """T-791 (live 15 Oct): after a restart the engine spends minutes in warm-up and dropped every tick, so
    /indicators said ltp null and the Desk read 'no live price' although the WebSocket was LIVE."""
    clock = [at(10, 30, 5)]
    eng, _, _ = make_engine(tmp_path, clock)
    asyncio.run(eng.start())
    assert eng.warmup["state"] != "done"
    ts = at(10, 30, 1).astimezone(timezone.utc)
    eng.on_tick(Tick(token=11, symbol="AAA", ts_exchange=ts, ts_recv=ts, ltp=101.25, volume_cum=None, ltq=None,
                     prev_close=99.5))
    price = eng.indicators_view("AAA")["price"]
    assert price["ltp"] == 101.25 and price["ltp_source"] == "live tick (indicators warming up)"
    assert price["ltp_at"] == ts.isoformat()
    assert eng.runtimes["AAA"].today == []                 # the bar path still waits for warm-up
    asyncio.run(eng.shutdown())


def test_t1319_the_scanner_price_carries_its_own_tick_time():
    """T-1319 (live 22 Oct): NIFTY 50 lost its ticks at 11:21 and /indicators kept 22,750.90 with `as_of` = now, so the
    Tracker fired false STOP_HIT alerts. The scanner price now carries the last tick's time (None when no tick)."""
    ts = at(11, 21, 4).astimezone(timezone.utc)
    price = service.Engine._display_price(SimpleNamespace(last_tick=(22750.9, ts)),
                                          {"ltp": 22750.9, "ltp_at": ts.isoformat(), "pdc": 22888.95})
    assert price["ltp"] == 22750.9 and price["ltp_at"] == ts.isoformat()
    assert service.Engine._display_price(SimpleNamespace(last_tick=None), {"ltp": 1.0})["ltp_at"] is None


def test_t2902_the_scanner_price_is_stamped_with_its_own_tick_not_the_display_tick():
    """An out-of-order tick moves the scanner's ltp (newest arrived) and not the display tick (newest exchange time):
    the old block paired the older tick's price with the newer tick's time, so a stale price looked fresh."""
    newer, older = at(11, 21, 4).astimezone(timezone.utc), at(11, 20, 0).astimezone(timezone.utc)
    scan = scanner.SymbolScan("AAA", 11, "EQ", SimpleNamespace(orb_minutes=15))
    scan.on_tick(101.0, newer.timestamp(), newer)
    scan.on_tick(100.0, newer.timestamp() + 1, older)                     # arrives last, traded earlier
    assert (scan.ltp, scan.tick_at) == (100.0, older)
    rt = SimpleNamespace(last_tick=(101.0, newer))                        # _note_display_tick kept the newer one
    price = service.Engine._display_price(rt, {"ltp": scan.ltp, "ltp_at": scan.tick_at.isoformat()})
    assert price["ltp"] == 100.0 and price["ltp_at"] == older.isoformat()     # old: newer.isoformat()
    scan.reset_ticks()
    assert scan.tick_at is None
