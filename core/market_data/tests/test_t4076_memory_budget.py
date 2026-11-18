"""T-4076: one memory budget for market-data's caches, the caches it left unbounded, and what /health shows.

Live 17-18 Nov 2026: market-data at 550 of its 640 MB (465 MB at 11:15 and 408 MB at 15:25 on 18 Nov), each cache
bounded on its own and no view of which held the memory. Every weight in memory_budget.BYTES_PER_ENTRY is measured
again here with tracemalloc (Python 3.11) on SIMULATED Kite-shaped data and must stay within its tolerance; the caps
times the weights plus the measured baseline must fit the container limit in deploy/docker/compose.yaml with headroom.
The chain cache (and its marks), the option-quote bodies, the REST fetch times and the history re-read marks were
unbounded; now each is bounded, the answers stay identical, and the first eviction of a day is one plain log line.
No Kite, no sleeps, fixed clocks.
"""
from __future__ import annotations

import asyncio
import csv
import gc
import io
import json
import logging
import os
import pickle
import subprocess
import sys
import tracemalloc
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml

import shared.session
from market_data import chain as chain_mod
from market_data import history_days as hd
from market_data import kite as kite_mod
from market_data import memory_budget
from market_data.chain import InsightData
from market_data.snapshots import SnapshotStore

IST = shared.session.IST
REPO = Path(__file__).resolve().parents[3]
AFTER_CLOSE = datetime(2026, 11, 4, 16, 30, tzinfo=IST)
SESSIONS = [date(2026, 10, 26) + timedelta(days=k) for k in range(5)]   # Mon 26 .. Fri 30 Oct 2026
LOW_SHARE = 0.75   # a weight more than a third above its measurement is no longer a measurement


def _retained(build):
    """(value, bytes still held once ``build()`` returned): tracemalloc, after a collection on both sides. Runs in a
    fresh interpreter (the ``measured`` fixture), so no thread left running by another test allocates while it counts."""
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        value = build()
        gc.collect()
        return value, tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()


def _standalone(value) -> int:
    """Bytes one value holds on its own (a fresh copy through pickle: every object new, equal strings shared once)."""
    blob = pickle.dumps(value)
    return _retained(lambda: pickle.loads(blob))[1]


def _kite_json(text: str):
    return json.loads(text)   # Kite's bodies arrive as JSON: every number and string is its own object


def _minute_bars(day: date, seed: int) -> list:
    t, rows = datetime(day.year, day.month, day.day, 9, 15), []
    while t < datetime(day.year, day.month, day.day, 15, 30):
        p = 100.0 + (seed * 7 + len(rows)) % 500 / 4
        rows.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 1.25, p - 0.75, p + 0.5, 1000 + len(rows), 0])
        t += timedelta(minutes=1)
    return _kite_json(json.dumps(rows))


def _kite_quote(seed: int) -> dict:
    """A Kite /quote body for one option contract (https://kite.trade/docs/connect/v3/market-quotes/ fields)."""
    p = 50.0 + seed % 400 / 4

    def side(sign):
        return [{"price": round(p + sign * 0.05 * (k + 1), 2), "quantity": 75 * (k + seed % 7 + 1), "orders": k + 1}
                for k in range(5)]
    return _kite_json(json.dumps({
        "instrument_token": 12_000_000 + seed, "timestamp": "2026-11-18 11:00:05", "last_trade_time": "2026-11-18 11:00:04",
        "last_price": p, "last_quantity": 75, "buy_quantity": 1500 + seed, "sell_quantity": 1725 + seed,
        "volume": 125_000 + seed, "average_price": p - 0.35, "oi": 2_250_000 + seed, "oi_day_high": 2_400_000 + seed,
        "oi_day_low": 2_100_000 + seed, "net_change": 0.0, "lower_circuit_limit": 0.05, "upper_circuit_limit": p * 4,
        "ohlc": {"open": p - 2, "high": p + 3, "low": p - 4, "close": p - 1},
        "depth": {"buy": side(-1), "sell": side(1)}}))


