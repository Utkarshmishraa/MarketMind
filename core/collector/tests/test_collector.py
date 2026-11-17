import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from collector import collector as col
from collector.bars import BarBuilder, IST
from collector.collector import (Collector, GapTracker, KiteTickerAdapter, NoUniverse, Universe, load_universe,
                                     tick_from_kite)
from collector.spool import SpoolWriter, read_ack, replay_spool
from collector.types import Tick
from shared.contracts.kite_session import read_session_credentials

try:
    from .fake_ticker import FakeTicker, ist, kite_tick, random_walk
except ImportError:                                                     # pragma: no cover
    from fake_ticker import FakeTicker, ist, kite_tick, random_walk

UTC = timezone.utc
TOKEN_VALUE = "SECRET-ACCESS-TOKEN-123"


def make_cfg(**ws):
    w = dict(connections=1, reconnect_interval_s=0.05, stale_after_s=5.0, mode="full", reconnect_max_s=0.2, reconnect_jitter=0.0, watch_max=1000,
             symbol_live_after_s=180.0)
    w.update(ws)
    return SimpleNamespace(ws=SimpleNamespace(**w))


UNI = Universe({"AAA": 11, "BBB": 22, "NIFTY 50": 99}, {"NIFTY 50": 77}, {"AAA": "STOCK", "BBB": "STOCK", "NIFTY 50": "INDEX"})


def make(tmp_path, port=None, cfg=None, universe=None, **kw):
    port = port or FakeTicker()
    kw.setdefault("credentials", lambda: ("key", TOKEN_VALUE))
    kw.setdefault("in_session", lambda now: True)
    kw.setdefault("tape_open", lambda epoch: True)        # T-1606: tests run on any day; the gate has its own tests
    kw.setdefault("poll_s", 0.01)
    kw.setdefault("session_retry_s", 0.1)
    spool = SpoolWriter(tmp_path, fsync_every_s=0)
    return Collector(cfg or make_cfg(), port, spool, universe or UNI, **kw), port, spool


def drain_now(c, sink):
    """One production drain (``Collector._drain``, the run loop's own) from a sync test."""
    return asyncio.run(c._drain(sink))


async def run_with(c, sink, driver):
    task = asyncio.create_task(c.run(sink))
    try:
        await driver()
    finally:
        c.stop()
        await asyncio.wait_for(task, 5)


async def until(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.01)
    return False


# ------------------------------------------------------------------ basics
def test_ticks_flow_spool_first_then_ack(tmp_path):
    c, fake, spool = make(tmp_path)
    got = []
    walk = random_walk(11, ist(2026, 10, 6, 9, 15), 3) + random_walk(22, ist(2026, 10, 6, 9, 15), 3, seed=3)

    async def drive():
        assert await until(lambda: fake.running)
        fake.push(walk + [kite_tick(555, ist(2026, 10, 6, 9, 15), 1.0, 1)])      # unknown token is dropped
        assert await until(lambda: len(got) == len(walk))

    asyncio.run(run_with(c, got.append, drive))
    day = datetime.now(IST).date()
    assert fake.tokens == [11, 22, 77, 99]                                      # one subscription, stocks+index+FUT
    assert len(list(replay_spool(tmp_path, day))) == len(walk)
    assert read_ack(tmp_path, day) == spool.last_seq == len(walk)
    s = c.stats()
    assert s["unknown_tokens"] == 1 and s["ws"]["state"] == "connected" and s["ticks_in"] == len(walk)
    assert {t.symbol for t in got} == {"AAA", "BBB"} and got[0].prev_close == 1000.0


def test_fut_token_ticks_carry_the_fut_suffix(tmp_path):
    c, fake, _ = make(tmp_path)
    got = []

    async def drive():
        assert await until(lambda: fake.running)
        fake.push([kite_tick(77, ist(2026, 10, 6, 9, 15, 4), 24010.0, 5000)])
        assert await until(lambda: got)

    asyncio.run(run_with(c, got.append, drive))
    assert got[0].symbol == "NIFTY 50::FUT" and got[0].volume_cum == 5000


