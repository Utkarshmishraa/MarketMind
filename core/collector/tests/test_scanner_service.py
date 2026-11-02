"""R-088 / T-310 / T-311 / T-312: the engine's GET /scanner and GET /indicators/{symbol} on a fixture engine (FakeTicker, no Kite),
the pre-filter wiring and the tick-previous-close preference."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

from collector import capabilities, config as C, service
from collector.store import safe_symbol
from collector.tests.fake_ticker import FakeTicker, kite_tick
from collector.tests.test_service import CAL, FakeGateway, at, until

IST = timezone(timedelta(hours=5, minutes=30))
HISTORY_DAYS = ("2026-09-29", "2026-09-30", "2026-10-01", "2026-10-05")        # 10-02 is a holiday in CAL: 10-05 is the previous day


def write_history(path, symbol, token, kind, base=100.0):
    candles = []
    for day in HISTORY_DAYS:
        for i in range(375):
            t = datetime.fromisoformat(f"{day}T09:15:00+05:30") + timedelta(minutes=i)
            px = base + (i % 10) * base * 0.001
            candles.append([t.isoformat(), px, px + base * 0.002, px - base * 0.002, px, 1000 if kind == "STOCK" else 0])
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{safe_symbol(symbol)}.json").write_text(json.dumps(
        {"symbol": symbol, "kind": kind, "instrument_token": token, "candles": candles}), encoding="utf-8")


def make_cfg(tmp_path, **scanner):
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    raw["rules"]["enabled"] = True  # scanner contract tests explicitly inspect rule diagnostics
    raw["scanner"].update(scanner)
    cfg = C.parse_config(raw)
    assert cfg.rules.enabled is True
    return cfg


def make_engine(tmp_path, clock, **scanner):
    hist = tmp_path / "hist"
    write_history(hist, "AAA", 11, "STOCK")
    write_history(hist, "NIFTY 50", 12, "INDEX", base=22000.0)
    port = FakeTicker()
    eng = service.Engine(make_cfg(tmp_path, rvol_min_sessions=3, **scanner), mia_root=tmp_path, port=port,
                         credentials=lambda: ("k", "t"), now=lambda: clock[0], gateway=FakeGateway(), history_dir=hist,
                         calendar=CAL, auto_backfill=False,
                         collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01, "in_session": lambda e: True})
    return eng, port


def feed(port, clock, minutes, start=(9, 15)):
    """One tick per minute from 09:15: AAA climbs from 100.2 (previous close 99.5), NIFTY 50 sits above its previous close."""
    for i in range(minutes):
        ts = at(start[0], start[1], 30) + timedelta(minutes=i)
        clock[0] = ts + timedelta(seconds=1)
        port.push([kite_tick(11, ts, 100.2 + i * 0.03, volume=5000 + i * 100, prev_close=99.5),
                   kite_tick(12, ts, 22100.0 + i, prev_close=22050.0)])


async def started(tmp_path, clock, minutes=66, spy=None, **scanner):
    eng, port = make_engine(tmp_path, clock, **scanner)
    await eng.start()
    assert not eng.disabled, eng.universe_error
    if spy is not None:
        real = eng._mods["state"].step

        def wrapped(st, ctx, cfg, *, emit=True, token=0):
            spy.append(ctx)
            return real(st, ctx, cfg, emit=emit, token=token)
        eng._mods["state"].step = wrapped
    eng.run_background()
    assert await until(lambda: eng.warmup["state"] == "done")
    assert await until(lambda: port.running)
    feed(port, clock, minutes)
    assert await until(lambda: eng.runtimes["AAA"].scan.tracker.n_1m >= minutes - 2), eng.runtimes["AAA"].scan.tracker.n_1m
    eng.health = lambda: {"status": "READY", "reason": "OK"}           # the cpu guard / disk state of the test machine is not under test
    return eng, port


def run_engine(tmp_path, body, minutes=66, spy=None, **scanner):
    clock = [at(9, 0, 5)]

    async def go():
        eng, port = await started(tmp_path, clock, minutes, spy, **scanner)
        try:
            return await body(eng)
        finally:
            await eng.shutdown()
    return asyncio.run(go())


async def get(app, url):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(url)


# --- GET /scanner ---------------------------------------------------------------------------------------------------------------------
def test_scanner_contract_and_values(tmp_path):
    async def body(eng):
        reply = await get(service.create_app(eng), "/scanner")
        return reply.status_code, reply.json(), eng.runtimes["AAA"]

    status, p, rt = run_engine(tmp_path, body)
    assert status == 200
    assert list(p) == ["as_of", "session_open", "mode", "thresholds", "universe", "ticking", "stale", "reason", "context", "counts",
                       "rising", "falling", "breakouts", "breakdowns", "computed_at", "served_at"]   # T-1771
    assert p["stale"] is False and p["reason"] is None and p["mode"] == "observe" and p["session_open"] is True
    assert p["thresholds"] == {"min_move_pct": 0.5, "strong_move_pct": 2.0, "gap_min_pct": 0.5, "orb_minutes": 15,
                               "confirm_on_close": True, "top_n": 15, "prefilter": {"enabled": True, "require_tag": False}}
    assert p["universe"] == 1 and p["ticking"] == 1                                    # the index is not part of the universe
    assert p["counts"] == {"rising": 1, "falling": 0, "flat": 0, "breakout": 1, "breakdown": 0}
    assert p["falling"] == [] and p["breakouts"] == ["AAA"] and p["breakdowns"] == []
    row = p["rising"][0]
    assert list(row) == ["symbol", "instrument_token", "ltp", "pdc", "change_pct", "change_abs", "strong", "gap_pct", "pdh", "pdl",
                         "day_high", "day_low", "orb", "rel_volume", "tag", "tags", "level_state", "prefilter", "tick_age_s"]   # T-1116: level_state
    assert row["symbol"] == "AAA" and row["instrument_token"] == 11
    assert row["pdc"] == 99.5                                                          # the tick's previous close wins over the stored 100.4
    assert row["pdh"] == pytest.approx(100.9 + 0.2) and row["pdl"] == pytest.approx(99.8)
    assert row["ltp"] == pytest.approx(100.2 + 65 * 0.03) and row["change_pct"] == pytest.approx((row["ltp"] - 99.5) / 99.5 * 100, abs=0.01)
    assert row["gap_pct"] == pytest.approx((100.2 - 99.5) / 99.5 * 100, abs=0.02)
    assert row["orb"]["formed"] is True and row["orb"]["high"] is not None
    assert "BREAKOUT_PDH" in row["tags"] and "ORB_UP" in row["tags"] and "GAP_UP" in row["tags"] and row["tag"] == "BREAKOUT_PDH"
    assert row["prefilter"] == {"ce": True, "pe": False} and 0 <= row["tick_age_s"] < 5
    assert row["rel_volume"] is not None and row["rel_volume"] > 0                    # 4 stored sessions >= rvol_min_sessions 3
    ctx = p["context"]
    assert [c["symbol"] for c in ctx] == ["NIFTY 50"] and ctx[0]["pdc"] == 22050.0 and ctx[0]["change_pct"] > 0
    assert ctx[0]["pdh"] == pytest.approx(22000.0 + 9 * 22.0 + 44.0) and ctx[0]["pdl"] == pytest.approx(22000.0 - 44.0)   # T-772
    assert rt.pdc == 99.5 and rt.pdc_from_tick is True


def test_scanner_is_stale_not_an_error_when_degraded_or_disabled(tmp_path, monkeypatch):
    async def body(eng):
        eng.health = lambda: {"status": "DEGRADED", "reason": "WEBSOCKET_DISCONNECTED"}
        degraded = (await get(service.create_app(eng), "/scanner")).json()
        return degraded

    p = run_engine(tmp_path, body)
    assert p["stale"] is True and p["reason"] == "DEGRADED: WEBSOCKET_DISCONNECTED"
    assert p["rising"] == [] and p["falling"] == [] and p["context"] == [] and p["breakouts"] == [] and p["universe"] == 1

    monkeypatch.setattr(capabilities, "probe", lambda *a, **k: {"pyarrow": "1", "polars": None, "duckdb": "1", "numba": None})

    async def disabled():
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, now=lambda: at(10, 0), calendar=CAL)
        await eng.start()
        app = service.create_app(eng)
        return await get(app, "/scanner"), await get(app, "/indicators/AAA")

    scan, ind = asyncio.run(disabled())
    assert scan.status_code == 200 and scan.json()["stale"] is True and scan.json()["reason"].startswith("DISABLED")
    assert scan.json()["rising"] == [] and ind.status_code == 404


def test_scanner_disabled_by_config_answers_stale(tmp_path):
    async def body(eng):
        return (await get(service.create_app(eng), "/scanner")).json()

    p = run_engine(tmp_path, body, enabled=False)
    assert p["stale"] is True and p["reason"] == "SCANNER_DISABLED" and p["rising"] == []


def test_invalid_config_serves_a_stale_scanner():
    async def go():
        return await get(service.create_app(None, "scanner.top_n: out of range"), "/scanner")

    reply = asyncio.run(go())
    body = reply.json()
    assert reply.status_code == 200 and body["stale"] is True and body["reason"].startswith("DISABLED: CONFIG_INVALID")


# --- GET /indicators/{symbol} ---------------------------------------------------------------------------------------------------------------
def test_indicators_contract_values_and_no_state_mutation(tmp_path):
    async def body(eng):
        rt = eng.runtimes["AAA"]
        before = (rt.state.state, rt.state.side, rt.state.signals_today, rt.state.touch_extreme, len(rt.today), rt.pdc)
        app = service.create_app(eng)
        reply = await get(app, "/indicators/aaa")
        again = await get(app, "/indicators/AAA")
        after = (rt.state.state, rt.state.side, rt.state.signals_today, rt.state.touch_extreme, len(rt.today), rt.pdc)
        return reply, again, before, after, rt

    reply, again, before, after, rt = run_engine(tmp_path, body)
    assert reply.status_code == 200 and again.json() == reply.json() and before == after       # read-only: evaluate() is pure
    d = reply.json()
    assert list(d) == ["symbol", "instrument_token", "as_of", "warm", "price", "tf", "rules", "prefilter", "indicator_backend"]
    assert d["symbol"] == "AAA" and d["instrument_token"] == 11 and d["as_of"].endswith("+05:30")
    assert set(d["warm"]) == {"5m", "15m", "60m"} and all(isinstance(v, bool) for v in d["warm"].values())
    assert d["warm"]["5m"] is False                                                           # 300 stored 5m bars < 3 x EMA200
    # T-1319: the scanner price carries its own last tick time (None when no tick yet)
    assert list(d["price"]) == ["ltp", "pdc", "pdh", "pdl", "change_pct", "gap_pct", "tag", "tags", "ltp_at"]
    assert d["price"]["pdc"] == 99.5 and d["price"]["tag"] == "BREAKOUT_PDH"
    assert list(d["tf"]["5m"]) == ["close", "ema9", "ema21", "ema44", "ema200", "rsi14", "atr14", "vol_ma20", "vwap", "bar_at"]
    assert list(d["tf"]["15m"]) == ["close", "ema200", "rsi14", "atr14", "bar_at"] and list(d["tf"]["60m"]) == ["close", "rsi14", "bar_at"]   # T-2663: + each bar's open time
    assert d["tf"]["5m"]["close"] is not None and d["tf"]["5m"]["ema44"] is not None and d["tf"]["5m"]["rsi14"] is not None
    assert d["tf"]["5m"]["vwap"] is not None and 99.0 < d["tf"]["5m"]["vwap"] < 103.0
    expected_vwap = sum((b.h + b.l + b.c) / 3 * b.v for b in rt.today if b.v) / sum(b.v for b in rt.today if b.v)
    assert d["tf"]["5m"]["vwap"] == pytest.approx(expected_vwap, abs=1e-3)
    for side in ("ce", "pe"):
        r = d["rules"][side]
        assert r["state"] == "WATCH" and len(r["conditions"]) == 12
        assert all(list(c) == ["id", "label", "ok", "value"] for c in r["conditions"])
        assert r["conditions"][-1]["id"] == "prefilter" and {c["id"] for c in r["conditions"]} >= {"macro_ema200_15m", "pdc", "window"}
    ce = {c["id"]: c for c in d["rules"]["ce"]["conditions"]}
    pe = {c["id"]: c for c in d["rules"]["pe"]["conditions"]}
    assert ce["prefilter"]["ok"] is True and pe["prefilter"]["ok"] is False and ce["pdc"]["ok"] is True and pe["pdc"]["ok"] is False
    assert ce["macro_ema200_15m"]["ok"] is None                                                # EMA200 unavailable: unknown = null
    assert d["prefilter"] == {"enabled": True, "ce": True, "pe": False} and d["indicator_backend"] in ("python", "numba")


def test_indicators_validation_and_unknown_symbol(tmp_path):
    async def body(eng):
        app = service.create_app(eng)
        return {u: await get(app, u) for u in ("/indicators/NOPE", "/indicators/bad%20sym", "/indicators/A%2FB", "/indicators/NIFTY%2050",
                                               "/indicators/" + "A" * 41, "/indicators/M&M", "/indicators/A%20%20B",
                                               "/indicators/" + "AB%20" * 13 + "AB")}

    r = run_engine(tmp_path, body, minutes=3)
    assert r["/indicators/NOPE"].status_code == 404 and r["/indicators/NOPE"].json()["error"] == "UNKNOWN_SYMBOL"
    for u in ("/indicators/A%20%20B", "/indicators/" + "A" * 41, "/indicators/" + "AB%20" * 13 + "AB"):
        assert r[u].status_code == 422 and r[u].json()["error"] == "INVALID_SYMBOL"
    # T-850: index runtimes are keyed "NIFTY 50"; the old [A-Z0-9&-] rule refused every index (the Trades spot gap)
    nifty = r["/indicators/NIFTY%2050"]
    assert nifty.status_code == 200 and nifty.json()["symbol"] == "NIFTY 50" and nifty.json()["price"]["ltp"] is not None
    assert r["/indicators/bad%20sym"].status_code == 404                                        # valid shape, unknown here
    assert r["/indicators/A%2FB"].status_code in (404, 422)
    assert r["/indicators/M&M"].status_code == 404                                              # valid characters, unknown here


# --- pre-filter wiring (T-312) -----------------------------------------------------------------------------------------------------------------
def test_state_machine_receives_the_closed_bar_prefilter(tmp_path):
    spy = []

    async def body(eng):
        return None

    run_engine(tmp_path, body, spy=spy)
    ctxs = [c for c in spy if c.symbol == "AAA"]
    assert ctxs and all(c.prefilter is not None and c.prefilter["enabled"] is True for c in ctxs)
    last = ctxs[-1].prefilter
    assert last["ce"] is True and last["pe"] is False and last["change_pct"] > 0.5 and last["min_move_pct"] == 0.5
    assert last["tag"] in ("BREAKOUT_PDH", "ORB_UP")
    assert abs(last["change_pct"] - (ctxs[-1].bar5.c - 99.5) / 99.5 * 100) < 1e-6              # closed 5m bar vs the tick previous close


def test_prefilter_can_be_disabled_by_config(tmp_path):
    spy = []

    async def body(eng):
        return (await get(service.create_app(eng), "/indicators/AAA")).json()

    raw_cfg = {"prefilter": {"enabled": False, "min_move_pct": None, "require_tag": False}}
    d = run_engine(tmp_path, body, minutes=30, spy=spy, **raw_cfg)
    assert d["prefilter"]["enabled"] is False and all(c["id"] != "prefilter" for c in d["rules"]["ce"]["conditions"])
    assert all(c.prefilter["enabled"] is False for c in spy if c.symbol == "AAA")


def test_health_reports_scanner_coverage(tmp_path):
    async def body(eng):
        del eng.health
        return eng.health()

    h = run_engine(tmp_path, body, minutes=10)
    sc = h["scanner"]
    assert sc["stocks"] == 1 and sc["with_pdh_pdl"] == 1 and sc["with_pdc"] == 1 and sc["with_rvol_profile"] == 1
    assert sc["prefilter_enabled"] is True and sc["prefilter_require_tag"] is False and sc["stale_prev_session"] == 0


def test_stale_stored_history_gives_unknown_levels_not_wrong_ones(tmp_path):
    """The stored history ends at 10-01 while the previous trading day is 10-05: PDH/PDL unknown (null), PDC still from the tick."""
    clock = [at(9, 0, 5)]

    async def go():
        global HISTORY_DAYS
        saved = HISTORY_DAYS
        HISTORY_DAYS = saved[:3]
        try:
            eng, port = await started(tmp_path, clock, 20)
        finally:
            HISTORY_DAYS = saved
        try:
            payload = eng.scanner_payload()
            del eng.health
            return payload, eng.health()
        finally:
            await eng.shutdown()

    p, h = asyncio.run(go())
    row = p["rising"][0]
    assert row["pdh"] is None and row["pdl"] is None and row["pdc"] == 99.5 and row["tag"] != "INSIDE"
    assert row["prefilter"]["ce"] is True                                                        # no tag required: unaffected
    assert h["scanner"]["stale_prev_session"] == 1 and h["scanner"]["with_pdh_pdl"] == 0


def test_t847_two_stale_instruments_do_not_blank_the_scanner(tmp_path):
    """T-847 (live 16 Oct 12:34): DEGRADED only by per-instrument data served the empty stale payload, so NIFTY's
    PDH/PDL vanished from the premarket plan. Now the other rows and the index context stay; the stale names are listed."""
    async def body(eng):
        eng.health = lambda: {"status": "DEGRADED", "reason": "INSTRUMENT_DATA: ZZZ=STALE, YYY=STALE"}
        partial = (await get(service.create_app(eng), "/scanner")).json()
        eng.health = lambda: {"status": "DEGRADED", "reason": "INSTRUMENT_DATA: AAA=STALE; WEBSOCKET_DISCONNECTED"}
        mixed = (await get(service.create_app(eng), "/scanner")).json()
        return partial, mixed

    partial, mixed = run_engine(tmp_path, body)
    assert partial["stale"] is False and partial["reason"].startswith("PARTIAL: INSTRUMENT_DATA")
    assert partial["stale_instruments"] == ["YYY", "ZZZ"]
    assert [c["symbol"] for c in partial["context"]] == ["NIFTY 50"] and partial["context"][0]["pdh"] is not None
    assert [r["symbol"] for r in partial["rising"]] == ["AAA"]
    assert mixed["stale"] is True and mixed["context"] == [] and mixed["rising"] == []   # any other problem: all stale


def test_t847_partial_problems_parses_the_health_reason():
    from collector import scanner as S
    assert S.partial_problems("INSTRUMENT_DATA: ATHERENERG=STALE, JSWSTEEL=STALE") == (["ATHERENERG", "JSWSTEEL"], False)
    # T-862: the warm-up alone, or with stale instruments, is a partial problem (old code: None, the whole scanner blank)
    assert S.partial_problems("INSTRUMENT_DATA: A=STALE; WARMUP: running") == (["A"], True)
    assert S.partial_problems("WARMUP: loading history") == ([], True)
    assert S.partial_problems("INSTRUMENT_DATA: A=STALE; WEBSOCKET_DISCONNECTED") is None
    assert S.partial_problems("") is None and S.partial_problems(None) is None
    out = S.without_symbols({"context": [{"symbol": "A", "pdh": 2, "ltp": 1}, {"symbol": "B"}], "rising": [{"symbol": "A"}]},
                            ["A"], reason="PARTIAL: x")
    # T-847: an index context row keeps its previous-session levels with every live field empty (old code: removed)
    assert out["context"][0]["symbol"] == "A" and out["context"][0]["pdh"] == 2 and out["context"][0]["ltp"] is None
    assert out["context"][1] == {"symbol": "B"} and out["rising"] == [] and out["stale_instruments"] == ["A"]


def test_t847_t862_stale_index_and_warmup_keep_the_index_levels(tmp_path):
    """Live 16 Oct 14:58-15:01 after a restart: 'INSTRUMENT_DATA: NIFTY 50=STALE; WARMUP: backfilling today' served an
    empty context, so NIFTY's PDH / PDL vanished for 17+ minutes. Now NIFTY keeps its levels row (live fields empty)."""
    async def body(eng):
        eng.health = lambda: {"status": "DEGRADED", "reason": "INSTRUMENT_DATA: NIFTY 50=STALE"}
        index = (await get(service.create_app(eng), "/scanner")).json()
        eng.health = lambda: {"status": "DEGRADED", "reason": "INSTRUMENT_DATA: NIFTY 50=STALE; WARMUP: backfilling today"}
        warming = (await get(service.create_app(eng), "/scanner")).json()
        eng.health = lambda: {"status": "DEGRADED", "reason": "WARMUP: loading history; WEBSOCKET_DISCONNECTED"}
        mixed = (await get(service.create_app(eng), "/scanner")).json()
        return index, warming, mixed

    index, warming, mixed = run_engine(tmp_path, body)
    for p in (index, warming):
        nifty = next(c for c in p["context"] if c["symbol"] == "NIFTY 50")
        assert nifty["pdh"] is not None and nifty["ltp"] is None and nifty["tags"] == []
    assert index["stale"] is False and index["stale_instruments"] == ["NIFTY 50"]
    assert warming["stale"] is True and warming["warming"] is True and warming["reason"].startswith("PARTIAL: ")
    assert mixed["stale"] is True and mixed["context"] == []                              # any other problem: all stale
