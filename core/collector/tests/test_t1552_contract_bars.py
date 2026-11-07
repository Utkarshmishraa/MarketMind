"""T-1552 / T-1553 stage 3: the engine builds 1m bars for a LEASED option contract (back-fill once, then the stream),
serves them at /bars/{token}?leased=true in bar_source's contract, and decisions' stream path gives exactly the
history path's candles on a fixture day (falling back to history where the engine cannot prove a window).
Fixture data only (a fake history fetch, generated ticks): no Kite, no network, no order API."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

pytest.importorskip("fastapi")

from ideas import bar_source
from ideas.candles import Candle
from collector import bars, config as C, service, warmup
from collector.collector import Collector, GapEvent, Universe
from collector.spool import SpoolWriter
from collector.types import Bar, Tick
from shared.observability.service_token import HEADER, REFUSAL, read_token, service_headers

try:
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_watch_ticks import WatchTicker

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
CAL = {"year": 2026, "sources": ["x"], "holidays": [], "special_sessions_pending_times": []}
CE, SYM = 12001, "NIFTY26OCT24500CE"


def at(h, m, s=0):
    return datetime(2026, 10, 26, h, m, s, tzinfo=IST)


def history_1m(count=75):
    """The fixture day's Kite 1m candles of the contract from 09:15: (open time, o, h, l, c, v)."""
    out = []
    for i in range(count):
        o = 100 + (i % 7) * 0.5
        out.append((at(9, 15) + timedelta(minutes=i), o, o + 1.0, o - 0.5, o + 0.25, 1000 + 10 * i))
    return out