def test_one_connection_is_asserted(tmp_path):
    with pytest.raises(ValueError):
        make(tmp_path, cfg=make_cfg(connections=2))


def test_queue_overflow_spills_the_oldest_to_the_spool_and_loses_nothing(tmp_path):
    """T-2067: a full queue (the loop busy, e.g. a restart replay) used to DROP its oldest batches before they reached
    disk: a hole in the tick tape for good. They are written straight to the spool now, in arrival order."""
    c, fake, _ = make(tmp_path, max_queue=10)
    for i in range(5):
        c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 15, i), 100.0 + i, 4 * i + j) for j in range(4)])
    assert c.dropped == 0 and c.spilled == 12 and c._depth == 8
    assert drain_now(c, lambda t: None) == 8
    spooled = [t.volume_cum for t in replay_spool(tmp_path, datetime.now(IST).date())]
    assert spooled == list(range(20))                                          # every tick on disk, in order
    assert c.stats()["queue"]["spilled"] == 12


# T-1174 (W1-E E-006): a queue-overflow drop becomes a gap that the REST refill picks up, never silent loss
def _overflow_collector(tmp_path, clock, events):
    return make(tmp_path, max_queue=4, on_gap=events.append, clock=lambda: clock[0])[0]


def test_queue_overflow_records_gap_for_the_dropped_minutes_and_requests_refill(tmp_path):
    events, clock = [], [ist(2026, 10, 6, 9, 16, 55).timestamp()]
    c = _overflow_collector(tmp_path, clock, events)
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 15, 5), 100.0), kite_tick(77, ist(2026, 10, 6, 9, 15, 7), 24000.0)])
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 16, 50), 101.0), kite_tick(22, ist(2026, 10, 6, 9, 16, 1), 50.0)])
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 17, 2), 102.0)] * 4)           # overflow: both older batches spill
    assert c.spilled == 4 and c.dropped == 0 and c._depth == 4
    (early,) = c._flush_overflow()                                             # 09:15 closed; 09:16 still forming
    assert early.symbols == ("NIFTY 50",) and events == [early]
    clock[0] = ist(2026, 10, 6, 9, 17, 0, 1).timestamp()
    out = [early, *c._flush_overflow()]
    by_syms = {ev.symbols: ev for ev in out}
    assert events == out and set(by_syms) == {("AAA",), ("BBB",), ("NIFTY 50",)}   # FUT drop refills its index
    assert by_syms[("AAA",)].minutes == (ist(2026, 10, 6, 9, 15), ist(2026, 10, 6, 9, 16))
    assert by_syms[("BBB",)].minutes == (ist(2026, 10, 6, 9, 16),)
    assert by_syms[("NIFTY 50",)].minutes == (ist(2026, 10, 6, 9, 15),)
    assert all(ev.cause == "queue_overflow" for ev in out)
    s = c.stats()
    assert s["queue"]["overflow_gaps"] == 3 and s["symbols"]["gap_open"] == 3 and s["gaps"] == 3


def test_no_overflow_means_no_gap_and_no_refill(tmp_path):
    events, clock = [], [ist(2026, 10, 6, 9, 30).timestamp()]
    c = _overflow_collector(tmp_path, clock, events)
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 15, 5), 100.0)] * 4)          # exactly at the cap: nothing drops
    assert c._flush_overflow() == [] and events == [] and c.dropped == 0 and c.spilled == 0
    assert c.stats()["queue"]["overflow_gaps"] == 0


