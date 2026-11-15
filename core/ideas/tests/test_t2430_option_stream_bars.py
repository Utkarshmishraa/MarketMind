"""T-2430: option contracts' bars from the stream, Kite history only for the minutes the engine cannot prove (labelled),
the live measure on the same minutes (served shares + hourly log line) and the fast pass's picks leased before their
bars are read. Fixed clock, fake engine answers and fake history only (no Kite, no network)."""
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from ideas import bar_source
from ideas.candles import Candle
from ideas.ideas import ports
from shared.contracts.ideas_params import load_params
from ideas.ideas.service import IdeasService
from ideas.ideas import stream_leases
from ideas.ideas.stream_leases import StreamLeases

UTC = timezone.utc
T0 = datetime(2026, 11, 2, 4, 0, tzinfo=UTC)          # 09:30 IST, a 5-minute bucket open (09:15 anchor)
MIN = timedelta(minutes=1)


def run(coro):
    return asyncio.run(coro)


def bar(at: datetime, price: float = 10.0, interval: str = "1m", minutes: int = 1) -> Candle:
    return Candle(at, at + timedelta(minutes=minutes), price, price + 1, price - 0.5, price + 0.5, 100, True, interval)


def minutes(first: int, last: int, price: float = 10.0) -> list[Candle]:
    return [bar(T0 + i * MIN, price) for i in range(first, last + 1)]


class Engine(bar_source.EngineBars):
    """The real reader's counters and meters; ``minute_bars`` answers from the fixture."""

    def __init__(self, answer):
        super().__init__(base="http://engine.test", clock=lambda: 0.0)
        self.answer, self.asked = answer, []

    async def minute_bars(self, client, token, since, leased=False):
        self.asked.append((token, since, leased))
        return self.answer


class History:
    """Kite history fake: the 1m / 5m bars whose open lies in the asked [start, end] (by open time, like the API)."""

    def __init__(self, interval: str = "1m", price: float = 10.0):
        self.interval, self.price, self.calls = interval, price, []

    async def __call__(self, token, interval, start, end):
        self.calls.append((token, interval, start, end))
        step = 5 if interval == "5m" else 1
        out, at = [], bar_source.bucket_open(start, step)
        while at <= end:
            if at >= start:
                out.append(bar(at, self.price, interval, step))
            at += timedelta(minutes=step)
        return out


def read(engine, history, start, end, source, interval="1m"):
    return run(bar_source.read_candles(7, interval, start, end, history=history, engine=engine, client=object(),
                                       option_contract=True, option_source=source, caller="ideas"))


def test_stream_reads_history_only_for_the_minutes_before_the_lease_and_labels_every_bar():
    engine, history = Engine((minutes(3, 9), T0 + 3 * MIN, T0 + 10 * MIN)), History()
    got = read(engine, history, T0, T0 + 9 * MIN, bar_source.STREAM)
    assert history.calls == [(7, "1m", T0, T0 + 2 * MIN)]          # only 09:30-09:32, never the whole window
    assert [c.open_time for c in got] == [T0 + i * MIN for i in range(10)]
    assert [c.source for c in got] == ["history_fallback"] * 3 + ["stream"] * 7
    c = engine.counters
    assert (c["option_engine_partial"], c["option_history_reads"], c["option_stream_bars"],
            c["option_fallback_bars"], c["option_engine_served"]) == (1, 1, 7, 3, 0)


def test_stream_reads_history_only_for_the_tail_when_the_engine_is_behind():
    engine, history = Engine((minutes(0, 4), T0, T0 + 5 * MIN)), History(price=20.0)
    got = read(engine, history, T0, T0 + 9 * MIN, bar_source.STREAM)
    assert history.calls == [(7, "1m", T0 + 5 * MIN, T0 + 9 * MIN)]
    assert [(c.source, c.open) for c in got] == [("stream", 10.0)] * 5 + [("history_fallback", 20.0)] * 5


def test_stream_five_minute_buckets_take_only_whole_engine_buckets():
    """The lease's first minute is 09:37: the 09:35 bucket is partly before it, so it comes from history; the 09:40 and
    09:45 buckets are resampled from the engine's minutes."""
    engine = Engine((minutes(7, 19), T0 + 7 * MIN, T0 + 20 * MIN))
    history = History("5m", price=30.0)
    got = read(engine, history, T0, T0 + 15 * MIN, bar_source.STREAM, interval="5m")
    assert history.calls == [(7, "5m", T0, T0 + 9 * MIN)]
    assert [(c.open_time, c.source) for c in got] == [(T0, "history_fallback"), (T0 + 5 * MIN, "history_fallback"),
                                                      (T0 + 10 * MIN, "stream"), (T0 + 15 * MIN, "stream")]
    assert got[2].open == 10.0 and got[2].close_time == T0 + 15 * MIN and got[0].open == 30.0


