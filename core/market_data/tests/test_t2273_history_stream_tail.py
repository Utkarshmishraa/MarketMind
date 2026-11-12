"""T-2273 (in-app timing 29 Oct - 12 Nov: GET /api/market/historical p95 0.5-1.4 s against 500 ms, nearly all of it a wait
for a Kite history slot): a held window makes no Kite call, but in session every read reaching today's tail did, because
the forming and settling bars are never held. market-data now serves that missing part from the collector's stream
(market_data.stream_tail, the reader the server chart uses) when the stream proves it, and from Kite otherwise.

SIMULATED Kite and collector on the same minutes, fixed clocks, the real session schedule, no network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone

import pytest

import shared.session
from market_data import history_days as hd
from market_data.stream_tail import HistoryStreamTail, master_index_lookup
from shared.contracts.kite_history import last_bar_open
from shared.contracts.stream_minutes import StreamReader

IST = shared.session.IST
PREV, DAY = date(2026, 11, 5), date(2026, 11, 6)    # Thursday and Friday sessions
TOKEN = 738561


def ist(day: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), IST)


NOW = ist(DAY, 11, 2, 30)                            # in session: 11:01 is the newest closed minute


def _minutes() -> dict[datetime, tuple]:
    """SIMULATED 1-minute bars of PREV's whole session and of DAY to 15:29; 09:40 on DAY did not trade."""
    out, n = {}, 0
    for day in (PREV, DAY):
        at = ist(day, 9, 15)
        while at <= ist(day, 15, 29):
            n += 1
            if at != ist(DAY, 9, 40):
                price = 100.0 + (n % 37) * 0.25
                out[at] = (price, price + 0.5, price - 0.5, price + 0.25, 100 + n)
            at += timedelta(minutes=1)
    return out


MINUTES = _minutes()


class Kite:
    """SIMULATED Kite history: bars on the session grid from the minutes closed by the clock; every call listed."""

    def __init__(self, interval: str, now: datetime):
        self.interval, self.now, self.calls = interval, now, []

    async def fetch(self, start: datetime, end: datetime) -> list:
        self.calls.append((start, end))
        bars: dict[datetime, list] = {}
        for at in sorted(MINUTES):
            if at + timedelta(minutes=1) > self.now:
                continue
            opened = last_bar_open(self.interval, at)
            if not start <= opened <= end:
                continue
            o, h, l, c, v = MINUTES[at]
            row = bars.setdefault(opened, [opened.strftime("%Y-%m-%dT%H:%M:%S+0530"), o, h, l, c, 0])
            row[2], row[3], row[4], row[5] = max(row[2], h), min(row[3], l), c, row[5] + v
        return [bars[t] for t in sorted(bars)]


class Resp:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload


class Collector:
    """The collector's GET /bars/{token} on the same minutes (contract: shared.contracts.engine_bars.parse_bars_body)."""

    def __init__(self, through: datetime = ist(DAY, 11, 2), covers: datetime | None = ist(DAY, 9, 15)):
        self.through, self.covers, self.reads = through, covers, []

    async def get(self, url, params=None, timeout=None):
        self.reads.append(url)
        since = datetime.fromisoformat(params["since"])
        rows = [{"ts_open": at.astimezone(timezone.utc).isoformat(), "o": MINUTES[at][0], "h": MINUTES[at][1],
                 "l": MINUTES[at][2], "c": MINUTES[at][3], "v": MINUTES[at][4]}
                for at in sorted(MINUTES) if at >= since and at + timedelta(minutes=1) <= self.through]
        return Resp({"token": TOKEN, "tf": "1m", "covers_from": self.covers.isoformat() if self.covers else None,
                     "complete_through": self.through.isoformat(), "bars": rows})


def _tail(collector: Collector, index: bool | None = False) -> HistoryStreamTail:
    async def is_index(_token):
        return index
    return HistoryStreamTail(StreamReader(base="http://collector:8005", client=collector, clock=lambda: 1000.0),
                             is_index)


def _held(interval: str):
    """A cache holding PREV's whole day and today's first settled bars (one Kite read at 09:31), then the clock at NOW."""
    kite = Kite(interval, ist(DAY, 9, 31, 5))
    clock = [kite.now]
    cache = hd.HistoryDays(None, now=lambda: clock[0], wall=lambda: clock[0].timestamp())
    asyncio.run(cache.get(TOKEN, interval, datetime.combine(PREV, time.min), kite.now.replace(tzinfo=None), False,
                          kite.fetch))
    kite.calls.clear()
    kite.now = clock[0] = NOW
    return cache, kite


def _read(cache, kite, interval, stream, caller="server-chart"):
    record = {}
    bars = asyncio.run(cache.get(TOKEN, interval, datetime.combine(PREV, time.min), NOW.replace(tzinfo=None), False,
                                 kite.fetch, caller=caller, record=record, stream=stream))
    return bars, record["outcome"]