def test_overflow_refill_dedupes_overlapping_ranges(tmp_path):
    events, clock = [], [ist(2026, 10, 6, 9, 18, 30).timestamp()]
    c = _overflow_collector(tmp_path, clock, events)
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 15, 5), 100.0), kite_tick(11, ist(2026, 10, 6, 9, 16, 5), 100.0)])
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 16, 30), 100.0)] * 4)         # drops 09:15-09:16
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 17, 0), 100.0)] * 4)          # drops 09:16-09:16 (overlap)
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 17, 5), 100.0)] * 4)          # drops 09:17
    (ev,) = c._flush_overflow()                                                # one request covering the union
    assert ev.symbols == ("AAA",) and ev.minutes == tuple(ist(2026, 10, 6, 9, m) for m in (15, 16, 17))
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 16, 0), 100.0)] * 4)          # inside the open refill range
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 18, 0), 100.0)] * 4)
    assert c._flush_overflow() == [] and len(events) == 1                      # not requested twice
    c.clear_gap(["AAA"])                                                       # refill done: a new drop asks again
    clock[0] = ist(2026, 10, 6, 9, 19, 30).timestamp()
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 16, 0), 100.0)] * 4)          # drops the queued 09:18 batch
    (again,) = c._flush_overflow()
    assert again.minutes == (ist(2026, 10, 6, 9, 18),) and len(events) == 2


def test_tick_conversion_handles_naive_exchange_time_as_host_local():
    local = datetime(2026, 10, 6, 9, 15, 7)                                     # what KiteTicker hands out
    t = tick_from_kite(kite_tick(11, local, 101.5, 10, prev_close=100.0), "AAA", datetime.now(UTC))
    assert t.ts_exchange == local.astimezone(UTC) and t.prev_close == 100.0
    assert tick_from_kite({"instrument_token": 1, "last_price": 0}, "A", datetime.now(UTC)) is None
    assert tick_from_kite({"instrument_token": 1, "last_price": float("nan")}, "A", datetime.now(UTC)) is None


BAD_PACKETS = [
    ({"instrument_token": 11, "last_price": float("inf")}, "bad_ltp"),
    ({"instrument_token": 11, "last_price": float("-inf")}, "bad_ltp"),
    ({"instrument_token": 11, "last_price": float("nan")}, "bad_ltp"),
    ({"instrument_token": 11, "last_price": True}, "bad_ltp"),
    ({"instrument_token": 11, "last_price": 101.0, "volume_traded": "12x"}, "bad_volume"),
    ({"instrument_token": 11, "last_price": 101.0, "volume_traded": float("inf")}, "bad_volume"),
    ({"instrument_token": 11, "last_price": 101.0, "last_traded_quantity": 1.5}, "bad_quantity"),
    ({"instrument_token": "11x", "last_price": 101.0}, "bad_token"),
    ({"instrument_token": [11], "last_price": 101.0}, "bad_token"),
    ({"last_price": 101.0}, "bad_token"),
]


@pytest.mark.parametrize("bad,reason", BAD_PACKETS)
def test_t1149_bad_packet_is_dropped_and_the_rest_of_the_batch_survives(tmp_path, bad, reason):
    """T-1149: a malformed / non-finite packet between two good ones once crashed the whole drained batch
    (int('12x') / int(inf)) or reached the strict spool encoder (inf ltp). Now it is dropped with a counted reason."""
    c, _fake, spool = make(tmp_path)
    good1 = kite_tick(11, ist(2026, 10, 6, 9, 15, 1), 100.0, 10, prev_close=99.0)
    good2 = kite_tick(22, ist(2026, 10, 6, 9, 15, 2), 200.0, 20)
    got = []
    c._on_tick([good1, bad, good2])
    assert drain_now(c, got.append) == 2
    assert [(t.symbol, t.ltp) for t in got] == [("AAA", 100.0), ("BBB", 200.0)]       # order kept
    assert c.latest[11]["ltp"] == 100.0                     # the bad packet never replaced the quote
    assert c._live_ticks["AAA"].ltp == 100.0
    assert spool.last_seq == 2
    day = datetime.now(IST).date()
    assert [r.ltp for r in replay_spool(tmp_path, day)] == [100.0, 200.0]
    s = c.stats()
    assert s["bad_ticks"] == 1 and s["bad_tick_reasons"] == {reason: 1}