def _instrument_text(rows: int = 90_000) -> str:
    """A Kite NFO instrument list (CSV columns of https://api.kite.trade/instruments/NFO): stock and index options."""
    roots = [f"STOCK{n}" for n in range(200)] + ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]
    expiries = [date(2026, 11, 24) + timedelta(days=7 * k) for k in range(6)]
    out = ["instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,"
           "instrument_type,segment,exchange"]
    for i in range(rows):
        root, expiry = roots[i % len(roots)], expiries[i // len(roots) % len(expiries)]
        strike, side = 1000 + (i // 2 % 300) * 10, "CE" if i % 2 else "PE"
        out.append(f"{12_000_000 + i},{47_000 + i},{root}{expiry:%y%b}{strike}{side}".upper()
                   + f",{root},0,{expiry},{strike},0.05,{75 + 25 * (i % 4)},{side},NFO-OPT,NFO")
    return "\n".join(out) + "\n"


def _history(**kw) -> hd.HistoryDays:
    return hd.HistoryDays(None, wall=lambda: 0.0, now=lambda: AFTER_CLOSE, quiet=lambda _now: None, **kw)


def _fetch(rows):
    async def fetch(_start, _end):
        return rows
    return fetch


# ── the measured weights ─────────────────────────────────────────────────────────────────────────────────────────────
def _fresh(make):
    """A fetch whose answer is made when Kite would answer (inside the measured region, as live)."""
    async def fetch(_start, _end):
        return make()
    return fetch


def _measure_history_candles(_tmp) -> dict:
    days = _history()

    def fill():
        for token in range(30):
            for day in SESSIONS:
                start = datetime(day.year, day.month, day.day, 9, 15)
                asyncio.run(days.get(token, "minute", start, start.replace(hour=15, minute=29, second=30), False,
                                     _fresh(lambda d=day, t=token: _minute_bars(d, t)), caller="orchestrator-candles"))
    _, held = _retained(fill)
    bars = days.memory_entries()["history_candles"]
    assert bars == 30 * 5 * 375
    return {"history_candles": held / bars}


def _measure_history_exact_candles(_tmp) -> dict:
    days = _history()
    end = datetime(2026, 11, 3, 16, 0)

    def window(token):
        return _kite_json(json.dumps([[f"2026-10-{1 + i % 28:02d}T00:00:00+0530", 1.0 + i + token, 2.0 + i, 0.5 + i,
                                       1.5 + i, i, 0] for i in range(300)]))

    def fill():
        for token in range(40):
            asyncio.run(days.get(token, "day", end - timedelta(days=400), end, True,
                                 _fresh(lambda t=token: window(t)), caller="orchestrator-candles"))
    _, held = _retained(fill)
    candles = days.memory_entries()["history_exact_candles"]
    assert candles == 40 * 300
    return {"history_exact_candles": held / candles}


def _measure_history_keys(_tmp) -> dict:
    days, n = _history(), 20_000
    keys = [(str(256_265 + i), "minute", 0, SESSIONS[i % 5]) for i in range(n)]

    def empties():
        for key in keys:
            lo = datetime(key[3].year, key[3].month, key[3].day)
            days._put(key, hd.Piece(lo, lo + timedelta(hours=23, minutes=59), lo, 0.0, []))
    _, held = _retained(empties)
    assert days.memory_entries()["history_empty_pieces"] == n
    empty = (held + sum(map(_standalone, keys[:200])) * n / 200) / n
    others = [(str(9_000_000 + i), "5minute", 1, SESSIONS[i % 5]) for i in range(n)]

    def looked_up():
        for key in others:
            days._loaded.add(key)
    _, held = _retained(looked_up)
    return {"history_empty_pieces": empty,
            "history_loaded_keys": (held + sum(map(_standalone, others[:200])) * n / 200) / n}


def _day_chain(minute: int) -> dict:
    def side(k, call):
        return {"lastPrice": 100.0 + minute * 0.5 + k, "bidprice": 99.5 + minute, "askPrice": 100.5 + minute,
                "openInterest": 100_000 + minute * 17 + k, "changeinOpenInterest": minute * 3 + k,
                "totalTradedVolume": 1000.0 * minute + k, "impliedVolatility": 11.0 + k / 100 + (0.5 if call else 0)}
    return {"symbol": "NIFTY", "expiry": "2026-11-24", "source": "KITE_LIVE", "spot_price": 25000.0 + minute,
            "atm_strike": 25000.0, "timestamp": None,
            "strikes": [{"strikePrice": 24000.0 + 50 * k, "CE": side(k, True), "PE": side(-k, False)} for k in range(41)]}


def _measure_snapshot_day_rows(tmp: Path) -> dict:
    store = SnapshotStore(tmp / "s.db", clock=lambda: AFTER_CLOSE)
    for day in ("2026-11-02", "2026-11-03"):
        base = datetime.fromisoformat(f"{day}T09:15:00+05:30")
        for m in range(40):
            store.save_chain(base + timedelta(minutes=m), _day_chain(m))
    store.chain_rows("NIFTY", days=["2026-11-02"], expiry="2026-11-24")        # the connection and schema, not measured
    _, held = _retained(lambda: store.chain_rows("NIFTY", days=["2026-11-03"], expiry="2026-11-24"))
    rows = store.memory_entries()["snapshot_day_rows"] / 2
    assert rows == 40 * 41 * 2
    return {"snapshot_day_rows": held / rows}


def _chain_data(tmp: Path) -> InsightData:
    """InsightData on a SIMULATED Kite (an httpx mock answering every name with a full quote body); used only in the
    fresh measuring interpreter, so its patches need no undoing."""
    import kite_limiter
    kite_mod.read_session_credentials = lambda **_kw: ("SIMULATED-key", "SIMULATED-token")

    async def no_wait(_family, **_kw):
        return None
    kite_limiter.acquire = no_wait

    async def handler(request):
        names = request.url.params.get_list("i")
        body = {n: ({**_kite_quote(1), "last_price": 24010.0} if n.startswith("NSE:") else _kite_quote(sum(map(ord, n))))
                for n in names}
        return httpx.Response(200, json={"status": "success", "data": body})
    kite = kite_mod.KiteClient(tmp, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    data = InsightData(kite)
    expiries = [date(2026, 11, 24), date(2026, 12, 1)]

    async def contracts(root, exchange="NFO"):
        rows = [{"expiry": e.isoformat(), "strike": float(k), "instrument_type": side, "lot_size": 75, "name": root,
                 "segment": "NFO-OPT", "tradingsymbol": f"{root}{e:%y%m%d}{k}{side}", "instrument_token": f"{root}-{e}-{k}-{side}"}
                for e in expiries for k in range(22000, 26001, 50) for side in ("CE", "PE")]
        return expiries, rows
    data._root_contracts = contracts
    data._ensure_prev_oi = lambda *_a: None
    return data


def _measure_quotes(tmp: Path) -> dict:
    data = _chain_data(tmp)
    chain = asyncio.run(data.option_chain("NIFTY"))
    assert len(chain["strikes"]) == 2 * chain_mod.STRIKES_EACH_SIDE + 1
    bodies = [hit[1] for key, hit in data._cache.items() if key.startswith("optquote:")]
    assert len(bodies) == 82 and all("depth" in b for b in bodies)
    raw = sum(map(_standalone, [_kite_quote(i) for i in range(50)])) / 50
    return {"chains": _standalone(chain), "option_quotes": sum(map(_standalone, bodies)) / len(bodies),
            "rest_quotes": raw, "kite_quote_cache": raw}


def _measure_instrument_rows(_tmp) -> dict:
    text = _instrument_text()
    plain, plain_held = _retained(lambda: list(csv.DictReader(io.StringIO(text))))
    del plain
    rows, held = _retained(lambda: kite_mod.instrument_rows(text))
    return {"instrument_rows": held / len(rows), "instrument_rows_plain": plain_held / len(rows)}


MEASURES = (_measure_history_candles, _measure_history_exact_candles, _measure_history_keys, _measure_snapshot_day_rows,
            _measure_quotes, _measure_instrument_rows)


@pytest.fixture(scope="module")
def measured(tmp_path_factory) -> dict:
    """Every weight measured in ONE fresh interpreter (this file run as a script): no thread or object left by another
    test is counted (in the full folder run, measured in-process, an empty piece came out ~330 bytes heavier)."""
    tmp = tmp_path_factory.mktemp("t4076")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
           "SIGNAL_ENGINE_URL": "http://engine.invalid:8005", "MIA_KITE_LIMITER_DIR": str(tmp / "kite-limiter")}
    out = subprocess.run([sys.executable, __file__, str(tmp)], capture_output=True, text=True, timeout=300,
                         cwd=REPO / "core", env=env)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("name", sorted(memory_budget.BYTES_PER_ENTRY))
def test_each_weight_is_its_tracemalloc_measurement(measured, name):
    held = memory_budget.BYTES_PER_ENTRY[name]
    assert LOW_SHARE * held <= measured[name] <= held, f"{name}: measured {measured[name]:.0f} bytes an entry, weight {held}"


def test_instrument_rows_are_the_same_dicts_with_equal_values_held_once(measured):
    text = _instrument_text(5_000)
    plain = list(csv.DictReader(io.StringIO(text)))
    rows = kite_mod.instrument_rows(text)
    assert rows == plain and [list(r) for r in rows] == [list(r) for r in plain]   # equal dicts, keys in the same order
    assert rows[0]["segment"] is rows[1]["segment"] and rows[0]["expiry"] is rows[1]["expiry"]
    # old code: every row held its own copy of each value (~1,080 bytes a row measured, now ~600)
    assert measured["instrument_rows"] < 0.7 * measured["instrument_rows_plain"], measured


def test_the_baseline_is_the_measured_process_with_its_imports():
    code = ("import market_data.api, market_data.chain, market_data.history_days, market_data.snapshots\n"
            "from shared import memory_trim\nprint(memory_trim.rss_kb()['rss'])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120,
                         cwd=REPO / "core", env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
    measured_mb = int(out.stdout.strip().splitlines()[-1]) / 1024
    assert LOW_SHARE * memory_budget.BASELINE_MB <= measured_mb <= memory_budget.BASELINE_MB, measured_mb


# ── the budget ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _container_limit_mb() -> float:
    compose = yaml.safe_load((REPO / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    limit = str(compose["services"]["market-data"]["mem_limit"]).lower()
    units = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
    return float(limit[:-1]) * units[limit[-1]] / 1e6 if limit[-1] in units else float(limit) / 1e6


def test_every_cap_times_its_measured_weight_plus_the_baseline_fits_the_container_with_headroom():
    """640 MiB = 671 MB; at most FIT_SHARE of it for the caps and the baseline. Before: MAX_MEMORY_CANDLES 300,000
    (126 MB at the measured weight) put the total past the share."""
    plan = memory_budget.budget_mb()
    assert set(plan["caches"]) == set(memory_budget.BYTES_PER_ENTRY)
    limit = _container_limit_mb()
    assert plan["total_mb"] <= memory_budget.FIT_SHARE * limit, (plan, limit)


# ── the bounds ───────────────────────────────────────────────────────────────────────────────────────────────────────
class _NoKite:
    """No Kite at all: these tests never reach it."""


def _plain_data(monkeypatch, bound: int) -> tuple[InsightData, list]:
    monkeypatch.setattr(chain_mod, "MAX_HELD_CHAINS", bound)
    data, built = InsightData(_NoKite()), []

    async def build(symbol, expiry):
        built.append(symbol)
        return {"symbol": symbol, "expiry": "2026-11-24", "strikes": [], "timestamp": None, "provider": "KITE"}
    data._build_chain = build
    return data, built


def _chain_keys(data) -> set:
    marks = (data._cache, data._built_wall, data._refresh_errors, data._recorded, data._read_at, data._locks,
             data._refresh_tasks)
    return {k for held in marks for k in held if k.startswith("chain:")}


def test_held_chains_and_their_marks_are_bounded_least_recently_used_first(monkeypatch, caplog):
    data, built = _plain_data(monkeypatch, 4)
    caplog.set_level(logging.INFO, logger=memory_budget.__name__)
    names = [f"STOCK{i}" for i in range(10)]

    async def run():
        for name in names:
            await data.option_chain(name, recorded=True)
            await data.option_chain_served(name)
        return await data.option_chain_served(names[-1])
    last = asyncio.run(run())
    held = _chain_keys(data)
    assert held == {f"chain:{n}:" for n in names[-4:]}, held        # old code: all 10, with every mark, for good
    assert last["symbol"] == names[-1] and built.count(names[-1]) == 1   # the newest is served from memory
    lines = [r for r in caplog.records if "option chains reached their bound" in r.getMessage()]
    assert len(lines) == 1                                           # one line on the first eviction of the day
    again = asyncio.run(data.option_chain(names[0]))                 # a dropped chain is built again, same answer
    assert again["symbol"] == names[0] and built.count(names[0]) == 2


def test_a_chain_whose_build_is_running_is_never_dropped(monkeypatch):
    data, _ = _plain_data(monkeypatch, 2)

    async def run():
        busy = data._locks.setdefault("chain:BUSY:", asyncio.Lock())
        await busy.acquire()
        data._read_at["chain:BUSY:"] = 0.0                           # the least recently used key, but in use
        for name in ("A", "B", "C"):
            await data.option_chain(name)
        busy.release()
    asyncio.run(run())
    assert _chain_keys(data) == {"chain:BUSY:", "chain:C:"}   # the least recently used key stays while its lock is held


def test_option_quote_bodies_are_bounded_whatever_their_age(monkeypatch):
    monkeypatch.setattr(chain_mod, "OPTION_QUOTE_HELD_MAX", 10)
    monkeypatch.setattr(chain_mod, "OPTION_QUOTE_HARD_MAX", 12)
    data = InsightData(_NoKite())
    monkeypatch.setattr(data, "_drop_unservable_quotes", lambda: None)   # after the close: every body still servable
    for batch in range(4):
        insts = {f"NIFTY26N{batch}{k}CE": {"expiry": "2026-11-24", "strike": "25000", "instrument_type": "CE",
                                           "name": "NIFTY", "lot_size": "75", "segment": "NFO-OPT"} for k in range(5)}
        held = data._hold_option_bodies({f"NFO:{s}": _kite_quote(k) for k, s in enumerate(insts)}, insts)
        assert all(f"optquote:{s}" in data._cache for s in held)       # the bodies just stored always stay
    assert len(data._optquote_wall) == 12 == sum(1 for k in data._cache if k.startswith("optquote:"))   # old: 20


def test_rest_fetch_times_leave_with_their_bodies(monkeypatch):
    monkeypatch.setattr(chain_mod, "REST_BODIES_MAX", 3)
    data = InsightData(_NoKite())
    data._rest_file = None

    class Kite:
        async def quote(self, names):
            return {n: _kite_quote(i) for i, n in enumerate(names)}
    data.kite = Kite()
    for i in range(4):
        asyncio.run(data._fetch_rest([f"NSE:STOCK{i}{k}" for k in range(2)]))
    assert len(data._rest_bodies) <= 3 and set(data._rest_wall) == set(data._rest_bodies)   # old: 8 fetch times


def test_history_re_read_marks_keep_the_current_session_only(tmp_path):
    clock = [datetime(2026, 11, 2, 16, 30, tzinfo=IST)]
    days = hd.HistoryDays(None, wall=lambda: 0.0, now=lambda: clock[0], quiet=lambda _now: None)
    calls = []

    def fetch_for(token):
        async def fetch(start, end):
            calls.append(token)
            return [[f"{start + timedelta(days=k):%Y-%m-%d}T00:00:00+0530", 1.0, 2.0, 0.5, 1.5, 10, 0] for k in range(5)]
        return fetch
    span = (datetime(2026, 10, 26), datetime(2026, 10, 30, 23, 59, 59))
    for token in range(5):
        asyncio.run(days.recheck(token, "day", *span, True, fetch_for(token)))
    asyncio.run(days.recheck(0, "day", *span, True, fetch_for(0)))   # once per session: no second Kite read
    assert calls == [0, 1, 2, 3, 4] and len(days._rechecked) == 5
    clock[0] = datetime(2026, 11, 3, 16, 30, tzinfo=IST)            # the next session
    asyncio.run(days.recheck(9, "day", *span, True, fetch_for(9)))
    assert set(days._rechecked.values()) == {date(2026, 11, 3)} and len(days._rechecked) == 1   # old: 6 marks
    asyncio.run(days.recheck(0, "day", *span, True, fetch_for(0)))   # the earlier mark was not this session's
    assert calls[-1] == 0 and len(calls) == 7


def test_the_history_cache_logs_its_first_eviction_once_a_day(caplog):
    clock = [AFTER_CLOSE]
    days = hd.HistoryDays(None, max_memory_candles=375, wall=lambda: 0.0, now=lambda: clock[0], quiet=lambda _n: None)
    caplog.set_level(logging.INFO, logger=memory_budget.__name__)

    def read(token, day):
        start = datetime(day.year, day.month, day.day, 9, 15)
        asyncio.run(days.get(token, "minute", start, start.replace(hour=15, minute=29, second=30), False,
                             _fetch(_minute_bars(day, token)), caller="orchestrator-candles"))
    for token in range(3):
        read(token, SESSIONS[0])
    count = lambda: len([r for r in caplog.records if "history cache reached its memory bound" in r.getMessage()])   # noqa: E731
    assert days.counters["memory_evicted"] == 2 and count() == 1
    clock[0] = AFTER_CLOSE + timedelta(days=1)
    read(7, SESSIONS[1])
    assert count() == 2


# ── /health ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_health_lists_each_cache_with_its_entries_and_estimated_mb(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import market_data.api as insight_api
    monkeypatch.setattr(insight_api, "read_session_credentials", lambda: ("", ""))
    kite = kite_mod.KiteClient(tmp_path)
    kite._instruments["NFO"] = ("2026-11-18", kite_mod.instrument_rows(_instrument_text(1_000)), "2026-11-18")
    data = InsightData(kite, ttl=0)
    data._cache["chain:NIFTY:"] = (0.0, {"symbol": "NIFTY"})
    body = TestClient(insight_api.create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False)).get("/health").json()
    memory = body["memory"]
    rows = {row["name"]: row for row in memory["caches"]}
    assert set(rows) == set(memory_budget.BYTES_PER_ENTRY)            # old code: no memory answer at all
    assert rows["instrument_rows"]["entries"] == 1_000 and rows["chains"]["entries"] == 1
    assert rows["instrument_rows"]["estimated_mb"] == round(1_000 * memory_budget.BYTES_PER_ENTRY["instrument_rows"] / 1e6, 1)
    assert rows["history_candles"]["cap"] == hd.MAX_MEMORY_CANDLES
    assert memory["budget_mb"] == memory_budget.budget_mb()["total_mb"]


if __name__ == "__main__":   # the ``measured`` fixture's fresh interpreter: one JSON line of bytes per entry
    found: dict = {}
    for measure in MEASURES:
        found.update(measure(Path(sys.argv[1])))
    print(json.dumps(found))