def ticks_for(rows):
    """Ticks that rebuild ``rows`` exactly: O, H, L, C at seconds 1-4, the cumulative volume reaching each minute's V."""
    out, cum = [], 50_000
    for ts, o, h, l, c, v in rows:
        for k, (sec, px) in enumerate(((1, o), (2, h), (3, l), (4, c))):
            t = (ts + timedelta(seconds=sec)).astimezone(UTC)
            out.append(Tick(CE, SYM, t, t, px, cum + v * (k + 1) // 4, 1, 99.0))
        cum += v
    return out


def make(tmp_path, now, backfill=True, fetch=None):
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    raw["leases"]["backfill"] = backfill
    clock = [now]
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL,
                         auto_backfill=True, fetch=fetch)
    eng._mods = {"bars": bars, "warmup": warmup}
    eng.warmup["state"] = "done"
    port = WatchTicker()
    eng.collector = Collector(eng.cfg, port, SpoolWriter(tmp_path / "spool", fsync_every_s=0),
                              Universe({"AAA": 11}, {}, {"AAA": "STOCK"}), clock=lambda: clock[0].timestamp(),
                              in_session=lambda e: True)
    eng.collector.on_bar_lease_end = eng._on_bar_lease_end
    eng.collector._state = "connected"
    return eng, clock


def feed(eng, ticks):
    for t in ticks:
        eng.on_tick(t)


def hist_fetch(rows):
    async def fetch(token, symbol, start, end):
        fetch.calls.append((token, start, end))
        return [Bar(symbol, "1m", ts, o, h, l, c, v, "HIST", 0) for ts, o, h, l, c, v in rows if start <= ts <= end]
    fetch.calls = []
    return fetch


async def call(eng, method, path, headers=None, **kw):
    """Like the decisions service (stream_leases): every request carries the machine's service token unless the test
    passes its own headers."""
    app = service.create_app(eng)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await getattr(c, method)(path, headers=service_headers() if headers is None else headers, **kw)


def bars_body(eng, **params):
    reply = asyncio.run(call(eng, "get", f"/bars/{CE}", params=params))
    return reply.status_code, reply.json()


def test_leased_contract_bars_backfill_once_then_stream(tmp_path):
    rows = history_1m(75)                                               # 09:15 .. 10:29
    fetch = hist_fetch(rows)
    eng, clock = make(tmp_path, at(9, 20, 30), fetch=fetch)
    assert eng.lease_contracts({CE: SYM}, tier="C")["started"] == [CE]
    assert bars_body(eng)[0] == 404                                     # never served without ?leased=true
    status, payload = bars_body(eng, leased="true")
    assert status == 200 and payload["covers_from"] is None             # no tick yet: nothing claimed
    first = Tick(CE, SYM, at(9, 20, 31).astimezone(UTC), at(9, 20, 31).astimezone(UTC), 100.0, 50_000, 1, 99.0)
    feed(eng, [first])
    rt = eng.contracts[CE]
    assert rt.stream_from == at(9, 21)                                  # the minute the subscription began is partial
    assert rt.bar_holes[-1][1] == at(9, 21) and rt.backfill == "waiting"   # coverage starts with the stream
    clock[0] = at(9, 21, 8)
    assert asyncio.run(eng.backfill_contracts()) == 1
    assert fetch.calls == [(CE, at(9, 15), at(9, 20))]                  # once: the open to the minute before the stream
    assert asyncio.run(eng.backfill_contracts()) == 0                   # never twice
    feed(eng, ticks_for(rows[6:]))                                      # the stream from 09:21
    clock[0] = at(10, 30, 20)
    feed(eng, [Tick(CE, SYM, at(10, 30, 5).astimezone(UTC), at(10, 30, 5).astimezone(UTC), 101.0, 10**7, 1, 99.0)])
    status, payload = bars_body(eng, leased="true")
    assert status == 200 and payload["kind"] == "CONTRACT" and payload["gap_open"] is False
    assert payload["covers_from"] == at(9, 15).astimezone(UTC).isoformat()
    assert payload["complete_through"] == at(10, 30).astimezone(UTC).isoformat()
    got = [(b["ts_open"], b["o"], b["h"], b["l"], b["c"], b["v"]) for b in payload["bars"]]
    want = [(ts.astimezone(UTC).isoformat(), o, h, l, c, v) for ts, o, h, l, c, v in rows]
    assert got == want                                                  # back-fill + stream = the history day
    assert eng.lease_summary()["backfills"] == 1 and rt.partial_dropped == 1   # the 09:20 minute


def test_backfill_failure_keeps_the_hole_and_a_lease_before_the_open_needs_none(tmp_path):
    async def broken(token, symbol, start, end):
        raise warmup.HistoricalFetchError("down", 503)

    eng, clock = make(tmp_path, at(10, 0, 30), fetch=broken)
    eng.lease_contracts({CE: SYM})
    feed(eng, [Tick(CE, SYM, at(10, 0, 31).astimezone(UTC), at(10, 0, 31).astimezone(UTC), 100.0, 1, 1, 99.0)])
    clock[0] = at(10, 1, 10)
    assert asyncio.run(eng.backfill_contracts()) == 1 and eng.contracts[CE].backfill == "failed"
    assert eng.contracts[CE].bar_holes[0][1] == at(10, 1)               # fail closed: coverage starts with the stream
    pre, _ = make(tmp_path / "pre", at(9, 5), fetch=broken)
    pre.lease_contracts({CE: SYM})
    feed(pre, [Tick(CE, SYM, at(9, 5, 1).astimezone(UTC), at(9, 5, 1).astimezone(UTC), 100.0, 1, 1, 99.0)])
    assert pre.contracts[CE].backfill == "not_needed" and pre.contracts[CE].bar_holes == []


def test_t3195_a_stock_named_after_start_takes_a_lease_with_its_back_fill_and_no_restart(tmp_path):
    """T-3195: the collector as it is takes a plain cash stock through POST /leases: the same back-fill and bars as a contract."""
    token, symbol = 7001, "NEWCO"
    rows = history_1m(75)
    eng, clock = make(tmp_path, at(9, 20, 30), fetch=hist_fetch(rows))
    assert eng.lease_contracts({token: symbol}, tier="C")["started"] == [token]
    first = Tick(token, symbol, at(9, 20, 31).astimezone(UTC), at(9, 20, 31).astimezone(UTC), 100.0, 50_000, 1, 99.0)
    feed(eng, [first])
    assert eng.contracts[token].stream_from == at(9, 21)
    clock[0] = at(9, 21, 20)
    assert asyncio.run(eng.backfill_contracts()) == 1
    reply = asyncio.run(call(eng, "get", f"/bars/{token}", params={"leased": "true"}))
    assert reply.status_code == 200 and reply.json()["covers_from"] is not None
    assert asyncio.run(call(eng, "get", f"/bars/{token}")).status_code == 404   # the reader must ask for the lease


def test_contract_bars_follow_the_fo_session_after_the_cash_close(tmp_path):
    """Options trade 09:15-15:30 (schedule segment FO); the cash closing-auction era ends CM_CAS at 15:15."""
    eng, clock = make(tmp_path, at(15, 19, 0), backfill=False)
    eng.lease_contracts({CE: SYM})
    rows = [(at(15, 20), 50.0, 51.0, 49.5, 50.5, 300), (at(15, 21), 50.5, 52.0, 50.0, 51.0, 200)]
    feed(eng, [Tick(CE, SYM, at(15, 19, 1).astimezone(UTC), at(15, 19, 1).astimezone(UTC), 50.0, 40_000, 1, 99.0)])
    feed(eng, ticks_for(rows))
    assert [b.ts_open for b in eng.contracts[CE].stack.series("1m")] == [at(15, 20)]   # 15:21 still forming


def test_gap_marks_a_hole_in_leased_contracts_and_clears_their_gap(tmp_path):
    eng, clock = make(tmp_path, at(10, 0, 30), backfill=False)
    eng.lease_contracts({CE: SYM})
    feed(eng, [Tick(CE, SYM, at(10, 0, 31).astimezone(UTC), at(10, 0, 31).astimezone(UTC), 100.0, 1, 1, 99.0)])
    feed(eng, ticks_for([(at(10, m), 100.0, 101.0, 99.0, 100.5, 10) for m in range(1, 20)]))
    eng.collector._gaps.open_symbols |= {SYM}
    eng._on_gap(GapEvent(at(10, 9).astimezone(UTC), at(10, 11).astimezone(UTC), 120.0,
                         (at(10, 9), at(10, 10), at(10, 11)), (SYM,)))
    assert SYM not in eng.collector.gap_open_symbols                    # never a forever-open gap for a contract
    clock[0] = at(10, 20, 10)
    payload = bars_body(eng, leased="true")[1]
    assert payload["covers_from"] == at(10, 12).astimezone(UTC).isoformat()


def test_lease_routes_and_lease_end_writes_the_contract_bars(tmp_path):
    pytest.importorskip("pyarrow")
    eng, clock = make(tmp_path, at(10, 0, 30), backfill=False)
    from collector.store import ParquetStore
    eng.parquet = ParquetStore(tmp_path / "store")
    bad = asyncio.run(call(eng, "post", "/leases", json={"contracts": [{"token": "x", "symbol": SYM}]}))
    assert bad.status_code == 422
    assert asyncio.run(call(eng, "post", "/leases", json={"contracts": [], "tier": "Q"})).status_code == 422
    ok = asyncio.run(call(eng, "post", "/leases", json={"contracts": [{"token": CE, "symbol": SYM}], "tier": "D",
                                                        "ttl_s": 60}))
    assert ok.status_code == 200 and ok.json()["started"] == [CE] and ok.json()["cap"] == 400
    listed = asyncio.run(call(eng, "get", "/leases")).json()
    assert listed["count"] == 1 and listed["leases"][0]["tier"] == "D" and listed["contracts"][0]["symbol"] == SYM
    feed(eng, [Tick(CE, SYM, at(10, 0, 31).astimezone(UTC), at(10, 0, 31).astimezone(UTC), 100.0, 1, 1, 99.0)])
    feed(eng, ticks_for([(at(10, 1), 100.0, 101.0, 99.0, 100.5, 10), (at(10, 2), 100.5, 101.0, 99.0, 100.0, 10)]))
    clock[0] = at(10, 5)                                                # 60 s lease ran out
    eng.collector._apply_watch()
    assert CE not in eng.contracts and eng.lease_counts["ended"] == 1
    stored = eng.parquet.read_bars(SYM, at(10, 1).date())
    assert [b.ts_open.astimezone(IST) for b in stored] == [at(10, 1)]  # kept with the engine's bars (10:02 still open)


def test_lease_post_without_the_service_token_is_refused_and_leases_nothing(tmp_path):
    """T-2502: the ai container shares the private network but has no service token; it must not subscribe contracts."""
    eng, _ = make(tmp_path, at(10, 0, 30), backfill=False)
    body = {"contracts": [{"token": CE, "symbol": SYM}], "tier": "C", "ttl_s": 60}
    assert read_token()                                                 # the test process token (core/conftest.py)
    for headers in ({}, {HEADER: "wrong-token"}):
        refused = asyncio.run(call(eng, "post", "/leases", headers=headers, json=body))
        assert refused.status_code == 401 and refused.json() == REFUSAL
    assert CE not in eng.contracts and asyncio.run(call(eng, "get", "/leases", headers={})).json()["count"] == 0
    assert asyncio.run(call(eng, "post", "/leases", json=body)).json()["started"] == [CE]


def test_order_updates_route_passes_the_collector_buffer(tmp_path):
    eng, _ = make(tmp_path, at(10, 0, 30), backfill=False)
    eng.collector._on_order_update({"order_id": "1", "status": "COMPLETE", "user_id": "AB1234"})
    eng.collector._drain_orders()
    body = asyncio.run(call(eng, "get", "/orders/updates", params={"after": 0})).json()
    assert body["seq"] == 1 and body["updates"][0]["order"] == {"order_id": "1", "status": "COMPLETE"}
    assert body["source"] == "KITE_WEBSOCKET_ORDER_UPDATE"
    reply = asyncio.run(call(eng, "get", "/orders/stream", params={"after": 0, "once": "true"}))
    assert reply.status_code == 200 and '"order_id": "1"' in reply.text


# ----------------------------------------------------------------------------- decisions: stream path == history path
def candles(rows):
    return [Candle(ts.astimezone(UTC), (ts + timedelta(minutes=1)).astimezone(UTC), o, h, l, c, v, True, "1m")
            for ts, o, h, l, c, v in rows]


def fixture_day(tmp_path):
    rows = history_1m(75)
    eng, clock = make(tmp_path, at(9, 20, 30), fetch=hist_fetch(rows))
    eng.lease_contracts({CE: SYM})
    feed(eng, [Tick(CE, SYM, at(9, 20, 31).astimezone(UTC), at(9, 20, 31).astimezone(UTC), 100.0, 50_000, 1, 99.0)])
    clock[0] = at(9, 21, 8)
    asyncio.run(eng.backfill_contracts())
    feed(eng, ticks_for(rows[6:]))
    clock[0] = at(10, 30, 20)
    feed(eng, [Tick(CE, SYM, at(10, 30, 5).astimezone(UTC), at(10, 30, 5).astimezone(UTC), 101.0, 10**7, 1, 99.0)])
    return eng, rows


def history_of(rows, calls):
    one = candles(rows)

    async def history(token, interval, start, end):
        calls.append((interval, start, end))
        if interval == "1m":
            out = one
        else:
            out = bar_source.resample(one, interval, at(10, 30).astimezone(UTC))
        return [c for c in out if start <= c.open_time <= end]
    return history


def read(eng, rows, interval, start, end, source):
    calls = []

    async def run():
        app = service.create_app(eng)
        reader = bar_source.EngineBars(base="http://t", clock=lambda: 0.0)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            got = await bar_source.read_candles(CE, interval, start, end, history=history_of(rows, calls), engine=reader,
                                                client=client, option_contract=True, option_source=source)
        return got, reader
    got, reader = asyncio.run(run())
    return [(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in got], calls, reader


@pytest.mark.parametrize("interval,start,end", [("1m", at(9, 15), at(10, 29)), ("1m", at(10, 0), at(10, 29)),
                                                ("5m", at(9, 15), at(10, 25)), ("15m", at(9, 15), at(10, 15))])
def test_stream_path_equals_history_path_on_a_fixture_day(tmp_path, interval, start, end):
    eng, rows = fixture_day(tmp_path)
    s, e = start.astimezone(UTC), end.astimezone(UTC)
    streamed, stream_calls, reader = read(eng, rows, interval, s, e, bar_source.STREAM)
    history, _, _ = read(eng, rows, interval, s, e, bar_source.KITE_HISTORY)
    assert streamed == history and streamed                             # identical candles, both ways
    assert stream_calls == [] and reader.counters["option_engine_served"] == 1   # no history read on the stream path


def test_stream_path_falls_back_to_history_for_a_window_with_a_missing_bar(tmp_path):
    eng, rows = fixture_day(tmp_path)
    eng._on_gap(GapEvent(at(10, 9).astimezone(UTC), at(10, 10).astimezone(UTC), 60.0, (at(10, 9), at(10, 10)), (SYM,)))
    s, e = at(10, 0).astimezone(UTC), at(10, 29).astimezone(UTC)
    streamed, calls, reader = read(eng, rows, "1m", s, e, bar_source.STREAM)
    # T-2430: history only for the minutes before the healed hole's end (10:11), the stream for the rest
    assert calls == [("1m", s, at(10, 10).astimezone(UTC))] and reader.counters["option_history_reads"] == 1
    assert reader.counters["option_engine_partial"] == 1 and reader.counters["option_fallback_bars"] == 11
    assert streamed == read(eng, rows, "1m", s, e, bar_source.KITE_HISTORY)[0]
    after, calls, _ = read(eng, rows, "1m", at(10, 11).astimezone(UTC), e, bar_source.STREAM)
    assert calls == [] and len(after) == 19                             # after the hole the stream answers again


def test_kite_history_default_never_asks_the_engine_for_an_option_contract(tmp_path):
    class NoEngine:
        counters = {"option_history_reads": 0}

        async def minute_bars(self, *a, **kw):
            raise AssertionError("the engine was asked")

    calls = []
    rows = history_1m(10)
    got = asyncio.run(bar_source.read_candles(CE, "1m", at(9, 15).astimezone(UTC), at(9, 24).astimezone(UTC),
                                              history=history_of(rows, calls), engine=NoEngine(), client=object(),
                                              option_contract=True))
    assert len(got) == 10 and len(calls) == 1 and NoEngine.counters["option_history_reads"] == 1