def test_t2124_ticks_today_counts_accepted_and_rejected_by_reason_and_starts_afresh_each_ist_day(tmp_path):
    """T-2124: System > Data collection shows today's accepted / rejected packets and why. The old stats had only the
    totals since the engine started (bad_tick_reasons), so a restart-free week mixed every day's rejects into "today"."""
    clock = {"t": ist(2026, 10, 28, 15, 29, 0).timestamp()}            # Wed 28 Oct, in session (fixed clock)
    c, _fake, _spool = make(tmp_path, clock=lambda: clock["t"])
    good = kite_tick(11, ist(2026, 10, 28, 15, 29, 0), 100.0, 10)
    c._on_tick([good, {"instrument_token": 11, "last_price": float("inf")}, {"last_price": 1.0}])
    assert drain_now(c, lambda t: None) == 1
    assert c.stats()["ticks_today"] == {"session": "2026-10-28", "accepted": 1, "rejected": 2,
                                        "reasons": {"bad_ltp": 1, "bad_token": 1}}
    clock["t"] = ist(2026, 10, 29, 9, 0, 0).timestamp()                # next IST day, no packet yet: zeros, never yesterday's
    assert c.ticks_today() == {"session": "2026-10-29", "accepted": 0, "rejected": 0, "reasons": {}}
    assert c.stats()["ticks_latest_day"]["session"] == "2026-10-28"   # off-market: the last day with packets, labelled
    c._on_tick([kite_tick(22, ist(2026, 10, 29, 9, 15, 1), 200.0, 20), {"instrument_token": 22, "last_price": -1}])
    assert drain_now(c, lambda t: None) == 1
    assert c.ticks_today() == {"session": "2026-10-29", "accepted": 1, "rejected": 1, "reasons": {"bad_ltp": 1}}
    assert c.stats()["bad_tick_reasons"] == {"bad_ltp": 2, "bad_token": 1}   # the since-start totals are unchanged


def test_t1149_bad_packet_alone_never_updates_quote_or_freshness(tmp_path):
    c, _fake, _spool = make(tmp_path)
    c._on_tick([{"instrument_token": 11, "last_price": float("inf"), "volume_traded": 5}])
    assert drain_now(c, lambda t: None) == 0
    assert 11 not in c.latest and "AAA" not in c._live_ticks
    assert c.stats()["bad_tick_reasons"] == {"bad_ltp": 1}


# ------------------------------------------------------------------ reconnect and gaps
def test_drop_and_reconnect_records_gap_without_duplicate_bars(tmp_path):
    events = []
    c, fake, _ = make(tmp_path, on_gap=events.append)
    got = []
    first = random_walk(11, ist(2026, 10, 6, 9, 15), 4)
    second = random_walk(11, ist(2026, 10, 6, 9, 15), 10, skip=(4, 5, 6))[len(first):]   # minutes 4-6 lost for good
    ages = {}

    async def drive():
        assert await until(lambda: fake.running)
        fake.push(first)
        assert await until(lambda: len(got) == len(first))
        fake.autoconnect = False
        fake.drop()
        await asyncio.sleep(0.2)
        ages["during"] = c.stats()["last_tick_age_s"]
        # T-2669: the library no longer retries; the Collector re-creates the connection after its back-off
        assert await until(lambda: fake.started == 2) and c.stats()["ws"]["state"] == "connecting"
        fake.reconnect()
        assert await until(lambda: c.stats()["ws"]["state"] == "connected")
        fake.push(second)
        assert await until(lambda: len(got) == len(first) + len(second))
        ages["after"] = c.stats()["last_tick_age_s"]

    asyncio.run(run_with(c, got.append, drive))
    assert ages["during"] >= 0.15 and ages["after"] < ages["during"]            # age rises, then resets
    assert fake.started == 2 and fake.max_concurrent == 1 and c.stats()["ws"]["reconnects_today"] == 1
    (ev,) = events
    assert ev.seconds >= 0.15 and ev.symbols == ("AAA",)
    assert c.gap_open_symbols == {"AAA"}
    c.clear_gap(["AAA"])
    assert c.gap_open_symbols == set()
    bb = BarBuilder("AAA")
    bars = []
    for t in got:
        bars += bb.on_tick(t)
    bars += bb.flush(ist(2026, 10, 6, 9, 30))
    opens = [b.ts_open.minute - 15 for b in bars]
    assert opens == sorted(set(opens)) and opens == [0, 1, 2, 3, 7, 8, 9]       # nothing duplicated, gap minutes absent


