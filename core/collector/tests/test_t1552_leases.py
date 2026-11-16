"""T-1552 / T-1553 stage 3: bar leases on the collector (added / renewed / expired / capped), the tick tape of leased
contracts, and the order-update passthrough. Fakes only: no Kite, no network, no order API."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


from collector import collector as col
from collector.spool import replay_spool

try:
    from .fake_ticker import ist, kite_tick
    from .test_collector import make, make_cfg, run_with, until
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from fake_ticker import ist, kite_tick
    from test_collector import make, make_cfg, run_with, until
    from test_watch_ticks import WatchTicker

CE, PE, CE2 = 12001, 12002, 12003


def leases_cfg(**kw):
    cfg = make_cfg(watch_max=kw.pop("watch_max", 1000))
    lease = dict(enabled=True, max_contracts=400, ttl_s=300.0, max_ttl_s=900.0, backfill=True, backfill_sessions=1)
    lease.update(kw)
    cfg.leases = SimpleNamespace(**lease)
    return cfg


def test_lease_added_subscribes_the_contract_and_renewal_keeps_it(tmp_path):
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, cfg=leases_cfg(), clock=lambda: clock[0])
    out = c.lease_bars({CE: "NIFTY26OCT24500CE"}, tier="C")
    assert out == {"started": [CE], "renewed": [], "refused": {}}
    assert c.bar_leased(CE) and c._watch_lease[CE] == 1360.0           # a bar lease is also a watch lease (ttl + renew margin)
    c._apply_watch()
    assert port.subs == [[CE]]                                          # on the same connection
    clock[0] = 1100.0
    assert c.lease_bars({CE: "NIFTY26OCT24500CE"}, tier="D")["renewed"] == [CE]
    assert c._bar_lease[CE]["tier"] == "D" and c._bar_lease[CE]["end"] == 1460.0
    c.want([CE], 30, "C")                                               # a 30 s price read never shortens it
    assert c._watch_lease[CE] == 1460.0
    view = c.bar_lease_view()
    assert view["count"] == 1 and view["leases"][0]["symbol"] == "NIFTY26OCT24500CE"
    assert "3000 instruments" in view["cap_source"] and c.stats()["bar_leases"]["leased"] == 1


def test_lease_expires_after_its_ttl_and_renew_margin_and_ends_the_series(tmp_path):
    clock = [1000.0]
    port = WatchTicker()
    c, _, _ = make(tmp_path, port=port, cfg=leases_cfg(), clock=lambda: clock[0])
    ended = []
    c.on_bar_lease_end = lambda token, symbol, reason: ended.append((token, symbol, reason))
    c.lease_bars({CE: "NIFTY26OCT24500CE"}, ttl_s=60)
    c._apply_watch()
    clock[0] = 1119.0
    c._apply_watch()
    assert c.bar_leased(CE) and ended == []
    clock[0] = 1121.0
    c._apply_watch()
    assert not c.bar_leased(CE) and ended == [(CE, "NIFTY26OCT24500CE", "EXPIRED")]
    assert port.unsubs == [[CE]] and c.bar_lease_expired == 1


def test_lease_is_capped_by_max_contracts_and_by_the_watch_room(tmp_path):
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=leases_cfg(max_contracts=1), clock=lambda: 1000.0)
    assert c.bar_lease_max == 1
    out = c.lease_bars({CE: "NIFTY26OCT24500CE", PE: "NIFTY26OCT24500PE"})
    assert out["started"] == [CE] and out["refused"] == {PE: "CAP"}
    c2, _, _ = make(tmp_path / "b", port=WatchTicker(), cfg=leases_cfg(watch_max=1, max_contracts=5), clock=lambda: 1000.0)
    assert c2.bar_lease_max == 1                                        # never above the watch room
    c2.want([999], 30, "D")                                             # the room is held by a position price
    assert c2.lease_bars({CE: "NIFTY26OCT24500CE"}, tier="C")["refused"] == {CE: "WATCH_CAP"}
    assert c2.bar_lease_refused == {"WATCH_CAP": 1}


def test_lease_refuses_universe_tokens_bad_and_taken_symbols(tmp_path):
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=leases_cfg(), clock=lambda: 1000.0)
    out = c.lease_bars({11: "AAA", CE: "../etc", PE: "AAA", CE2: "NIFTY26OCT24500CE"})
    assert out["refused"] == {11: "UNIVERSE", CE: "BAD_SYMBOL", PE: "BAD_SYMBOL"} and out["started"] == [CE2]
    assert c.lease_bars({CE: "NIFTY26OCT24500CE"})["refused"] == {CE: "SYMBOL_TAKEN"}   # one symbol, one token
    off, _, _ = make(tmp_path / "off", port=WatchTicker(), cfg=leases_cfg(enabled=False), clock=lambda: 1000.0)
    assert off.lease_bars({CE: "NIFTY26OCT24500CE"})["refused"] == {CE: "DISABLED"}


def test_a_half_rupee_strike_is_leased_and_a_dot_elsewhere_stays_refused(tmp_path):
    """T-2892: live 6 Nov WIPRO26NOV202.5CE was refused BAD_SYMBOL every minute, so its bars came from Kite history."""
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=leases_cfg(), clock=lambda: 1000.0)
    out = c.lease_bars({CE: "WIPRO26NOV202.5CE", PE: "..", CE2: "A.B"})
    assert out["started"] == [CE] and out["refused"] == {PE: "BAD_SYMBOL", CE2: "BAD_SYMBOL"}
    assert c.bar_lease_view()["leases"][0]["symbol"] == "WIPRO26NOV202.5CE"


def test_a_watch_eviction_by_a_position_ends_the_bar_lease(tmp_path):
    c, _, _ = make(tmp_path, port=WatchTicker(), cfg=leases_cfg(watch_max=1), clock=lambda: 1000.0)
    ended = []
    c.on_bar_lease_end = lambda token, symbol, reason: ended.append(reason)
    c.lease_bars({CE: "NIFTY26OCT24500CE"}, tier="C")
    assert c.want([999], 30, "D") == []                                 # a position evicts the contract lease
    c._apply_watch()
    assert ended == ["EVICTED"] and not c.bar_leased(CE)


def test_leased_contract_ticks_are_spooled_like_the_universe_and_reach_the_sink(tmp_path):
    """T-1553: the leased contract's ticks go to the spool (compacted per symbol into the day's tick tape) and to the
    engine's sink; a plain watch token still feeds latest only."""
    port = WatchTicker()
    c, _, spool = make(tmp_path, port=port, cfg=leases_cfg())
    got = []

    async def drive():
        assert await until(lambda: port.running)
        c.lease_bars({CE: "NIFTY26OCT24500CE"})
        c.want([PE], 30, "C")                                           # watch only
        assert await until(lambda: CE in c._watch_on and PE in c._watch_on)
        port.push([kite_tick(CE, ist(2026, 10, 26, 10, 0, 1), 101.5, 5000),
                   kite_tick(PE, ist(2026, 10, 26, 10, 0, 1), 88.0, 4000),
                   kite_tick(11, ist(2026, 10, 26, 10, 0, 1), 500.0, 100)])
        assert await until(lambda: len(got) == 2)

    asyncio.run(run_with(c, got.append, drive))
    assert sorted(t.symbol for t in got) == ["AAA", "NIFTY26OCT24500CE"]
    day = got[0].ts_recv.astimezone(timezone(timedelta(hours=5, minutes=30))).date()
    taped = [t for t in replay_spool(tmp_path, day)]
    assert {(t.token, t.symbol) for t in taped} == {(11, "AAA"), (CE, "NIFTY26OCT24500CE")}
    assert c.latest[PE]["ltp"] == 88.0 and c.unknown_tokens == 0


