"""T-3195: a stock new on the morning scan goes on the stream the same day through a lease, with no collector restart. A stock the
collector took at start is not leased or not asked for twice, and its reader asks for the leased series only when it holds one.
Fake engine answers only (no Kite, no network)."""
import asyncio
from datetime import date, datetime, timedelta, timezone

from ideas import bar_source
from ideas.candles import Candle
from ideas.ideas import ports, stream_leases
from ideas.ideas.service import IdeasService
from ideas.ideas.stream_leases import StreamLeases, scan_stock_targets

DAY, NEXT = date(2026, 11, 9), date(2026, 11, 10)
NEW, HELD = 7001, 7002
T0 = datetime(2026, 11, 9, 4, 0, tzinfo=timezone.utc)   # 09:30 IST
MIN = timedelta(minutes=1)


def run(coro):
    return asyncio.run(coro)


class Reply:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class Client:
    def __init__(self, refused=None, down=False):
        self.posts, self.refused, self.down = [], refused or {}, down

    async def post(self, url, json=None, timeout=None, headers=None):
        self.posts.append(json)
        if self.down:
            raise OSError("engine down")
        rows = [r["token"] for r in json["contracts"]]
        return Reply({"started": [t for t in rows if t not in self.refused], "renewed": [],
                      "refused": {str(t): why for t, why in self.refused.items() if t in rows}})


def leases():
    return StreamLeases(base="http://e", clock=lambda: 1000.0)


def test_only_stocks_the_collector_did_not_take_are_wanted_best_first():
    tokens = {"NEWCO": NEW, "EVENING": 5, "INFY": 6, "BAJAJ-AUTO": 7, "NOTOKEN!": 8}
    wanted = scan_stock_targets(["BAJAJ-AUTO", "NEWCO", "EVENING", "INFY", "UNLISTED"], tokens, {"EVENING", "INFY"})
    assert list(wanted.items()) == [(7, "BAJAJ-AUTO"), (NEW, "NEWCO")]


def test_a_new_stock_is_leased_in_tier_c_and_renewed_by_the_next_pass():
    held, client = leases(), Client()
    run(held.lease_stocks(client, {NEW: "NEWCO"}, DAY))
    run(held.lease_stocks(client, {NEW: "NEWCO"}, DAY))
    assert client.posts == [{"contracts": [{"token": NEW, "symbol": "NEWCO"}], "tier": "C",
                             "ttl_s": stream_leases.LEASE_TTL_S}] * 2
    assert held.stock_tokens == {NEW} and held.counters["stock_leased"] == 1


def test_a_stock_already_on_the_stream_is_asked_once_a_day_and_is_not_read_as_leased():
    held, client = leases(), Client(refused={HELD: "UNIVERSE"})
    run(held.lease_stocks(client, {NEW: "NEWCO", HELD: "ONSTREAM"}, DAY))
    assert held.stock_tokens == {NEW} and held.counters["stock_on_stream"] == 1 and held.counters["stock_refused"] == 0
    run(held.lease_stocks(client, {NEW: "NEWCO", HELD: "ONSTREAM"}, DAY))
    assert [r["token"] for r in client.posts[-1]["contracts"]] == [NEW]
    run(held.lease_stocks(client, {HELD: "ONSTREAM"}, NEXT))     # a new day asks again: the collector read a new list
    assert [r["token"] for r in client.posts[-1]["contracts"]] == [HELD]


def test_no_room_is_asked_again_next_pass():
    held, client = leases(), Client(refused={NEW: "CAP"})
    run(held.lease_stocks(client, {NEW: "NEWCO"}, DAY))
    run(held.lease_stocks(client, {NEW: "NEWCO"}, DAY))
    assert len(client.posts) == 2 and held.stock_tokens == set() and held.counters["stock_refused"] == 1


def test_the_lease_room_of_the_stocks_has_a_ceiling_kept_best_first():
    held, client = leases(), Client()
    many = {100 + i: f"S{i}" for i in range(stream_leases.STOCK_LEASE_MAX + 3)}
    run(held.lease_stocks(client, many, DAY))
    rows = client.posts[-1]["contracts"]
    assert len(rows) == stream_leases.STOCK_LEASE_MAX and held.counters["stock_over_max"] == 3
    assert 100 in held.stock_tokens and 100 + stream_leases.STOCK_LEASE_MAX not in held.stock_tokens


def test_an_engine_that_is_down_never_fails_the_pass():
    held, client = leases(), Client(down=True)
    assert run(held.lease_stocks(client, {NEW: "NEWCO"}, DAY))["failed"] == 1
    assert held.stock_tokens == set()


class Engine(bar_source.EngineBars):
    def __init__(self):
        super().__init__(base="http://engine.test", clock=lambda: 0.0)
        self.asked = []

    async def minute_bars(self, client, token, since, leased=False):
        self.asked.append(leased)
        bars = [Candle(T0 + i * MIN, T0 + (i + 1) * MIN, 10.0, 11.0, 9.5, 10.5, 100, True, "1m") for i in range(3)]
        return bars, T0, T0 + 3 * MIN


def read(engine):
    async def history(*_):
        raise AssertionError("the engine proves the window")
    return run(bar_source.read_candles(NEW, "1m", T0, T0 + 2 * MIN, history=history, engine=engine, client=object(),
                                       mode=bar_source.ENGINE))


def test_the_reader_asks_for_the_leased_series_only_for_a_stock_on_a_lease():
    engine = Engine()
    assert len(read(engine)) == 3 and engine.asked == [False]    # as before: not on a lease
    engine.leased_stocks = {NEW}
    assert len(read(engine)) == 3 and engine.asked[-1] is True   # no history read: the stream answered


def service_with(client):
    service = IdeasService.__new__(IdeasService)
    service.engine_bars = bar_source.EngineBars(base="http://e")
    service.stream_leases = leases()
    service.manager = type("M", (), {"client": client})()
    service._evening_list = lambda day: {"EVENING"}
    return service


SCAN = {"watchlist": ["INFY", "NEWCO", "EVENING"]}
TOKENS = {"INFY": 1, "EVENING": 2, "NEWCO": NEW}
OPTIONS = {"INFY": []}


def test_the_fast_pass_leases_the_new_stock_and_tells_the_reader(monkeypatch):
    monkeypatch.setattr(ports, "bars", lambda: None)
    service = service_with(Client())
    run(service._lease_scan_stocks(DAY, {}, TOKENS, OPTIONS, SCAN))
    assert [r["symbol"] for r in service.manager.client.posts[0]["contracts"]] == ["NEWCO"]
    assert service.engine_bars.leased_stocks == {NEW}
    run(service._lease_scan_stocks(DAY, {}, TOKENS, OPTIONS, {"watchlist": ["INFY"]}))    # off the scan: no longer held or read
    assert service.engine_bars.leased_stocks == set() and len(service.manager.client.posts) == 1


def test_the_lease_switch_and_a_sandbox_run_stop_it(monkeypatch):
    monkeypatch.setattr(ports, "bars", lambda: None)
    service = service_with(Client())
    run(service._lease_scan_stocks(DAY, {"option_bars_lease": False}, TOKENS, OPTIONS, SCAN))
    monkeypatch.setattr(ports, "bars", lambda: object())
    run(service._lease_scan_stocks(DAY, {}, TOKENS, OPTIONS, SCAN))
    assert service.manager.client.posts == []