def test_gap_tracker_ignores_outages_outside_the_session_and_lists_minutes():
    t0 = datetime(2026, 10, 6, 9, 20, 30, tzinfo=IST).timestamp()
    g = GapTracker()
    g.mark_lost(t0)
    ev = g.mark_restored(t0 + 140, ["B", "A"])
    assert ev.symbols == ("A", "B") and [m.minute for m in ev.minutes] == [20, 21, 22]
    night = datetime(2026, 10, 6, 21, 0, tzinfo=IST).timestamp()
    g.mark_lost(night)
    assert g.mark_restored(night + 600, ["A"]) is None


def test_noreconnect_recreates_the_port_with_backoff_and_never_two_at_once(tmp_path):
    c, fake, _ = make(tmp_path)
    got = []

    async def drive():
        assert await until(lambda: fake.running)
        fake.give_up()
        assert await until(lambda: fake.started == 2, 3)
        fake.push([kite_tick(11, ist(2026, 10, 6, 9, 15, 5), 100.0, 5)])
        assert await until(lambda: got)

    asyncio.run(run_with(c, got.append, drive))
    assert fake.stopped >= 1 and fake.max_concurrent == 1                       # FakeTicker asserts on overlap
    assert c.stats()["ws"]["reconnects_today"] == 1


def test_silent_connection_in_session_is_restarted_by_the_watchdog(tmp_path):
    c, fake, _ = make(tmp_path, cfg=make_cfg(stale_after_s=0.15))

    async def drive():
        assert await until(lambda: fake.started >= 2, 3)

    asyncio.run(run_with(c, lambda t: None, drive))
    assert fake.started >= 2


def test_invalid_session_waits_and_picks_up_a_new_token_without_logging_in(tmp_path):
    creds = [(None, None)]
    c, fake, _ = make(tmp_path, credentials=lambda: creds[0])

    async def drive():
        assert await until(lambda: c.stats()["reason"] == "KITE_SESSION_INVALID")
        assert fake.started == 0
        creds[0] = ("key", "new-token")                                          # the server re-login replaced the file
        assert await until(lambda: fake.started == 1, 3)
        assert await until(lambda: c.stats()["reason"] == "OK")

    asyncio.run(run_with(c, lambda t: None, drive))


# ------------------------------------------------------------------ crash between spool write and ack
class CrashNow(BaseException):
    pass