@pytest.mark.parametrize("interval", ["minute", "5minute", "15minute", "60minute"])
def test_todays_tail_comes_from_the_stream_with_the_same_bars_and_no_kite_call(interval):
    cache, kite = _held(interval)
    expected = asyncio.run(Kite(interval, NOW).fetch(datetime.combine(PREV, time.min), NOW.replace(tzinfo=None)))
    collector = Collector()
    bars, outcome = _read(cache, kite, interval, _tail(collector).bars)
    assert kite.calls == [] and outcome == "stream" and len(collector.reads) == 1
    assert bars == expected                     # held PREV bars + today's from the stream, as one Kite read gives them
    assert cache.counters["stream_tails"] == 1


def test_stream_bars_are_never_stored():
    cache, kite = _held("5minute")
    _read(cache, kite, "5minute", _tail(Collector()).bars)
    _bars, outcome = _read(cache, kite, "5minute", None)
    assert outcome == "miss" and len(kite.calls) == 1 and kite.calls[0][0].date() == DAY   # today still Kite's own


def test_an_index_has_no_volume_as_in_kite():
    cache, kite = _held("5minute")
    bars, outcome = _read(cache, kite, "5minute", _tail(Collector(), index=True).bars)
    today = [b for b in bars if b[0] >= f"{DAY.isoformat()}T09:35"]     # after the held 09:31 read: the stream's
    assert outcome == "stream" and today and all(b[5] == 0 for b in today)


@pytest.mark.parametrize("collector, index", [
    (Collector(covers=None), False),                      # a gap is open on the stream
    (Collector(covers=ist(DAY, 10, 0)), False),           # the stream starts after the first missing bar
    (Collector(through=ist(DAY, 10, 50)), False),         # the stream is behind the read's end
    (Collector(), None),                                  # the instrument master does not know the token
])
def test_kite_answers_whatever_the_stream_cannot_prove(collector, index):
    cache, kite = _held("5minute")
    expected = asyncio.run(Kite("5minute", NOW).fetch(datetime.combine(PREV, time.min), NOW.replace(tzinfo=None)))
    bars, outcome = _read(cache, kite, "5minute", _tail(collector, index).bars)
    assert outcome == "miss" and len(kite.calls) == 1 and bars == expected


def test_a_batch_caller_keeps_reading_kite():
    cache, kite = _held("5minute")
    collector = Collector()
    _bars, outcome = _read(cache, kite, "5minute", _tail(collector).bars, caller="jobs")
    assert outcome == "miss" and len(kite.calls) == 1 and collector.reads == []


def test_out_of_session_the_stream_is_not_asked():
    collector = Collector()
    tail = _tail(collector)
    saturday = ist(date(2026, 11, 7), 11, 0)
    got = asyncio.run(tail.bars(TOKEN, "5minute", datetime(2026, 11, 7, 9, 15), datetime(2026, 11, 7, 10, 59, 59),
                                saturday))
    before_open = asyncio.run(tail.bars(TOKEN, "minute", datetime(2026, 11, 6, 9, 15), datetime(2026, 11, 6, 9, 15, 30),
                                        ist(DAY, 9, 15, 30)))
    assert got is None and before_open is None and collector.reads == []


@pytest.mark.parametrize("switch", [None, "", "false", "0", "off"])
def test_switch_off_by_default_means_kite_as_before(monkeypatch, switch):
    """Owner 23-24 Oct: a new market-data read path ships default off. Off: no stream tail, the read asks Kite."""
    from market_data import stream_tail
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://collector:8005")
    if switch is None:
        monkeypatch.delenv(stream_tail.SWITCH_ENV, raising=False)
    else:
        monkeypatch.setenv(stream_tail.SWITCH_ENV, switch)
    assert stream_tail.from_environment(lambda: None) is None
    cache, kite = _held("5minute")
    expected = asyncio.run(Kite("5minute", NOW).fetch(datetime.combine(PREV, time.min), NOW.replace(tzinfo=None)))
    bars, outcome = _read(cache, kite, "5minute", None)
    assert outcome == "miss" and len(kite.calls) == 1 and bars == expected


def test_switch_on_needs_the_collector_url(monkeypatch):
    from market_data import stream_tail
    monkeypatch.setenv(stream_tail.SWITCH_ENV, "true")
    monkeypatch.delenv("SIGNAL_ENGINE_URL", raising=False)
    assert stream_tail.from_environment(lambda: None) is None
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://collector:8005")
    tail = stream_tail.from_environment(lambda: None)
    assert isinstance(tail, HistoryStreamTail) and tail.reader.base() == "http://collector:8005"


def test_master_lookup_tells_an_index_from_other_instruments():
    class Master:
        def token_history(self, exchange, token):
            rows = {("NSE", 256265): [{"segment": "INDICES"}], ("NFO", 12345): [{"segment": "NFO-OPT"}]}
            return rows.get((exchange, token), [])

    lookup = master_index_lookup(lambda: Master())
    assert [asyncio.run(lookup(t)) for t in (256265, 12345, 999)] == [True, False, None]
    assert asyncio.run(master_index_lookup(lambda: None)(256265)) is None
