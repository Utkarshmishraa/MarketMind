"""T-1552 stage 3, decisions side: the ``ideas.option_bars_source`` switch (default kite_history: today's behaviour), the
read path it selects for option contracts, and the stream leases of active ideas and open positions. Fakes only."""
import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from ideas import bar_source
from ideas.candles import Candle
from ideas.ideas import ports
from shared.contracts.ideas_params import ROUTING_ONLY_BLOCKS, load_params
from ideas.ideas.service import IdeasService
from ideas.ideas.stream_leases import StreamLeases, enabled, lease_targets
from shared.observability.service_token import HEADER, read_token

UTC = timezone.utc
T0 = datetime(2026, 10, 26, 4, 0, tzinfo=UTC)


def test_switch_defaults_to_kite_history_and_unknown_values_are_safe():
    params = load_params()
    # owner 31 Oct 15:00 (T-2430): the committed value is stream (verified in the 2 Nov session; runtime switch in System);
    # unset or unknown stays the safe kite_history
    assert params["option_bars_source"] == "stream"
    assert bar_source.option_bars_source(params) == bar_source.STREAM
    assert bar_source.option_bars_source({}) == bar_source.KITE_HISTORY
    assert bar_source.option_bars_source({"option_bars_source": "kite"}) == bar_source.KITE_HISTORY
    assert bar_source.option_bars_source({"option_bars_source": " Stream "}) == bar_source.STREAM
    assert bar_source.option_bars_source({"option_bars_source": "Measure"}) == bar_source.MEASURE   # T-2028
    assert params["option_bars_lease"] is True and enabled(params) and not enabled({"option_bars_lease": False})
    assert {"option_bars_source", "option_bars_lease"} <= set(ROUTING_ONLY_BLOCKS)   # no backtest cell changes


class FakeEngine:
    def __init__(self, answer=None):
        self.asked = []
        self.answer = answer
        self.counters = {"engine_reads": 0, "engine_served": 0, "engine_unavailable": 0, "history_reads": 0,
                         "engine_shadow": 0, "option_engine_reads": 0, "option_engine_served": 0,
                         "option_history_reads": 0, "option_engine_shadow": 0}
        self.meter = bar_source.BarMeter()
        self.option_meter = bar_source.BarMeter()
        self.leased_stocks = set()     # as EngineBars: no stock on a scan lease (T-3195)

    async def minute_bars(self, client, token, since, leased=False):
        self.asked.append((token, leased))
        return self.answer


def one_minute(n):
    return [Candle(T0 + timedelta(minutes=i), T0 + timedelta(minutes=i + 1), 10.0, 11.0, 9.5, 10.5, 100, True, "1m")
            for i in range(n)]


def run(coro):
    return asyncio.run(coro)


def test_option_contract_reads_follow_the_switch():
    bars = one_minute(10)
    history_calls = []

    async def history(token, interval, start, end):
        history_calls.append(token)
        return bars

    end = T0 + timedelta(minutes=9)
    engine = FakeEngine((bars, T0, T0 + timedelta(minutes=10)))
    got = run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.KITE_HISTORY))
    assert got == bars and engine.asked == [] and history_calls == [7]   # kite_history: the engine is never asked
    got = run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.STREAM))
    # stream: the leased series, every bar labelled (T-2430)
    assert got == [replace(b, source="stream") for b in bars] and engine.asked == [(7, True)] and history_calls == [7]
    assert engine.counters["option_engine_served"] == 1 and engine.counters["option_history_reads"] == 1
    behind = FakeEngine((bars[:5], T0, T0 + timedelta(minutes=5)))       # the engine is behind: history answers
    run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=behind, client=object(),
                                option_contract=True, option_source=bar_source.STREAM))
    assert history_calls == [7, 7] and behind.counters["option_history_reads"] == 1
    plain = FakeEngine((bars, T0, T0 + timedelta(minutes=10)))           # an underlying with the T-1176 switch on
    run(bar_source.read_candles(8, "1m", T0, end, history=history, engine=plain, client=object(),
                                mode=bar_source.ENGINE))
    assert plain.asked == [(8, False)]