def test_crash_between_spool_write_and_ack_loses_nothing(tmp_path):
    walk = random_walk(11, ist(2026, 10, 6, 9, 15), 12, per_min=5)
    direct = BarBuilder("AAA")
    expect = []
    for d in walk:
        expect += direct.on_tick(tick_from_kite(d, "AAA", datetime.now(UTC)))
    expect += direct.flush(ist(2026, 10, 6, 9, 40))

    c, fake, _ = make(tmp_path)
    seen = []

    def sink(t):
        if len(seen) == 40:
            raise CrashNow()                                                      # spooled, never acked
        seen.append(t)

    async def drive():
        assert await until(lambda: fake.running)
        fake.push(walk[:30])
        assert await until(lambda: len(seen) == 30)
        fake.push(walk[30:])
        await asyncio.sleep(1.0)

    with pytest.raises(CrashNow):
        asyncio.run(run_with(c, sink, drive))

    day = datetime.now(IST).date()
    assert read_ack(tmp_path, day) == 30                                          # only the first batch was acknowledged
    # --- restart: a new process, a new writer on the same spool
    c2, _f2, spool2 = make(tmp_path)
    assert spool2.last_seq == 0
    tail = []
    assert asyncio.run(c2.recover(tail.append, day, c2.checkpoint(day))) == len(walk) - 30
    full = []
    assert asyncio.run(c2.recover(full.append, day)) == len(walk)
    assert spool2.append(full[0]) == len(walk) + 1                                # sequence resumes, not restarts
    bb = BarBuilder("AAA")
    rebuilt = []
    for t in full:
        rebuilt += bb.on_tick(t)
    rebuilt += bb.flush(ist(2026, 10, 6, 9, 40))
    assert rebuilt == expect and len({b.ts_open for b in rebuilt}) == len(rebuilt)


# ------------------------------------------------------------------ credentials and secrecy
class FakeKT:
    instances = []
    MODE_FULL = "full"

    def __init__(self, api_key, token, **kw):
        self.args = (api_key, token, kw)
        self.calls = []
        FakeKT.instances.append(self)

    def connect(self, threaded=False):
        self.calls.append("connect")

    def subscribe(self, tokens):
        self.calls.append(("subscribe", tokens))

    def set_mode(self, mode, tokens):
        self.calls.append(("mode", mode, tokens))

    def close(self):
        self.calls.append("close")


def test_adapter_rereads_the_token_file_on_every_connect_and_never_logs_it(tmp_path, caplog):
    env = tmp_path / ".env.local"
    env.write_text("ZERODHA_API_KEY=k1\nZERODHA_ACCESS_TOKEN=tok-one\n")
    FakeKT.instances.clear()
    states = []
    ad = KiteTickerAdapter(credentials=lambda: read_session_credentials(env), ticker_factory=FakeKT)
    with caplog.at_level(logging.DEBUG):
        ad.start([1, 2], lambda t: None, lambda s, d: states.append((s, d)))
        kt1 = FakeKT.instances[-1]
        kt1.on_connect(kt1, {})
        assert ("subscribe", [1, 2]) in kt1.calls and ("mode", "full", [1, 2]) in kt1.calls
        kt1.on_close(kt1, 1006, "closed access_token=tok-one&api_key=k1")
        ad.stop()
        env.write_text("ZERODHA_API_KEY=k1\nZERODHA_ACCESS_TOKEN=tok-two\n")
        ad.start([1, 2], lambda t: None, lambda s, d: states.append((s, d)))
    kt2 = FakeKT.instances[-1]
    assert kt1.args[:2] == ("k1", "tok-one") and kt2.args[:2] == ("k1", "tok-two")
    assert kt1.args[2] == {"reconnect": False}            # T-2669: the Collector owns reconnects
    assert "close" in kt1.calls
    text = " ".join(f"{s} {d}" for s, d in states) + caplog.text
    assert "tok-one" not in text and "tok-two" not in text
    assert ("connected", "") in states and any(s == "disconnected" for s, _ in states)


def test_adapter_maps_403_to_session_invalid_and_missing_token(tmp_path):
    states = []
    FakeKT.instances.clear()
    ad = KiteTickerAdapter(credentials=lambda: ("k", "t"), ticker_factory=FakeKT)
    ad.start([1], lambda t: None, lambda s, d: states.append(s))
    kt = FakeKT.instances[-1]
    kt.on_close(kt, 1006, "WebSocket connection upgrade failed (403 - Forbidden)")
    kt.on_noreconnect(kt)
    assert states == ["session_invalid", "noreconnect"]
    ad2 = KiteTickerAdapter(credentials=lambda: (None, None), ticker_factory=FakeKT)
    ad2.start([1], lambda t: None, lambda s, d: states.append(s))
    assert states[-1] == "session_invalid" and len(FakeKT.instances) == 1


