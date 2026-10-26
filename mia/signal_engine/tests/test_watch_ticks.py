"""Price watch (8 Oct 2026): the Tracker's open-position contracts ride the engine's ONE Kite WebSocket. Watched ticks
update `latest` only (never spool, bars or signals); the set is leased, capped inside Kite's 3000 per connection."""
import asyncio
import json
import time
from types import SimpleNamespace

from signal_engine import collector as col
from signal_engine.collector import KiteTickerAdapter
from signal_engine.spool import replay_spool

try:
    from .fake_ticker import FakeTicker, ist, kite_tick
    from .test_collector import FakeKT, make, make_cfg, run_with, until
except ImportError:                                                     # pragma: no cover
    from fake_ticker import FakeTicker, ist, kite_tick
    from test_collector import FakeKT, make, make_cfg, run_with, until


class WatchTicker(FakeTicker):
    def __init__(self):
        super().__init__()
        self.subs, self.unsubs = [], []

    def subscribe(self, tokens):
        self.subs.append(list(tokens))

    def unsubscribe(self, tokens):
        self.unsubs.append(list(tokens))


def test_watched_option_ticks_update_latest_only_on_the_same_connection(tmp_path):
    port = WatchTicker()
    c, _, spool = make(tmp_path, port=port)
    got = []

    async def drive():
        assert await until(lambda: port.running)
        c.want([11415554])                                              # a held NFO option (not in the universe)
        assert await until(lambda: port.subs == [[11415554]])
        seq = c.watch_seq
        waiter = asyncio.create_task(c.wait_watch(seq, timeout=2))
        port.push([kite_tick(11415554, ist(2026, 10, 8, 10, 0, 1), 167.15)])
        assert await asyncio.wait_for(waiter, 2) == seq + 1             # the stream reader wakes on the tick
        view = c.watch_view([11415554])
        assert view["ticks"]["11415554"]["ltp"] == 167.15 and view["ws"]["connected"] is True
        assert view["ticks"]["11415554"]["exchange_ts"].startswith("2026-10-08T04:30:01")

    asyncio.run(run_with(c, got.append, drive))
    assert port.started == 1                                            # no second connection
    assert got == [] and c.unknown_tokens == 0 and spool.last_seq == 0  # never spooled, never a bar
    assert c.stats()["watch"]["subscribed"] == 1


def test_watched_tick_keeps_the_contracts_own_last_trade_time(tmp_path):
    """T-976 (applied with the T-971 rebuild): the watch tick keeps Kite's full-mode last_trade_time as last_trade_ts,
    separately from the exchange timestamp, so the card's 'minutes since the last trade' is filled for WS quotes."""
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port)

    async def drive():
        assert await until(lambda: port.running)
        c.want([11415554])
        assert await until(lambda: port.subs == [[11415554]])
        seq = c.watch_seq
        waiter = asyncio.create_task(c.wait_watch(seq, timeout=2))
        tick = kite_tick(11415554, ist(2026, 10, 8, 10, 0, 1), 167.15)
        tick["last_trade_time"] = ist(2026, 10, 8, 9, 57, 30)            # last traded 2.5 minutes before the tick
        port.push([tick])
        await asyncio.wait_for(waiter, 2)
        row = c.watch_view([11415554])["ticks"]["11415554"]
        assert row["exchange_ts"].startswith("2026-10-08T04:30:01")
        assert row["last_trade_ts"].startswith("2026-10-08T04:27:30")
        port.push([kite_tick(11415554, ist(2026, 10, 8, 10, 0, 2), 167.2)])   # no last_trade_time: None, not a guess
        assert await until(lambda: c.watch_view([11415554])["ticks"]["11415554"]["ltp"] == 167.2)
        assert c.watch_view([11415554])["ticks"]["11415554"]["last_trade_ts"] is None

    asyncio.run(run_with(c, lambda _: None, drive))


def test_lease_expiry_unsubscribes_and_the_cap_refuses(tmp_path):
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, cfg=make_cfg(watch_max=2), clock=lambda: clock[0])
    assert c.watch_max == 2
    assert c.want([1, 2, 3]) == [3] and c.watch_refused == 1
    c._apply_watch()
    assert port.subs == [[1, 2]]
    clock[0] += col.WATCH_LEASE_S + 1
    c.want([2])                                                         # 2 renewed, 1 not
    c._apply_watch()
    assert port.unsubs == [[1]] and c.stats()["watch"]["subscribed"] == 1


