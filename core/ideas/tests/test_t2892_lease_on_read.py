"""T-2892 (live 12 Nov: 88 of 90 option Kite-history reads in session were 'not on stream'): an option contract read by
a reader outside the fast pass's lease targets (the signal router's premium read, the option lane's open-alert cap, idea
bar views, the watch chart) is leased on its read, so its bars come from the stream instead of Kite history every time.
Fixed clock, fake engine, fake lease endpoint and fake history only (no Kite, no network)."""
import asyncio
from datetime import datetime, timedelta, timezone

from ideas import bar_source
from ideas.candles import Candle
from ideas.ideas import stream_leases
from ideas.ideas.service import IdeasService
from ideas.ideas.stream_leases import StreamLeases

UTC = timezone.utc
T0 = datetime(2026, 11, 12, 4, 0, tzinfo=UTC)          # 09:30 IST
MIN = timedelta(minutes=1)
TOKEN, SYMBOL = 11, "NIFTY26NOV24500CE"
MAX = 5                                                 # the pick max (option_bars_pick_lease_max)


def run(coro):
    return asyncio.run(coro)


def bar(at: datetime) -> Candle:
    return Candle(at, at + MIN, 10.0, 11.0, 9.5, 10.5, 100, True, "1m")


class Reply:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class Client:
    def __init__(self, refused=None):
        self.posts, self.refused = [], refused or {}

    async def post(self, url, json=None, timeout=None, headers=None):
        self.posts.append(json)
        rows = [r["token"] for r in json["contracts"]]
        return Reply({"started": [t for t in rows if t not in self.refused], "renewed": [],
                      "refused": {str(t): why for t, why in self.refused.items() if t in rows}})


class Engine(bar_source.EngineBars):
    """Answers a contract's series only once nothing marks it unknown (the engine's UNKNOWN_TOKEN back-off)."""

    def __init__(self):
        super().__init__(base="http://engine.test", clock=lambda: 0.0)
        self.asked = []

    async def minute_bars(self, client, token, since, leased=False):
        self.asked.append(token)
        if self._unknown.get(token, 0.0) > self._clock():
            return None
        return [bar(T0 + i * MIN) for i in range(10)], T0, T0 + 10 * MIN


class History:
    def __init__(self):
        self.calls = []

    async def __call__(self, token, interval, start, end):
        self.calls.append(token)
        return [bar(T0 + i * MIN) for i in range(10)]


def test_a_contract_no_lease_holds_is_leased_on_its_read_and_served_from_the_stream():
    """Old code: no lease, the engine's unknown-token back-off stood, and every read went to Kite history."""
    engine, history, leased = Engine(), History(), []
    engine._unknown[TOKEN] = 300.0                       # the engine said UNKNOWN_TOKEN: never leased

    async def lease(token):
        leased.append(token)
        return True
    got = run(bar_source.read_candles(TOKEN, "1m", T0, T0 + 9 * MIN, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.STREAM, caller="ideas",
                                      lease=lease))
    assert leased == [TOKEN] and history.calls == []
    assert [c.source for c in got] == ["stream"] * 10
    assert engine.counters["option_history_not_on_stream"] == 0


def test_kite_history_mode_takes_no_lease():
    engine, history, leased = Engine(), History(), []

    async def lease(token):
        leased.append(token)
        return True
    run(bar_source.read_candles(TOKEN, "1m", T0, T0 + 9 * MIN, history=history, engine=engine, client=object(),
                                option_contract=True, option_source=bar_source.KITE_HISTORY, lease=lease))
    assert leased == [] and history.calls == [TOKEN]


def test_a_read_lease_is_tier_p_posted_once_per_renewal_and_never_for_a_contract_a_pass_holds():
    clock = [1000.0]
    leases, client = StreamLeases(base="http://e", clock=lambda: clock[0]), Client()
    assert run(leases.lease_read(client, TOKEN, SYMBOL, MAX)) is True
    assert client.posts == [{"contracts": [{"token": TOKEN, "symbol": SYMBOL}], "tier": "P",
                             "ttl_s": stream_leases.LEASE_TTL_S}]
    clock[0] += 5
    assert run(leases.lease_read(client, TOKEN, SYMBOL, MAX)) is False and len(client.posts) == 1   # renewed later
    clock[0] += stream_leases.PICK_RENEW_S
    run(leases.lease_read(client, TOKEN, SYMBOL, MAX))
    assert len(client.posts) == 2                          # a chart polled each minute keeps its lease
    run(leases.renew(client, {"D": {12: "NIFTY26NOV24600CE"}, "C": {}}))
    posts = len(client.posts)
    assert run(leases.lease_read(client, 12, "NIFTY26NOV24600CE", MAX)) is False and len(client.posts) == posts
    assert leases.counters["read_leased"] == 2


def test_read_leases_stay_within_their_max_and_a_refusal_is_not_counted_leased():
    clock = [1000.0]
    leases, client = StreamLeases(base="http://e", clock=lambda: clock[0]), Client(refused={99: "CAP"})
    for t in range(100, 100 + MAX + 3):
        run(leases.lease_read(client, t, f"NIFTY26NOV{t}CE", MAX))
    assert len(client.posts) == MAX and leases.counters["read_over_max"] == 3
    clock[0] += stream_leases.LEASE_TTL_S                  # the old read leases ran out: room again
    assert run(leases.lease_read(client, 99, "NIFTY26NOV99CE", MAX)) is False
    assert leases.counters["read_refused"] == 1


def test_the_signal_router_premium_read_leases_its_contract_before_reading(monkeypatch):
    """service._history (signal router premium, option lane cap through _prefetch, idea bar views) leases first."""
    client, history = Client(), History()
    monkeypatch.setattr(bar_source, "insight_history", lambda *a, **k: history)
    service = IdeasService.__new__(IdeasService)
    service.engine_bars, service.stream_leases = Engine(), StreamLeases(base="http://e")
    service.engine_bars._unknown[TOKEN] = 300.0
    service.manager = type("M", (), {"client": client})()
    service.option_bars, service._option_tokens, service.token_names = bar_source.STREAM, {TOKEN}, {TOKEN: SYMBOL}
    service._read_lease_max = MAX
    bars = run(service._history(TOKEN, "1m", T0, T0 + 9 * MIN))
    assert [p["contracts"] for p in client.posts] == [[{"token": TOKEN, "symbol": SYMBOL}]]
    assert history.calls == [] and len(bars) == 10
    service._read_lease_max = 0                            # lease or pick-lease switch off: no lease, history as before
    service.stream_leases = StreamLeases(base="http://e")
    service.engine_bars._unknown[TOKEN] = 300.0
    run(service._history(TOKEN, "1m", T0, T0 + 9 * MIN))
    assert len(client.posts) == 1 and history.calls == [TOKEN]
