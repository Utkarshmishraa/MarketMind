"""T-3024: ideas asks Kite only for what the stream cannot have. A window reaching from a closed session into today reads
the closed days from market-data's stored days (a history read that ends on the previous session's last bar) and today's
bars from the engine; the bars are identical to one history read of the window. A dropped engine connection costs no
Kite reads, a settled entry spot is read once a day. Fixed days, fake engine and history only (no Kite, no network)."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import httpx

import shared.session
from ideas import bar_source
from ideas.candles import IST, Candle
from ideas.ideas import levels
from shared.contracts.bar import Bar

UTC = timezone.utc
TODAY = date(2026, 11, 4)           # verified session days of config/session_schedule.yaml
YESTERDAY = date(2026, 11, 3)
OPEN = shared.session.session_open_at(TODAY).astimezone(UTC)
PREVIOUS_CLOSE = shared.session.quiet_since(datetime(2026, 11, 4, 0, 0, tzinfo=IST)).astimezone(UTC)
MIN = timedelta(minutes=1)


def run(coro):
    return asyncio.run(coro)


def minute_bars(first: datetime, count: int) -> list[Candle]:
    return [Candle(first + i * MIN, first + (i + 1) * MIN, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, 10 + i, True, "1m")
            for i in range(count)]


# One market: two sessions of minute bars. The engine and the fake history both build from them, so "identical" is real.
SESSION_MINUTES = int((PREVIOUS_CLOSE - shared.session.session_open_at(YESTERDAY).astimezone(UTC)) / MIN)
MARKET = minute_bars(shared.session.session_open_at(YESTERDAY).astimezone(UTC), SESSION_MINUTES) + minute_bars(OPEN, 60)


class History:
    """The market_data history endpoint: closed bars whose open lies in [start, end] by open time; every call recorded."""

    def __init__(self):
        self.calls = []

    async def __call__(self, token, interval, start, end):
        self.calls.append((token, interval, start, end))
        rows = bar_source.resample(MARKET, interval, MARKET[-1].close_time)
        return [c for c in rows if start <= c.open_time <= end]


class Engine(bar_source.EngineBars):
    def __init__(self, covers_from: datetime | None, through: datetime = MARKET[-1].close_time):
        super().__init__(base="http://engine.test", clock=lambda: 0.0)
        self.covers, self.through = covers_from, through

    async def minute_bars(self, client, token, since, leased=False):
        rows = [c for c in MARKET if c.open_time >= max(since, self.covers or since)]
        return rows, self.covers, self.through


WINDOW_START = shared.session.fetch_start(YESTERDAY).astimezone(UTC)
WINDOW_END = OPEN + 45 * MIN - timedelta(seconds=1)      # ends inside the last closed 15-minute bar


def read(engine, history, start=WINDOW_START, end=WINDOW_END, interval="15m", **kw):
    return run(bar_source.read_candles(7, interval, start, end, history=history, engine=engine, client=object(),
                                       mode=bar_source.ENGINE, caller="ideas", **kw))


def values(rows):
    return [(c.open_time, c.close_time, c.open, c.high, c.low, c.close, c.volume, c.is_closed) for c in rows]


def test_a_window_into_today_asks_history_only_for_the_closed_days_and_the_bars_are_identical():
    # the engine holds only part of yesterday, so it cannot answer the whole window, and proves today from the open
    engine, history = Engine(OPEN - 30 * MIN), History()
    got = read(engine, history)
    assert history.calls == [(7, "15m", WINDOW_START, PREVIOUS_CLOSE - timedelta(seconds=1))]
    assert history.calls[0][3] < OPEN                    # nothing of today: market-data serves it without a Kite call
    assert values(got) == values(run(History()(7, "15m", WINDOW_START, WINDOW_END)))
    assert engine.counters["engine_split"] == 1 and engine.counters["history_closed_days"] == 1
    assert engine.counters["history_reads"] == 0 and engine.counters["engine_served"] == 0
    assert engine.meter.report()["hours"].popitem()[1]["ideas"] == {"history_closed_days": 1, "engine_split": 1}


def test_an_engine_that_cannot_prove_today_from_the_open_leaves_one_history_read_of_the_window():
    # a hole after the open: covers_from moved past today's first bucket
    engine, history = Engine(OPEN + 17 * MIN), History()
    got = read(engine, history)
    assert history.calls == [(7, "15m", WINDOW_START, WINDOW_END)]
    assert values(got) == values(run(History()(7, "15m", WINDOW_START, WINDOW_END)))
    assert engine.counters["history_reads"] == 1 and engine.counters["engine_split"] == 0


def test_an_engine_that_is_behind_leaves_one_history_read_of_the_window():
    engine, history = Engine(OPEN - 30 * MIN, through=OPEN + 5 * MIN), History()
    read(engine, history)
    assert history.calls == [(7, "15m", WINDOW_START, WINDOW_END)]
    assert engine.counters["engine_split"] == 0


def test_an_unverified_day_is_not_split(monkeypatch):
    monkeypatch.setattr(shared.session, "session_open_at", lambda *a, **k: None)
    engine, history = Engine(OPEN - 30 * MIN), History()
    read(engine, history)
    assert history.calls == [(7, "15m", WINDOW_START, WINDOW_END)]


def test_a_window_inside_today_is_still_the_engines_alone():
    engine, history = Engine(OPEN - 30 * MIN), History()
    got = read(engine, history, start=OPEN)
    assert history.calls == [] and engine.counters["engine_served"] == 1
    assert values(got) == values(run(History()(7, "15m", OPEN, WINDOW_END)))


# ---------------------------------------------------------------------------------------- a dropped connection
class Scripted:
    """An HTTP client answering from a list: an exception is raised, anything else returned."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    async def get(self, url, params=None, timeout=None):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