def test_t1967_a_contract_read_each_minute_or_each_five_minute_pass_stays_subscribed(tmp_path):
    """Live 26 Oct: the 30 s lease lapsed between reads 60 s / 300 s apart, so every read re-subscribed a contract with no
    tick yet and fell to Kite REST (3,688 watch changes, 2,664 REST quote calls for 2,673 option-quotes reads). A
    contract read on those cadences is never unsubscribed between reads; one no longer read is still dropped."""
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, clock=lambda: clock[0])
    c.want([9011, 9022])
    c._apply_watch()
    for minute in range(1, 11):                     # 10 minutes: 9011 read every minute, 9022 every 5 minutes
        clock[0] += 60.0
        c._apply_watch()
        c.want([9011] + ([9022] if minute % 5 == 0 else []))
        c._apply_watch()
    assert port.unsubs == [] and port.subs == [[9011, 9022]]   # old code: dropped and re-added every cycle
    clock[0] += col.WATCH_LEASE_S + 1
    c._apply_watch()
    assert sorted(port.unsubs[0]) == [9011, 9022]


def test_cap_stays_inside_kite_3000_per_connection(tmp_path):
    c, _, _ = make(tmp_path, cfg=make_cfg(watch_max=5000))
    assert c.watch_max == col.KITE_INSTRUMENTS_PER_CONNECTION - 4        # the test universe has 4 tokens


def test_adapter_adds_watch_tokens_live_and_on_every_reconnect(tmp_path):
    FakeKT.instances.clear()
    ad = KiteTickerAdapter(credentials=lambda: ("k", "t"), ticker_factory=FakeKT, mode="full")
    ad.subscribe([500])                                                 # before connect: remembered
    ad.start([1, 2], lambda t: None, lambda s, d: None)
    kt = FakeKT.instances[-1]
    kt.on_connect(kt, {})
    assert ("subscribe", [1, 2, 500]) in kt.calls and ("mode", "full", [1, 2, 500]) in kt.calls
    ad.subscribe([600])                                                 # live: sent on the open socket
    assert ("subscribe", [600]) in kt.calls and ("mode", "full", [600]) in kt.calls
    kt.on_close(kt, 1006, "lost")
    kt.on_connect(kt, {})                                               # library reconnect: everything again
    assert kt.calls.count(("subscribe", [1, 2, 500, 600])) == 1


def test_ticks_endpoints_lease_and_stream():
    from fastapi.testclient import TestClient
    from signal_engine.service import create_app

    class Col:
        def __init__(self):
            self.wanted, self.watch_seq = [], 1
            self.latest = {7: {"ltp": 10.5, "exchange_ts": "2026-10-08T04:30:00+00:00",
                               "recv_ts": "2026-10-08T04:30:00.2+00:00", "recv_epoch": time.time()}}

        def want(self, tokens, tier="D"):
            assert tier == "D"                                          # DF-4: the Tracker's positions default to tier D
            self.wanted.append(list(tokens))
            return []

        def watch_view(self, tokens):
            return {"ws": {"state": "connected", "connected": True},
                    "ticks": {str(t): {**self.latest[t], "age_s": 0.1} for t in tokens if t in self.latest}}

        async def wait_watch(self, after, timeout):
            return self.watch_seq

    engine = SimpleNamespace(collector=Col(), disabled=False)
    client = TestClient(create_app(engine))
    body = client.get("/ticks/latest", params={"tokens": "7,8"}).json()
    assert body["ticks"]["7"]["ltp"] == 10.5 and "8" not in body["ticks"] and engine.collector.wanted == [[7, 8]]
    assert client.get("/ticks/latest", params={"tokens": "7;drop"}).status_code == 422
    with client.stream("GET", "/ticks/stream", params={"tokens": "7", "once": "true"}) as response:
        for line in response.iter_lines():
            if line.startswith("data:"):
                payload = json.loads(line[5:])
                break
    assert payload["ticks"]["7"]["ltp"] == 10.5 and payload["ws"]["connected"] is True
    off = TestClient(create_app(SimpleNamespace(collector=None, disabled=True))).get("/ticks/latest", params={"tokens": "7"})
    assert off.json()["ws"]["connected"] is False