def test_leased_contract_tape_is_compacted_per_symbol(tmp_path):
    import pyarrow  # noqa: F401
    from collector.store import ParquetStore
    port = WatchTicker()
    c, _, spool = make(tmp_path, port=port, cfg=leases_cfg())
    got = []

    async def drive():
        assert await until(lambda: port.running)
        c.lease_bars({CE: "NIFTY26OCT24500CE"})
        assert await until(lambda: CE in c._watch_on)
        port.push([kite_tick(CE, ist(2026, 10, 26, 10, 0, s), 100 + s, 5000 + s) for s in range(1, 6)])
        assert await until(lambda: len(got) == 5)

    asyncio.run(run_with(c, got.append, drive))
    spool.sync()
    day = got[0].ts_recv.astimezone(timezone(timedelta(hours=5, minutes=30))).date()
    counts = ParquetStore(tmp_path).compact_ticks(day)
    assert counts["NIFTY26OCT24500CE"] == 5
    assert ParquetStore(tmp_path).part_path("ticks", "NIFTY26OCT24500CE", day).is_file()


class OrderTicker:
    """Fake KiteTicker for the adapter: records the callbacks the adapter sets."""
    MODE_FULL = "full"

    def __init__(self, *a, **kw):
        self.on_order_update = None

    def connect(self, threaded=True):
        pass