def test_stats_and_logs_never_contain_the_token(tmp_path, caplog):
    c, fake, _ = make(tmp_path)

    async def drive():
        assert await until(lambda: fake.running)
        fake.drop(f"1006 failed access_token={TOKEN_VALUE}")
        await asyncio.sleep(0.1)

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run_with(c, lambda t: None, drive))
    assert TOKEN_VALUE not in json.dumps(c.stats()) and TOKEN_VALUE not in caplog.text
    for rec in caplog.records:
        assert TOKEN_VALUE not in json.dumps(getattr(rec, "log_fields", {}), default=str)


def test_read_credentials_reads_file_and_falls_back_to_environment(tmp_path, monkeypatch):
    f = tmp_path / "e"
    f.write_text("export ZERODHA_API_KEY='abc'\nKITE_ACCESS_TOKEN=\"xyz\"\n")
    assert read_session_credentials(f) == ("abc", "xyz")
    monkeypatch.setenv("KITE_API_KEY", "ek")
    monkeypatch.delenv("KITE_ACCESS_TOKEN", raising=False)
    assert read_session_credentials(tmp_path / "missing") == ("ek", None)


# ------------------------------------------------------------------ universe
def test_load_universe_from_history_headers_and_fut_csv(tmp_path):
    hist = tmp_path / "minute_history" / "minute"
    hist.mkdir(parents=True)
    for sym, kind, tok in (("AARTI", "STOCK", 1), ("RELIANCE", "STOCK", 738561), ("TCS", "STOCK", 2953217), ("NIFTY 50", "INDEX", 256265),
                           ("NIFTY BANK", "INDEX", 260105), ("NIFTY IT", "INDEX", 259849)):
        (hist / f"{sym.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": sym, "kind": kind, "instrument_token": tok, "interval": "minute", "candles": [[1, 2, 3, 4, 5, 6]]}))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "instruments-NFO-2026-10-05.csv").write_text(
        "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
        "1001,1,NIFTY26OCTFUT,NIFTY,0,2026-10-27,0,0.05,75,FUT,NFO-FUT,NFO\n"
        "1002,2,NIFTY26NOVFUT,NIFTY,0,2026-11-24,0,0.05,75,FUT,NFO-FUT,NFO\n"
        "1003,3,NIFTY26SEPFUT,NIFTY,0,2026-09-29,0,0.05,75,FUT,NFO-FUT,NFO\n"
        "1004,4,BANKNIFTY26OCTFUT,BANKNIFTY,0,2026-10-27,0,0.05,35,FUT,NFO-FUT,NFO\n")
    cfg = SimpleNamespace(universe=SimpleNamespace(indices=("NIFTY 50", "NIFTY BANK"), stocks="fno_all", max_symbols=300))
    u = load_universe(cfg, tmp_path, cache, history_dir=hist, today=datetime(2026, 10, 6).date())
    assert u.tokens == {"NIFTY 50": 256265, "NIFTY BANK": 260105, "AARTI": 1, "RELIANCE": 738561, "TCS": 2953217}
    # T-862: the order is the warm-up order: indices first (old code kept the file order: NIFTY_50.json after AAA...)
    assert list(u.tokens) == ["NIFTY 50", "NIFTY BANK", "AARTI", "RELIANCE", "TCS"]
    assert u.volume_token == {"NIFTY 50": 1001, "NIFTY BANK": 1004}              # nearest unexpired expiry
    assert u.token_symbols()[1001] == "NIFTY 50::FUT" and u.kinds["RELIANCE"] == "STOCK"
    cfg.universe.max_symbols = 3
    assert len(load_universe(cfg, tmp_path, None, history_dir=hist).tokens) == 3
    assert load_universe(cfg, tmp_path, None, history_dir=hist).volume_token == {}   # no cache: volume unknown
    with pytest.raises(NoUniverse):
        load_universe(cfg, tmp_path, None, history_dir=tmp_path / "nothing")