def test_measure_returns_the_history_bars_and_counts_agreement_within_one_tick():
    """T-2028 shadow step: with option_bars_source = measure the caller gets exactly the Kite history bars (no idea
    can change), while the leased engine bars of the same window are compared bar by bar: a price within one option
    tick (0.05) agrees, more than a tick is a price mismatch, a different volume is counted apart."""
    history_bars = one_minute(4)
    engine_bars = [history_bars[0],                                               # identical
                   replace(history_bars[1], high=history_bars[1].high + 0.05),    # within one tick: agrees
                   replace(history_bars[2], close=history_bars[2].close + 0.10),  # two ticks: price mismatch
                   replace(history_bars[3], volume=150)]                          # volume differs only
    calls = []

    async def history(token, interval, start, end):
        calls.append(token)
        return history_bars

    end = T0 + timedelta(minutes=3)
    engine = FakeEngine((engine_bars, T0, T0 + timedelta(minutes=4)))
    got = run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.MEASURE, caller="ideas"))
    assert got == history_bars and calls == [7]                    # the history answer, unchanged
    assert engine.asked == [(7, True)]                             # the leased series, read in shadow
    assert engine.counters["option_engine_shadow"] == 1 and engine.counters["option_engine_served"] == 0
    compare = engine.option_meter.report()["compare"]
    assert compare["windows"] == 1 and compare["bars_compared"] == 4 and compare["identical"] == 0
    assert compare["price_mismatch"] == 1 and compare["volume_mismatch"] == 1 and compare["max_price_diff"] == 0.1
    assert engine.meter.report()["compare"]["windows"] == 0        # the underlyings' comparison stays apart

    within_tick = history_bars[:2] + [replace(history_bars[2], low=history_bars[2].low - 0.05)] + history_bars[3:]
    agreeing = FakeEngine((within_tick, T0, T0 + timedelta(minutes=4)))
    run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=agreeing, client=object(),
                                option_contract=True, option_source=bar_source.MEASURE, caller="ideas"))
    report = agreeing.option_meter.report()
    assert report["compare"]["identical"] == 1 and report["compare"]["price_mismatch"] == 0
    assert [rows["ideas"] for rows in report["hours"].values()] == [
        {"history_reads": 1, "engine_could_serve": 1, "identical": 1}]

    silent = FakeEngine(None)                                      # the engine cannot answer: history, nothing compared
    got = run(bar_source.read_candles(7, "1m", T0, end, history=history, engine=silent, client=object(),
                                      option_contract=True, option_source=bar_source.MEASURE))
    assert got == history_bars and silent.option_meter.report()["compare"]["windows"] == 0


def test_engine_bars_asks_for_the_leased_series_and_backs_off_briefly():
    class Reply:
        status_code = 404

        def json(self):
            return {"error": "UNKNOWN_TOKEN"}

    class Client:
        def __init__(self):
            self.params = []

        async def get(self, url, params=None, timeout=None):
            self.params.append(params)
            return Reply()

    reader, client = bar_source.EngineBars(base="http://e", clock=lambda: 100.0), Client()
    assert run(reader.minute_bars(client, 5, T0, leased=True)) is None
    assert client.params[0]["leased"] == "true" and reader._unknown[5] == 100.0 + bar_source.LEASED_UNKNOWN_BACKOFF_S
    run(reader.minute_bars(client, 6, T0))
    assert "leased" not in client.params[1] and reader._unknown[6] == 100.0 + bar_source.UNKNOWN_TOKEN_BACKOFF_S


def idea(token, symbol, status, kind="OPTION", exchange="NFO"):
    return {"kind": kind, "status": status, "contract": {"instrument_token": token, "tradingsymbol": symbol,
                                                          "exchange": exchange}}