def test_order_updates_pass_through_with_allowed_fields_only(tmp_path):
    """T-1552 item 5: KiteTicker on_order_update -> the collector's ring buffer, account identifiers dropped."""
    made = []

    def factory(*a, **kw):
        made.append(OrderTicker())
        return made[-1]

    port = col.KiteTickerAdapter(credentials=lambda: ("key", "tok"), ticker_factory=factory)
    c, _, _ = make(tmp_path, port=port, cfg=leases_cfg())
    port.start([11], lambda raws: None, lambda *a: None)
    update = {"order_id": "2410260001", "status": "COMPLETE", "tradingsymbol": "NIFTY26OCT24500CE",
              "instrument_token": CE, "transaction_type": "BUY", "quantity": 75, "filled_quantity": 75,
              "average_price": 101.5, "exchange_timestamp": datetime(2026, 10, 26, 10, 0, 5),
              "user_id": "AB1234", "placed_by": "AB1234", "app_id": 1, "checksum": "x", "guid": "g"}
    made[0].on_order_update(made[0], update)
    made[0].on_order_update(made[0], {"no": "order id"})               # not an order: ignored
    assert c._drain_orders() == 1
    view = c.order_updates(0)
    assert view["seq"] == 1 and view["missed"] is False and len(view["updates"]) == 1
    order = view["updates"][0]["order"]
    assert order["order_id"] == "2410260001" and order["status"] == "COMPLETE" and order["filled_quantity"] == 75
    assert order["exchange_timestamp"] == "2026-10-26T10:00:05"
    assert not {"user_id", "placed_by", "app_id", "checksum", "guid"} & set(order)
    assert c.order_updates(1)["updates"] == [] and c.stats()["order_updates"]["received"] == 1


def test_order_updates_ring_reports_missed(tmp_path):
    c, _, _ = make(tmp_path, cfg=leases_cfg())
    for i in range(col.ORDER_UPDATES_KEPT + 5):
        c._on_order_update({"order_id": str(i), "status": "OPEN"})
        c._drain_orders()
    view = c.order_updates(0)
    assert view["first_seq"] == 6 and view["missed"] is True
    assert c.order_updates(view["seq"])["missed"] is False


def test_order_updates_wake_a_waiting_reader(tmp_path):
    c, _, _ = make(tmp_path, cfg=leases_cfg())

    async def go():
        waiter = asyncio.create_task(c.wait_orders(0, timeout=2))
        await asyncio.sleep(0.01)
        c._on_order_update({"order_id": "1", "status": "OPEN"})
        c._drain_orders()
        return await asyncio.wait_for(waiter, 2)

    assert asyncio.run(go()) == 1
