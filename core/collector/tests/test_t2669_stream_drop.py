"""T-2669 (live 2 Nov 2026 11:03:33-11:04:59 IST): the Kite price stream dropped; Kite's library retried its WebSocket
handshake every ~5 s (19 tries in 2 minutes, "opening handshake timeout", code 1006), reconnected by itself, and the
engine then stayed DEGRADED for the rest of the session. Root causes fixed here, each test fails on the old code:
1. the library's own reconnect (5 s cap) hammered Kite: the Collector now owns reconnects, exponential with jitter and a
   cap (settings registry engine.ws), one log line per attempt with the reason;
2. the index FUT ("NIFTY 50::FUT") was left gap-open after a multi-minute outage: no refill ever cleared it, so
   /health said DEGRADED "DATA_GAP" until the 16:06 restart; it now folds into its index and clears with its refill;
3. a refill's corrected Kite minutes reached only the stored file and the next 5-minute flush rewrote them from the
   partial live bars (every 11:03 / 11:04 bar of 2 Nov stayed a partial TICKS bar); they now replace the live ones.
SIMULATED ticker (FakeTicker), fixed clock, no Kite, no network."""
import asyncio
import logging

import pytest

from collector import config
from collector.collector import reconnect_delay
from collector.health import build_health

try:
    from .fake_ticker import ist, kite_tick
    from .test_collector import make
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist, kite_tick
    from test_collector import make

HANDSHAKE = "1006 connection was closed uncleanly (WebSocket opening handshake timeout)"
PACKAGES = {p: "1" for p in ("pyarrow", "polars", "duckdb", "numba")}


def _cfg():
    raw = config.load_config().as_dict()
    raw["enabled"] = True
    return config.parse_config(raw)


def test_backoff_doubles_from_the_base_to_the_cap_and_jitter_only_shortens():
    cfg = _cfg()
    base, cap, jitter = cfg.ws.reconnect_interval_s, cfg.ws.reconnect_max_s, cfg.ws.reconnect_jitter
    assert (base, cap, jitter) == (5.0, 60.0, 0.2)                      # settings registry engine.ws
    assert [reconnect_delay(n, base, cap, jitter, 0.0) for n in range(1, 8)] == [5, 10, 20, 40, 60, 60, 60]
    assert [round(reconnect_delay(n, base, cap, jitter, 0.999999), 2) for n in (1, 5)] == [4.0, 48.0]
    assert reconnect_delay(30, base, cap, jitter, 0.5) == 54.0          # the cap holds however many attempts


def _step(c, sink=lambda t: None):
    c._apply_states()
    c._drain_once(sink)
    c._supervise()


def _ticks(c, fake, at_epoch):
    from datetime import datetime
    from collector.bars import IST
    ts = datetime.fromtimestamp(at_epoch, IST)
    fake.push([kite_tick(tok, ts, 100.0 + tok, 1000) for tok in (11, 22, 77, 99)])