def test_stream_whole_window_from_the_engine_and_no_answer_from_history_both_labelled():
    engine, history = Engine((minutes(0, 9), T0, T0 + 10 * MIN)), History()
    got = read(engine, history, T0, T0 + 9 * MIN, bar_source.STREAM)
    assert history.calls == [] and {c.source for c in got} == {"stream"} and len(got) == 10
    silent, history = Engine(None), History()
    got = read(silent, history, T0, T0 + 9 * MIN, bar_source.STREAM)
    assert history.calls == [(7, "1m", T0, T0 + 9 * MIN)] and {c.source for c in got} == {"history_fallback"}
    assert silent.counters["option_fallback_bars"] == 10 and silent.counters["option_history_reads"] == 1


def test_t2892_every_stream_mode_history_read_says_why():
    head, history = Engine((minutes(3, 9), T0 + 3 * MIN, T0 + 10 * MIN)), History()
    read(head, history, T0, T0 + 9 * MIN, bar_source.STREAM)
    behind = Engine((minutes(0, 4), T0, T0 + 5 * MIN))
    read(behind, History(), T0, T0 + 9 * MIN, bar_source.STREAM)
    starting = Engine(None)                                 # leased, no first tick yet: covers_from null
    read(starting, History(), T0, T0 + 9 * MIN, bar_source.STREAM)
    unknown = Engine(None)
    unknown._unknown[7] = 60.0                              # the engine said UNKNOWN_TOKEN: not on the stream
    read(unknown, History(), T0, T0 + 9 * MIN, bar_source.STREAM)
    whys = ("option_history_not_on_stream", "option_history_stream_starting", "option_history_before_stream",
            "option_history_behind")
    assert [[e.counters[k] for k in whys] for e in (unknown, starting, head, behind)] == [
        [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    backing_off = Engine(None)
    backing_off._down_until = 60.0                          # T-3172: the engine is down, the contract may be on it
    read(backing_off, History(), T0, T0 + 9 * MIN, bar_source.STREAM)
    assert (backing_off.counters["option_history_engine_backoff"],
            backing_off.counters["option_history_not_on_stream"]) == (1, 0)
    for e in (unknown, starting, head, behind):
        assert sum(e.counters[k] for k in whys) == e.counters["option_history_reads"] == 1


def test_kite_history_is_unchanged_no_engine_read_no_label():
    engine, history = Engine((minutes(0, 9), T0, T0 + 10 * MIN)), History()
    got = read(engine, history, T0, T0 + 9 * MIN, bar_source.KITE_HISTORY)
    assert engine.asked == [] and history.calls == [(7, "1m", T0, T0 + 9 * MIN)]
    assert {c.source for c in got} == {""}


def test_measure_compares_the_minutes_the_engine_proves_even_when_the_window_starts_before_the_lease():
    engine = Engine((minutes(3, 9), T0 + 3 * MIN, T0 + 10 * MIN))
    history = History()
    got = read(engine, history, T0, T0 + 9 * MIN, bar_source.MEASURE)
    assert history.calls == [(7, "1m", T0, T0 + 9 * MIN)] and {c.source for c in got} == {""}   # history, unchanged
    report = engine.option_meter.report()
    assert report["compare"]["windows"] == 1 and report["compare"]["bars_compared"] == 7
    assert report["compare"]["identical"] == 1 and report["compare"]["engine_missing"] == 0
    assert report["shares"] == {"within_share_pct": 100.0, "missing_share_pct": 0.0}
    (rows,) = report["hours"].values()
    assert rows["ideas"] == {"history_reads": 1, "engine_could_serve_part": 1, "identical": 1}
    assert engine.report()["option_measure"]["shares"]["within_share_pct"] == 100.0       # served in timeliness


def test_measure_shares_count_a_price_off_by_more_than_a_tick_and_a_missing_engine_minute():
    engine_bars = minutes(0, 9)
    engine_bars[4] = bar(T0 + 4 * MIN, 10.2)                    # 0.2 off: four ticks
    del engine_bars[6]                                          # a minute the engine lacks
    engine = Engine((engine_bars, T0, T0 + 10 * MIN))
    read(engine, History(), T0, T0 + 9 * MIN, bar_source.MEASURE)
    compare, shares = engine.option_meter.compare, engine.option_meter.shares()
    assert compare["bars_compared"] == 9 and compare["price_mismatch"] == 1 and compare["engine_missing"] == 1
    assert shares == {"within_share_pct": round(8 / 9 * 100, 3), "missing_share_pct": 10.0}


def test_the_option_comparison_is_logged_once_an_hour(caplog):
    hour = [datetime(2026, 11, 2, 4, 10, tzinfo=UTC)]
    meter = bar_source.BarMeter(now=lambda: hour[0], name="option")
    meter.count("ideas", "history_reads")
    meter.compare_window("ideas", 7, "1m", minutes(0, 2), minutes(0, 2), tolerance=0.05)
    with caplog.at_level(logging.INFO, logger="ideas.bar_source"):
        hour[0] = datetime(2026, 11, 2, 4, 40, tzinfo=UTC)     # 10:10 IST: the 09 hour is done
        meter.count("ideas", "history_reads")
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("bar_source_compare")]
    assert lines == ["bar_source_compare kind=option hour=2026-11-02T09 windows=1 identical=1 bars_compared=3 "
                     "price_mismatch=0 engine_missing=0 engine_extra=0 max_price_diff=0.0 within_share_pct=100.0 "
                     "missing_share_pct=0.0"]


class Reply:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class Client:
    def __init__(self):
        self.posts = []

    async def post(self, url, json=None, timeout=None, headers=None):
        self.posts.append(json)
        return Reply({"started": [r["token"] for r in json["contracts"]], "renewed": [], "refused": {}})


def test_picks_are_leased_in_tier_p_and_not_posted_again_within_the_pass():
    clock = [1000.0]
    leases, client = StreamLeases(base="http://e", clock=lambda: clock[0]), Client()
    run(leases.lease_picks(client, {11: "NIFTY25NOV24500CE", 12: "NIFTY25NOV24500PE"}, 10))
    assert client.posts == [{"contracts": [{"token": 11, "symbol": "NIFTY25NOV24500CE"},
                                           {"token": 12, "symbol": "NIFTY25NOV24500PE"}],
                             "tier": "P", "ttl_s": stream_leases.PICK_LEASE_TTL_S}]   # T-2526: below C and D
    clock[0] += 5                                               # the next chunk of the same pass picks 11 again
    run(leases.lease_picks(client, {11: "NIFTY25NOV24500CE", 13: "NIFTY25NOV24600CE"}, 10))
    assert client.posts[-1]["contracts"] == [{"token": 13, "symbol": "NIFTY25NOV24600CE"}]
    clock[0] += 60                    # the next pass renews it, and (T-2892) the held picks it did not pick this time
    run(leases.lease_picks(client, {11: "NIFTY25NOV24500CE"}, 10))
    assert [r["token"] for r in client.posts[-1]["contracts"]] == [11, 12, 13]
    assert leases.counters["pick_leased"] == 6


def test_pick_leases_never_exceed_the_max_and_a_new_pick_takes_the_least_recently_picked_room():
    clock = [1000.0]
    leases, client = StreamLeases(base="http://e", clock=lambda: clock[0]), Client()
    run(leases.lease_picks(client, {t: f"NIFTY25NOV{t}CE" for t in (21, 22, 23, 24)}, 3))
    assert [r["token"] for r in client.posts[-1]["contracts"]] == [21, 22, 23]      # 3 of 4: the max
    assert leases.counters["pick_over_max"] == 1
    clock[0] += 60
    # T-2892: the max is held, a new pick (25) takes the room of the least recently picked (23), never refused
    run(leases.lease_picks(client, {t: f"NIFTY25NOV{t}CE" for t in (21, 25)}, 3))
    assert [r["token"] for r in client.posts[-1]["contracts"]] == [21, 22, 25]
    assert (leases.counters["pick_over_max"], leases.counters["pick_displaced"]) == (1, 1)
    assert sorted(leases._picked) == [21, 22, 25]                                   # never more than the max


def test_t2892_a_pick_the_pass_skips_for_a_few_passes_stays_on_the_stream():
    """Live 5 Nov: a pick was renewed only while passes picked it, so a strike skipped for two passes lost its lease
    (PICK_LEASE_TTL_S) and the engine dropped its series: the next pick of it read Kite history again (no tick, no
    back-fill). A held pick is now renewed while it is among the max most recently picked."""
    clock = [1000.0]
    leases, client = StreamLeases(base="http://e", clock=lambda: clock[0]), Client()
    run(leases.lease_picks(client, {11: "NIFTY25NOV24500CE", 12: "NIFTY25NOV24600CE"}, 10))
    for _ in range(4):                                  # four passes pick only 12 (well past the 150 s lease)
        clock[0] += 60
        run(leases.lease_picks(client, {12: "NIFTY25NOV24600CE"}, 10))
    renewed_11 = [p for p in client.posts[1:] if 11 in [r["token"] for r in p["contracts"]]]
    # renewed every pass (PICK_RENEW_S < 60 s < PICK_LEASE_TTL_S): its engine lease and series never ran out
    assert len(renewed_11) == 4 and 11 in leases._picked and leases.counters["pick_displaced"] == 0


def service_with(client):
    service = IdeasService.__new__(IdeasService)
    service.engine_bars = bar_source.EngineBars(base="http://e")
    service.stream_leases = StreamLeases(base="http://e")
    service.manager = type("M", (), {"client": client})()
    return service


ON = {"option_bars_lease": True, "option_bars_lease_picks": True, "option_bars_pick_lease_max": 120}


def test_the_fast_pass_leases_its_picks_only_with_the_pick_switch_on_and_measure_or_stream(monkeypatch):
    service = service_with(Client())
    picks = {11: "NIFTY25NOV24500CE"}
    service.option_bars = bar_source.MEASURE
    for off in ({"option_bars_lease": True, "option_bars_pick_lease_max": 120},              # the switch unset
                {**ON, "option_bars_lease_picks": False},                                     # the switch off
                {**ON, "option_bars_pick_lease_max": None},                                   # no max: no code default
                {**ON, "option_bars_pick_lease_max": "120"}, {**ON, "option_bars_pick_lease_max": 0},
                {**ON, "option_bars_lease": False}):
        run(service._lease_picks(picks, off))
    assert service.manager.client.posts == []
    service.option_bars = bar_source.KITE_HISTORY               # the bar switch off: nothing leased
    run(service._lease_picks(picks, ON))
    assert service.manager.client.posts == []
    service.option_bars = bar_source.MEASURE
    run(service._lease_picks(picks, ON))
    assert [p["tier"] for p in service.manager.client.posts] == ["P"]
    service.option_bars, service.stream_leases = bar_source.STREAM, StreamLeases(base="http://e")
    monkeypatch.setattr(ports, "bars", lambda: object())       # a Test-a-day sandbox run: never
    run(service._lease_picks(picks, ON))
    assert len(service.manager.client.posts) == 1
    monkeypatch.setattr(ports, "bars", lambda: None)
    run(service._lease_picks(picks, ON))
    assert len(service.manager.client.posts) == 2


def test_the_committed_config_ships_pick_leases_on_with_a_max():
    """Owner 31 Oct 15:00: ship on and verify live; the max still caps the picks so positions keep their leases."""
    params = load_params()
    assert params["option_bars_lease_picks"] is True and params["option_bars_pick_lease_max"] == 120
    assert stream_leases.pick_lease_max(params) == 120
    assert stream_leases.pick_lease_max({**params, "option_bars_lease_picks": False}) == 0


class Store:
    def ideas(self, status, *a):
        if status == "ACTIVE":
            return [{"kind": "OPTION", "status": "ACTIVE", "contract": {"instrument_token": 1,
                     "tradingsymbol": "NIFTY25NOV24500CE", "exchange": "NFO"}}]
        if status is None:
            return [{"kind": "OPTION", "status": "PENDING", "contract": {"instrument_token": 2,
                     "tradingsymbol": "NIFTY25NOV24600CE", "exchange": "NFO"}}]
        return []

    def links(self, states):
        return [{"state": "ENTERED", "instrument_token": 3, "tradingsymbol": "BANKNIFTY25NOV52000CE", "exchange": "NFO"}]


def test_at_the_pick_max_picks_stay_within_it_and_position_and_idea_leases_are_still_renewed(monkeypatch):
    service = service_with(Client())
    service.store, service.option_bars = Store(), bar_source.STREAM
    service.store.inbox = type("I", (), {"select": lambda self, **kw: []})()
    limit = {**ON, "option_bars_pick_lease_max": 2}
    run(service._lease_picks({31: "NIFTY25NOV31CE", 32: "NIFTY25NOV32CE"}, limit))
    run(service._lease_picks({33: "NIFTY25NOV33CE"}, limit))   # T-2892: 33 takes the room of 32 (the max stays 2)
    assert [r["token"] for r in service.manager.client.posts[-1]["contracts"]] == [33]
    assert sorted(service.stream_leases._picked) == [31, 33] and service.stream_leases.counters["pick_displaced"] == 1
    run(service._renew_stream_leases(date(2026, 11, 2), limit))           # the next pass's D and C renewal
    assert [(p["tier"], [r["token"] for r in p["contracts"]]) for p in service.manager.client.posts[2:]] == [
        ("D", [1, 3]), ("C", [2])]
