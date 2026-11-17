"""T-4024 (collector review 17 Nov 2026): the ideas bar reader accepted a collector answer up to one bar + 30 s behind;
``resample`` then dropped the unfinished bucket and the read still counted as engine_served, so the options lane saw a
candle one close late (through 10:04 read at 10:05:01: no 10:00 five-minute bucket). Now an answer whose watermark is
before the end of the newest bucket that has ended is asked once more at once and, still short, history answers the
window: never a set missing an ended bucket. Fakes only: no collector, never Kite; fixed times."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas import bar_source
from ideas.bar_source import EngineBars, read_candles
from ideas.candles import IST
from ideas.tests.test_t1176_bar_source import FakeEngineClient, FakeHistory, FakeResponse, engine_body, one_min, run

UTC = timezone.utc


def ist(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(2026, 11, 17, hh, mm, ss, tzinfo=IST)


@pytest.fixture(autouse=True)
def engine_on(monkeypatch):
    monkeypatch.setenv(bar_source.MODE_ENV, bar_source.ENGINE)


def answer(through_min: int):
    """The collector's answer from 09:50 with every minute up to 10:<through_min> complete."""
    n = 10 + through_min
    return FakeResponse(200, engine_body(one_min(ist(9, 50), n), ist(9, 50), ist(9, 50) + timedelta(minutes=n)))


def opens(out):
    return [c.open_time.astimezone(IST).strftime("%H:%M") for c in out]


def engine():
    return EngineBars(base="http://engine.test", rest=lambda: False)


def test_a_short_answer_is_not_served_and_history_answers_the_window():
    client, history, eng = FakeEngineClient(answer(4), answer(4)), FakeHistory(result=["kite"]), engine()
    out = run(read_candles(738561, "5m", ist(9, 50).astimezone(UTC), ist(10, 5, 1).astimezone(UTC), history=history,
                           engine=eng, client=client))
    assert out == ["kite"] and len(history.calls) == 1           # old: [09:50, 09:55] served, no 10:00 bucket
    assert eng.counters["engine_served"] == 0 and len(client.calls) == 2   # asked once more, never more
    assert eng.counters["engine_reread_short"] == 1 and eng.counters["engine_short"] == 1


def test_a_re_read_that_has_the_ended_bucket_is_served():
    client, history, eng = FakeEngineClient(answer(4), answer(5)), FakeHistory(), engine()
    out = run(read_candles(738561, "5m", ist(9, 50).astimezone(UTC), ist(10, 5, 1).astimezone(UTC), history=history,
                           engine=eng, client=client))
    assert opens(out) == ["09:50", "09:55", "10:00"] and history.calls == []
    assert eng.counters["engine_served"] == 1 and eng.counters["engine_short"] == 0


def test_a_complete_answer_is_served_with_one_read():
    client, history, eng = FakeEngineClient(answer(5)), FakeHistory(), engine()
    out = run(read_candles(738561, "5m", ist(9, 50).astimezone(UTC), ist(10, 5, 1).astimezone(UTC), history=history,
                           engine=eng, client=client))
    assert opens(out) == ["09:50", "09:55", "10:00"] and len(client.calls) == 1 and history.calls == []


def test_inside_a_bucket_nothing_is_due_and_after_the_close_nothing_is_short():
    # read at 10:04:30 with minutes to 10:04: the 10:00 bucket has not ended, the answer is whole
    assert bar_source._short(ist(10, 4).astimezone(UTC), ist(10, 4, 30).astimezone(UTC), "5m") is False
    assert bar_source._short(ist(10, 4).astimezone(UTC), ist(10, 5, 1).astimezone(UTC), "5m") is True
    # after the close no bar can open (shared.session): the watermark stops with the market
    assert bar_source._short(ist(15, 15).astimezone(UTC), ist(15, 50).astimezone(UTC), "5m") is False