OK_BODY = {"tf": "1m", "covers_from": OPEN.isoformat(), "complete_through": OPEN.isoformat(), "bars": []}


class Answer:
    status_code = 200

    def json(self):
        return OK_BODY


def clocked():
    now = [1000.0]
    return bar_source.EngineBars(base="http://engine.test", clock=lambda: now[0]), now


def test_a_dropped_keep_alive_connection_is_asked_again_and_no_read_goes_to_kite():
    # live 6 Nov 09:45:13: RemoteProtocolError, then 300 s of every stock's bars from Kite
    engine, _ = clocked()
    client = Scripted(httpx.RemoteProtocolError("Server disconnected"), Answer())
    assert run(engine.minute_bars(client, 7, OPEN)) is not None
    assert client.calls == 2 and engine.counters["engine_retried"] == 1 and engine.counters["engine_unavailable"] == 0
    assert run(engine.minute_bars(Scripted(Answer()), 7, OPEN)) is not None     # not backing off


def test_an_unreachable_engine_backs_off_seconds_first_and_up_to_300_while_it_goes_on():
    engine, now = clocked()
    waits = []
    for _ in bar_source.TRANSPORT_BACKOFF_S + (0,):
        assert run(engine.minute_bars(Scripted(httpx.ConnectTimeout("no")), 7, OPEN)) is None
        waits.append(engine._down_until - now[0])
        now[0] = engine._down_until
    assert waits == [5.0, 20.0, 80.0, 300.0, 300.0]
    assert engine.counters["engine_unavailable"] == 5
    assert run(engine.minute_bars(Scripted(Answer()), 7, OPEN)) is not None
    run(engine.minute_bars(Scripted(httpx.ConnectTimeout("no")), 7, OPEN))
    assert engine._down_until - now[0] == 5.0                                   # an answer starts the ladder again


def test_reads_in_flight_when_the_engine_failed_are_one_incident():
    engine, now = clocked()
    gate = asyncio.Event

    class Slow:
        def __init__(self, release):
            self.release = release

        async def get(self, url, params=None, timeout=None):
            await self.release.wait()
            raise httpx.ConnectTimeout("no")

    async def together():
        release = gate()
        reads = [asyncio.ensure_future(engine.minute_bars(Slow(release), t, OPEN)) for t in range(8)]
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(*reads)

    run(together())
    assert engine._down_until - now[0] == 5.0 and engine.counters["engine_unavailable"] == 1


# ---------------------------------------------------------------------------------------- option contracts
def test_a_contract_leased_from_the_open_reads_only_stored_days_before_it():
    engine, history = Engine(OPEN), History()
    got = run(bar_source.read_candles(7, "5m", WINDOW_START, WINDOW_END, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.STREAM, caller="ideas"))
    assert history.calls == [(7, "5m", WINDOW_START, PREVIOUS_CLOSE - timedelta(seconds=1))]
    assert values(got) == values(run(History()(7, "5m", WINDOW_START, WINDOW_END)))
    c = engine.counters
    assert c["option_fallback_bars"] == 0 and c["option_stored_day_bars"] > 0 and c["option_stream_bars"] > 0


def test_a_contract_not_on_the_stream_counts_todays_bars_as_fallback_and_the_rest_as_stored():
    class Off(Engine):
        async def minute_bars(self, client, token, since, leased=False):
            return None

    engine, history = Off(None), History()
    got = run(bar_source.read_candles(7, "5m", WINDOW_START, WINDOW_END, history=history, engine=engine, client=object(),
                                      option_contract=True, option_source=bar_source.STREAM, caller="ideas"))
    today = [c for c in got if c.open_time >= OPEN]
    assert history.calls == [(7, "5m", WINDOW_START, WINDOW_END)]     # today can only come from Kite: one read
    assert engine.counters["option_fallback_bars"] == len(today) == 9
    assert engine.counters["option_stored_day_bars"] == len(got) - len(today) > 0


# ---------------------------------------------------------------------------------------- the Tracker's level rechecks
def test_a_settled_entry_spot_is_read_once_a_day_and_a_fresh_one_is_asked_again():
    opened = datetime(2026, 11, 3, 10, 0, tzinfo=IST)
    calls = []

    async def history(token, interval, start, end):
        calls.append((token, interval, start, end))
        return [Bar(opened - timedelta(minutes=1), 10, 11, 9, 10.5, 100)]

    service = SimpleNamespace(_entry_spots={}, _history=history)
    morning = datetime(2026, 11, 4, 8, 0, tzinfo=IST)
    assert run(levels._spot_at_entry(service, 7, opened, morning)) == 10.5
    assert run(levels._spot_at_entry(service, 7, opened, morning + timedelta(minutes=5))) == 10.5
    assert len(calls) == 1
    assert run(levels._spot_at_entry(service, 7, opened, morning + timedelta(days=1))) == 10.5
    assert len(calls) == 2                               # a new day reads again: Kite may have re-adjusted history
    fresh = datetime(2026, 11, 4, 9, 30, tzinfo=IST)
    just_after = fresh + timedelta(minutes=2)            # inside the settle time: not kept
    run(levels._spot_at_entry(service, 8, fresh, just_after))
    run(levels._spot_at_entry(service, 8, fresh, just_after))
    assert len(calls) == 4