def test_a_dropped_stream_is_reconnected_with_backoff_then_degraded_clears_to_ready(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="collector.collector")
    cfg = _cfg()
    clock = [ist(2026, 11, 2, 11, 3, 0).timestamp()]
    c, fake, _ = make(tmp_path, cfg=cfg, clock=lambda: clock[0], rand=lambda: 0.5)
    _step(c)                                                            # first connect
    _step(c)
    assert fake.started == 1 and c.stats()["ws"]["state"] == "connected"
    _ticks(c, fake, clock[0])
    _step(c)

    # 11:03:33 the stream drops; every new handshake times out after 3 s (as on 2 Nov) for two minutes
    clock[0] = ist(2026, 11, 2, 11, 3, 33).timestamp()
    fake.autoconnect = False
    fake.drop(HANDSHAKE)
    _step(c)
    started_at = {}
    end = clock[0] + 120
    while clock[0] < end:
        clock[0] += 0.5
        _step(c)
        if fake.running and c.stats()["ws"]["state"] == "connecting":
            started_at.setdefault(fake.started, clock[0])
            if clock[0] - started_at[fake.started] >= 3.0:
                fake.drop(HANDSHAKE)
    retries = fake.started - 1
    scheduled = [r.log_fields for r in caplog.records if getattr(r, "log_event", "") == "ws_reconnect_scheduled"]
    # old code: the Collector waited for the library (no restart at all here; live, 19 tries in 2 minutes)
    assert 3 <= retries <= 5 and fake.max_concurrent == 1
    assert [s["delay_s"] for s in scheduled][:4] == [4.5, 9.0, 18.0, 36.0]
    assert [s["attempt"] for s in scheduled] == list(range(1, len(scheduled) + 1))
    assert all("handshake timeout" in s["reason"] for s in scheduled)

    # the stream comes back; ticks flow again
    fake.autoconnect = True
    if fake.running:                                                    # the handshake in flight fails too
        fake.drop(HANDSHAKE)
    events = []
    c._on_gap = events.append
    for _ in range(400):
        clock[0] += 0.5
        _step(c)
        if c.stats()["ws"]["state"] == "connected":
            break
    assert c.stats()["ws"]["state"] == "connected" and fake.max_concurrent == 1
    _ticks(c, fake, clock[0])
    _step(c)
    assert c._attempt == 0                                              # data flows: the back-off starts afresh
    (ev,) = events
    assert ev.symbols == ("AAA", "BBB", "NIFTY 50")                     # old code: also "NIFTY 50::FUT"

    def health():
        return build_health(cfg=cfg, packages=PACKAGES, universe_error=None, config_error=None, session_open=True,
                            collector=c.stats(), signals={}, cpu_guard={"ok": True}, warmup={"state": "done"},
                            disk={"low": False}, clock_skew_s=0, indicator_backend="fixture", store_error=None,
                            gateway={})
    degraded = health()
    assert degraded["status"] == "DEGRADED" and "DATA_GAP: 3 symbols (AAA, BBB, NIFTY 50)" in degraded["reason"]
    c.clear_gap(["AAA", "BBB", "NIFTY 50"])                              # what the runtimes' refills clear
    ready = health()
    assert ready["status"] == "READY", ready["reason"]                  # old code: DEGRADED "DATA_GAP: 1 symbols"


def test_a_handshake_that_never_answers_is_given_up_and_retried(tmp_path):
    cfg = _cfg()
    clock = [ist(2026, 11, 2, 11, 3, 0).timestamp()]
    c, fake, _ = make(tmp_path, cfg=cfg, clock=lambda: clock[0], rand=lambda: 0.0)
    fake.autoconnect = False
    _step(c)
    assert fake.started == 1 and c.stats()["ws"]["state"] == "connecting"
    clock[0] += 46                                                      # the library reported nothing at all
    _step(c)
    assert not fake.running and c.stats()["ws"]["state"] == "disconnected"
    clock[0] += 5
    _step(c)
    assert fake.started == 2


def test_a_refill_keeps_kites_corrected_minutes_in_the_live_series(tmp_path):
    pytest.importorskip("pyarrow")
    pytest.importorskip("polars")
    pytest.importorskip("duckdb")
    pytest.importorskip("numba")
    from types import SimpleNamespace

    from collector.tests.test_service import DAY, at
    from collector.tests.test_t2494_gap_refill import _engine
    from collector.types import Bar

    clock = [at(11, 10)]
    hist = Bar("AAA", "1m", at(11, 4), 100.0, 101.0, 99.0, 100.5, 5000, "HIST", 3)

    async def fetch(*_args):
        return [hist]
    eng, rt = _engine(tmp_path, clock, fetch)
    eng.parquet = None
    built = []
    eng._mods["bars"] = SimpleNamespace(reconcile=lambda *a, **k: SimpleNamespace(replace=[hist], backfill=[]))
    eng._build_series = lambda _sym, _history, today, *_rest: built.append(list(today)) or object()
    rt.today = [Bar("AAA", "1m", at(11, 4), 100.2, 100.2, 100.1, 100.1, 9000, "TICKS", 3)]   # 11:04: 3 ticks
    rt.bar_holes = [(at(11, 3), at(11, 5))]

    asyncio.run(eng._backfill(["AAA"], DAY, gap_start=at(11, 3), gap_end=at(11, 4)))
    (today,) = built
    assert today[-1] is hist                                            # old code: only the stored file got it
    assert rt.bar_holes == [] and rt.gap_pending is False