def test_lease_targets_hold_positions_and_active_ideas_in_d_waiting_ideas_in_c():
    active = [idea(1, "NIFTY26OCT24500CE", "ACTIVE"), idea(9, "RELIANCE", "ACTIVE", kind="EQUITY")]
    today = [idea(2, "NIFTY26OCT24600CE", "PENDING"), idea(3, "NIFTY26OCT24700PE", "APPROACHING"),
             idea(1, "NIFTY26OCT24500CE", "PENDING"), idea(4, "NIFTY26OCT24800CE", "STOP_HIT"),
             idea(5, "bad symbol", "PENDING"), idea(6, "X", "PENDING", exchange="NSE")]
    links = [{"state": "ENTERED", "instrument_token": 7, "tradingsymbol": "BANKNIFTY26OCT52000CE", "exchange": "NFO"},
             {"state": "CLOSED", "instrument_token": 8, "tradingsymbol": "NIFTY26OCT25000CE", "exchange": "NFO"}]
    targets = lease_targets(active, today, links)
    assert targets == {"D": {1: "NIFTY26OCT24500CE", 7: "BANKNIFTY26OCT52000CE"},
                       "C": {2: "NIFTY26OCT24600CE", 3: "NIFTY26OCT24700PE"}}


def test_stream_leases_post_d_before_c_and_never_raise():
    class Reply:
        def __init__(self, body, status=200):
            self.body, self.status_code = body, status

        def json(self):
            return self.body

    class Client:
        def __init__(self, fail=False):
            self.posts, self.fail = [], fail

        async def post(self, url, json=None, timeout=None, headers=None):
            self.posts.append((url, json, headers))
            if self.fail:
                raise OSError("engine down")
            return Reply({"started": [t["token"] for t in json["contracts"]], "renewed": [],
                          "refused": {"3": "CAP"} if json["tier"] == "C" else {}})

    leases, client = StreamLeases(base="http://e"), Client()
    out = run(leases.renew(client, {"D": {1: "A1CE"}, "C": {2: "A2CE", 3: "A3CE"}}))
    assert [p[1]["tier"] for p in client.posts] == ["D", "C"] and client.posts[0][0] == "http://e/leases"
    assert client.posts[0][1] == {"contracts": [{"token": 1, "symbol": "A1CE"}], "tier": "D", "ttl_s": 300.0}
    assert all(p[2] == {HEADER: read_token()} and read_token() for p in client.posts)   # T-2502: the engine needs it
    assert out["leased"] == 3 and out["refused"] == {"3": "CAP"} and leases.counters["refused"] == 1
    down = run(StreamLeases(base="http://e").renew(Client(fail=True), {"D": {1: "A1CE"}, "C": {}}))
    assert down["failed"] == 1                                            # logged, never raised


class Store:
    def __init__(self):
        self.calls = []

    def ideas(self, status, *a):
        self.calls.append(status)
        return [idea(1, "NIFTY26OCT24500CE", "ACTIVE")] if status == "ACTIVE" else []

    def links(self, states):
        return []


def bare_service(engine_bars):
    service = IdeasService.__new__(IdeasService)
    service.store, service.engine_bars = Store(), engine_bars
    service.stream_leases = StreamLeases(base="http://e")
    service.manager = type("M", (), {"client": None})()
    return service


def test_ideas_service_leases_only_with_a_live_engine_outside_a_sandbox(monkeypatch):
    posted = []

    async def renew(client, targets, ttl_s=300.0):
        posted.append(targets)

    service = bare_service(engine_bars=None)                              # ORCHESTRATOR_ENGINE_BARS=false
    service.manager.client = object()
    service.stream_leases.renew = renew
    run(service._renew_stream_leases(date(2026, 10, 26), {"option_bars_lease": True}))
    assert posted == [] and service.store.calls == []
    service.engine_bars = bar_source.EngineBars(base="http://e")
    run(service._renew_stream_leases(date(2026, 10, 26), {"option_bars_lease": False}))
    assert posted == []
    run(service._renew_stream_leases(date(2026, 10, 26), {"option_bars_lease": True}))
    assert posted == [{"D": {1: "NIFTY26OCT24500CE"}, "C": {}}]
    monkeypatch.setattr(ports, "bars", lambda: object())                  # a Test-a-day sandbox run: never
    run(service._renew_stream_leases(date(2026, 10, 26), {"option_bars_lease": True}))
    assert len(posted) == 1
