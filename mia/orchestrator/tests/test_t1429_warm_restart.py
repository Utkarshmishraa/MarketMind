"""T-1429: 5-minute option ideas fell behind through the session (live 23 Oct: detection delay median 2.0 min at 09h,
16.9 min at 12h, 15.9 min at 13h; the slow option lane reached 84 of 176 candidates at 13:36).

Root cause (23 Oct after-close backup, observability events; 25 % path sample joined to every Kite history call):
the orchestrator made ~32,000 Kite history calls in session. ~78 % were the staged lane's per-minute 1-minute polls of
the contracts of open staged ideas (needed: 92 % were for a WATCH / IDEA / ACTIVE idea), which take the history limiter
first. Of the rest, ~6,000 were multi-day windows asked again after each of the 7 in-session decisions restarts (11:06,
11:50, 13:28, 13:33, 13:48, 14:04, 14:06 IST): a restart emptied the in-memory bar cache, the signal engine cannot serve
a 7-day 5m or 21-day 15m window (it holds ~1.3 sessions of 1m bars), so 200-1,400 history calls per restart went
through the limiter's leftover share and the warm-up took ~40 minutes, while the option lane waited. The market-data
candle cache cannot help: a pass's windows are incremental (each asked once) and a re-asked full window ends at a newer
completed bar, so no two reads share a key (hits 55 vs 29,091 misses).

Fix: the day's merged bars persist (ideas/barcache.BarCacheStore) and a restarted process puts them back before its
first pass, so it asks Kite only for the bars closed since (what a warm process asks). A cached contract whose premium
is behind TODAY's signal (STALE_OPTION_PREMIUM) is topped up, as a cold cache after a restart used to do.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from orchestrator.ideas import service as service_module
from orchestrator.ideas.barcache import BarCache, BarCacheStore
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service
from orchestrator.tests.test_t1340_option_exit_stop_watch import _fake_options

UTC = timezone.utc


def _service(tmp_path, monkeypatch, store_path=None):
    service, kite, names = build_service(tmp_path, symbols=8, watch=8, scale=200.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=60.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    if store_path is not None:          # as IdeasService(..., bar_cache_path=store_path) sets them
        service.bar_store, service.cache.record = BarCacheStore(store_path), True
    return service, kite, names


def _passes(monkeypatch, plan) -> None:
    """Slow passes ``(service, kite, "HH:MM")`` in order, on ONE event loop (each service's limiter lock binds to the
    loop it first runs on). build_service patches the module-level fetch to the LAST harness built, so each pass
    points it at its own fake Kite."""
    async def run():
        for service, kite, hhmm in plan:
            monkeypatch.setattr("orchestrator.candles.fetch_zerodha_candles", kite.fetch)
            await service.slow_pass(at_ist(SESSION, hhmm).astimezone(UTC))
    asyncio.run(run())


def _series(service) -> dict:
    return {key: [(b.ts, b.open, b.high, b.low, b.close, b.volume, type(b.volume), type(b.close))
                  for b in service.cache.bars(*key, datetime.min.replace(tzinfo=IST))] for key in service.cache._bars}


def _events(service) -> list:
    return sorted((i["idea_id"], e["type"], e["at"], e.get("price")) for i in service.store.ideas(None, 5000)
                  for e in i["events"])


def test_t1429_slow_pass_after_a_restart_asks_kite_only_for_bars_closed_since(tmp_path, monkeypatch):
    path = tmp_path / "bars" / "ideas-bar-cache.sqlite3"
    first, first_kite, _ = _service(tmp_path / "a", monkeypatch, path)
    restarted, kite, _ = _service(tmp_path / "a", monkeypatch, path)            # a new process on the same state
    cold, cold_kite, _ = _service(tmp_path / "c", monkeypatch)                  # the old behaviour: memory only
    _passes(monkeypatch, [(first, first_kite, "11:00"),                         # cold: every series from its start
                          (cold, cold_kite, "11:00"), (restarted, kite, "11:05"), (cold, cold_kite, "11:05")])
    assert path.is_file() and first.state["bar_cache"]["written_bars"] > 0
    assert restarted.state["bar_cache"]["restored_series"] == len(first.cache._bars)
    # old code: a restarted process asks every series again from its first bar (7-day 5m, 21-day 15m windows)
    starts = {(token, interval): start for token, interval, start, _ in first_kite.requests}
    assert kite.requests and all(start > starts[(token, interval)] for token, interval, start, _ in kite.requests)
    assert all(start >= at_ist(SESSION, "10:55") for _, _, start, _ in kite.requests)   # bars closed since 11:00
    assert not [r for r in kite.requests if r[1] == "15m"]        # no 15m bar closed between 11:00 and 11:05
    warm_0505 = [r for r in cold_kite.requests if r[3] > at_ist(SESSION, "11:01")]   # what a warm process asks
    assert sorted(kite.requests) == sorted(warm_0505)
    # each pass reports its own history calls (live check: idea_slow_pass ... history_calls=)
    assert restarted.state["timeliness"]["slow_history_calls"] == kite.count
    assert first.state["timeliness"]["slow_history_calls"] == first_kite.count > kite.count


def test_t1429_a_restarted_process_holds_the_same_bars_and_derives_the_same_events(tmp_path, monkeypatch):
    path = tmp_path / "bars.sqlite3"
    warm, warm_kite, _ = _service(tmp_path / "warm", monkeypatch)
    before, kite_a, _ = _service(tmp_path / "restart", monkeypatch, path)
    after, kite_b, _ = _service(tmp_path / "restart", monkeypatch, path)       # the same state, after a restart
    for kite in (warm_kite, kite_a, kite_b):
        kite.breakout = {1, 2, 3}                               # underlyings that trade through the prior-day high
    # T-1340's stand-in option family: an S000 100 CE idea from the 10:20 bar, stopped on the first premium bar from
    # 11:00 on (its premium series is fetched, cached, held and topped up through the shared bar cache)
    monkeypatch.setattr(service_module, "simulate_options", _fake_options)
    plan = [(warm, warm_kite, "11:00"), (before, kite_a, "11:00")]
    for at in ("11:05", "11:10", "11:15", "11:20"):
        plan += [(warm, warm_kite, at), (after, kite_b, at)]
    _passes(monkeypatch, plan)
    assert _series(after) == _series(warm)                      # bar for bar, types included
    assert {e[1] for e in _events(warm)} >= {"NEW_IDEA", "STOP_HIT"}
    assert _events(after) == _events(warm)
    warm_after = [r for r in warm_kite.requests if r[3] > at_ist(SESSION, "11:01")]
    assert sorted(kite_b.requests) == sorted(warm_after)         # the restart cost exactly what a warm process asks


def test_t1429_store_round_trip_keeps_types_and_a_new_day_starts_empty(tmp_path):
    day = date(2026, 10, 23)
    idle = BarCache()                                            # memory only: nothing is queued (no store drains it)
    idle.merge(1, "5m", datetime(2026, 10, 16, 9, 15, tzinfo=IST), [Bar(datetime(2026, 10, 23, 9, 15, tzinfo=IST),
                                                                        1, 1, 1, 1, 1)], replace=True)
    assert idle.take_pending() == []
    cache = BarCache(record=True)
    t0 = datetime(2026, 10, 23, 9, 15, tzinfo=IST)
    start = datetime(2026, 10, 16, 9, 15, tzinfo=IST)
    cache.merge(7, "5m", start, [Bar(t0, 10.0, 11.5, 9.5, 11.0, 1200), Bar(t0 + timedelta(minutes=5), 11, 12, 10.5,
                                                                                  11.25, 900.0)], replace=True)
    cache.merge(7, "5m", start, [Bar(t0 + timedelta(minutes=10), 11.25, 11.3, 11.0, 11.1, 50)], replace=False)
    cache.merge(9, "1m", t0, [], replace=True)                  # an empty answer is a series too (asked once)
    store = BarCacheStore(tmp_path / "bars.sqlite3")
    assert store.write(day, cache.take_pending()) == 3
    assert cache.take_pending() == []
    loaded = store.load(day)
    assert set(loaded) == {(7, "5m"), (9, "1m")} and loaded[(9, "1m")] == (t0, {}, [])
    since, rows, keys = loaded[(7, "5m")]
    bars = [rows[ts] for ts in keys]
    assert since == start and keys == cache._keys[(7, "5m")]
    assert [type(b.volume) for b in bars] == [int, float, int] and [b.open for b in bars] == [10.0, 11, 11.25]
    assert bars[0].ts.tzinfo is IST                              # the same tz object the history path gives
    fresh = BarCache()
    assert fresh.install(loaded) == (2, 3)
    assert fresh.bars(7, "5m", start) == cache.bars(7, "5m", start)
    assert fresh.fetch_window(7, "5m", start, t0 + timedelta(minutes=21)) == cache.fetch_window(
        7, "5m", start, t0 + timedelta(minutes=21))
    assert store.load(day + timedelta(days=3)) == {}             # another day: Kite may have re-adjusted history
    assert store.load(day) == {}                                 # and the old day's rows are gone


def test_t1429_a_failed_write_is_retried_first_so_the_file_never_has_a_hole(tmp_path, monkeypatch, caplog):
    path = tmp_path / "bars.sqlite3"
    service, kite, _ = _service(tmp_path, monkeypatch, path)
    real = service.bar_store.write
    calls = {"n": 0}

    def flaky(day, ops):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk busy")
        return real(day, ops)
    monkeypatch.setattr(service.bar_store, "write", flaky)
    with caplog.at_level(logging.WARNING, logger=service_module.__name__):
        # the 11:00 pass's write fails; the 11:05 pass writes it again IN FRONT of its own merges
        _passes(monkeypatch, [(service, kite, "11:00"), (service, kite, "11:05")])
    assert any("idea_bar_cache_write_failed" in r.getMessage() for r in caplog.records)
    assert service.state["bar_cache"]["write_failures"] == 1 and calls["n"] == 2
    restored = BarCache()
    restored.install(BarCacheStore(path).load(SESSION))
    assert {k: restored.bars(*k, datetime.min.replace(tzinfo=IST)) for k in restored._bars} == \
        {k: service.cache.bars(*k, datetime.min.replace(tzinfo=IST)) for k in service.cache._bars}


def test_code_review_5_the_fast_and_slow_pass_write_batches_in_the_order_taken(tmp_path, monkeypatch):
    """Code review 23 Oct #5: both passes write; batch B (a later reset) taken while A's write was still running used
    to reach the file first, then A wrote its older bars back (and a failed A was requeued behind B)."""
    service, _, _ = _service(tmp_path, monkeypatch, tmp_path / "bars.sqlite3")
    service.cache_day = SESSION
    order, a_running, fails = [], threading.Event(), {"A": 1}

    def write(day, ops):
        tags = [op[1] for op in ops]
        if tags[0] == "A":
            a_running.set()
            time.sleep(0.3)
            if fails["A"]:
                fails["A"] -= 1
                raise OSError("disk busy")
        order.append(tags)
        return len(ops)
    service.bar_store = SimpleNamespace(write=write)
    ts = at_ist(SESSION, "10:00")

    async def run():
        service.cache._ops = [(1, "A", ts, False, [])]
        a = asyncio.create_task(service._persist_bars(SESSION))      # the slow pass
        await asyncio.to_thread(a_running.wait, 5)
        service.cache._ops.append((1, "B", ts, True, []))           # the fast pass merged a reset meanwhile
        b = asyncio.create_task(service._persist_bars(SESSION))
        await asyncio.gather(a, b)
        await service._persist_bars(SESSION)
    asyncio.run(run())
    # old code: [['B']] first, then A (requeued) after it
    assert order == [["A", "B"]]


def test_t1429_a_sandbox_run_never_reads_or_writes_the_store(tmp_path, monkeypatch):
    path = tmp_path / "bars.sqlite3"
    service, _, _ = _service(tmp_path, monkeypatch, path)
    monkeypatch.setattr(service_module.ports, "bars", lambda: object())
    asyncio.run(service._day_ready(SESSION))
    service.cache.merge(1, "5m", at_ist(SESSION, "09:15"), [Bar(at_ist(SESSION, "09:15"), 1, 1, 1, 1, 1)], True)
    asyncio.run(service._persist_bars(SESSION))
    assert not path.exists() and "bar_cache" not in service.state


def _stale_today_options(symbol, daily, five, sessions, contracts, option_bars, params, notes):
    """Stands in for simulate_options: TODAY's signal on S000 picks the 100 CE at 10:50; its premium is STALE while the
    cached series ends more than 15 minutes before that (an older pass cached it); an older session's signal on the
    105 CE is stale too (final data: never asked again)."""
    if symbol != "S000":
        return []
    ce100 = next(c for c in contracts if c.option_type == "CE" and c.strike == 100.0)
    ce105 = next(c for c in contracts if c.option_type == "CE" and c.strike == 105.0)
    notes.append(SimpleNamespace(code="STALE_OPTION_PREMIUM", session=SESSION - timedelta(days=1),
                                 detail=ce105.tradingsymbol))
    bars = option_bars.get(ce100.instrument_token) or []
    signal = at_ist(SESSION, "10:50")
    if not bars or signal - (bars[-1].ts + timedelta(minutes=5)) > timedelta(minutes=15):
        notes.append(SimpleNamespace(code="STALE_OPTION_PREMIUM", session=SESSION, detail=ce100.tradingsymbol))
        return []
    return ["idea"]


def test_t1429_a_cached_contract_behind_todays_signal_is_topped_up(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    monkeypatch.setattr(service_module, "simulate_options", _stale_today_options)
    ce100 = 100_000 + 1 * 100 + 100 // 5
    ce105 = 100_000 + 1 * 100 + 105 // 5
    five_start = service_module.five_minute_start(SESSION)
    tokens, contracts = asyncio.run(service.catalogue())

    async def run():
        early = at_ist(SESSION, "10:00").astimezone(UTC)        # a pass at 10:00 cached both contracts
        await service._prefetch([(tokens["S000"], "5m", five_start), (ce100, "5m", five_start),
                                 (ce105, "5m", five_start)], early, False)
        kite.requests.clear()
        now = at_ist(SESSION, "10:56").astimezone(UTC)
        await service._prefetch([(tokens["S000"], "5m", five_start)], now, False)
        return await service._simulate_option_symbol("S000", [], tokens, contracts, five_start, now, 1e12, {})
    ideas = asyncio.run(run())
    asked = [r[0] for r in kite.requests if r[1] == "5m"]
    # old code: the 100 CE stays at its 10:00 bars, the signal is STALE all day (only a restart refreshed it)
    assert ce100 in asked and ideas == ["idea"]
    assert asked.count(ce100) == 1 and ce105 not in asked        # an older session's stale premium is final


def test_t1429_the_option_lane_tops_up_a_chunks_held_contracts_together_with_its_underlyings(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    held = {names[i]: {100_000 + (i + 1) * 100 + 100 // 5} for i in range(4)}   # each one's 100 CE is held
    seen_at_first_simulation: list[set[int]] = []

    def record(symbol, daily, five, sessions, contracts, option_bars, params, notes):
        if not seen_at_first_simulation:
            seen_at_first_simulation.append({r[0] for r in kite.requests})
        return []
    monkeypatch.setattr(service_module, "simulate_options", record)

    async def run():
        tokens, contracts = await service.catalogue()
        now = at_ist(SESSION, "11:00").astimezone(UTC)
        return await service._option_lane([(n, []) for n in names[:4]], tokens, contracts,
                                          service_module.five_minute_start(SESSION), now, 1e12, {}, {}, held)
    _, done, _ = asyncio.run(run())
    assert done == [True] * 4
    # old code: only the first symbol's held contract had been asked when the first one was simulated (each symbol's
    # top-up waited for the limiter in turn, behind the staged lane's urgent hold)
    assert set().union(*held.values()) <= seen_at_first_simulation[0]