def test_renamed_stock_keeps_one_symbol_per_token_and_health_does_not_crash(tmp_path):
    """T-1442 (live 23 Oct 18:57): Kite renamed ICICIPRULI to ICICILIFE (same instrument_token 4774913). The history
    folder held both files, the universe listed both names on one token, token_symbols() kept only one, and
    Collector.stats() raised KeyError 'ICICILIFE' on every /health and /scanner call. The newest file wins."""
    hist = tmp_path / "minute_history" / "minute"
    hist.mkdir(parents=True)
    for sym, frm, to in (("ICICIPRULI", "2026-08-31", "2026-10-22"), ("ICICILIFE", "2026-10-23", "2026-10-23")):
        (hist / f"{sym}.json").write_text(json.dumps({"symbol": sym, "kind": "STOCK", "instrument_token": 4774913,
                                                      "interval": "minute", "from": frm, "to": to, "candles": []}))
    (hist / "NIFTY_50.json").write_text(json.dumps({"symbol": "NIFTY 50", "kind": "INDEX", "instrument_token": 256265,
                                                    "interval": "minute", "to": "2026-10-23", "candles": []}))
    cfg = SimpleNamespace(universe=SimpleNamespace(indices=("NIFTY 50",), stocks="fno_all", max_symbols=300))
    u = load_universe(cfg, tmp_path, None, history_dir=hist)
    assert u.tokens == {"NIFTY 50": 256265, "ICICILIFE": 4774913}
    assert set(u.token_symbols().values()) == set(u.tokens)
    c, _fake, _ = make(tmp_path, universe=u)
    assert c.stats()["symbols"] == {"subscribed": 2, "ticking": 0, "seen": 0, "gap_open": 0, "gap_sample": []}


# ------------------------------------------------------------------ package rules
def test_no_order_api_and_no_other_service_imports_in_the_package():
    pkg = Path(col.__file__).parent
    bad_call = re.compile("place" + "_order|modify" + "_order|cancel" + "_order")
    bad_import = re.compile(r"^\s*(from|import)\s+(ideas|src|market_data|backtest|trades)\b", re.M)
    for f in pkg.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not bad_call.search(text), f.name
        assert not bad_import.search(text), f.name


def test_t896_finnifty_index_and_its_volume_future_join_the_universe(tmp_path):
    """T-896: the engine tracks NIFTY FIN SERVICE (FINNIFTY legs on Trades get a spot, T-850); its volume comes from
    the nearest FINNIFTY future like the other indices."""
    hist = tmp_path / "minute_history" / "minute"
    hist.mkdir(parents=True)
    for sym, tok in (("NIFTY 50", 256265), ("NIFTY BANK", 260105), ("NIFTY FIN SERVICE", 257801)):
        (hist / f"{sym.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": sym, "kind": "INDEX", "instrument_token": tok, "interval": "minute", "candles": [[1, 2, 3, 4, 5, 6]]}))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "instruments-NFO-2026-10-05.csv").write_text(
        "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
        "2001,1,FINNIFTY26OCTFUT,FINNIFTY,0,2026-10-27,0,0.05,65,FUT,NFO-FUT,NFO\n")
    from collector.config import load_config
    indices = tuple(load_config().universe.indices)
    assert "NIFTY FIN SERVICE" in indices
    cfg = SimpleNamespace(universe=SimpleNamespace(indices=indices, stocks="none", max_symbols=300))
    u = load_universe(cfg, tmp_path, cache, history_dir=hist, today=datetime(2026, 10, 6).date())
    assert u.tokens["NIFTY FIN SERVICE"] == 257801 and u.volume_token["NIFTY FIN SERVICE"] == 2001
