"""T-3051 (live 6 Nov: server-chart p50 925 ms in quiet windows, charts waiting 0.4-1.5 s): every chart read with a miss asked
Kite for today's tail, and a page's 3-7 reads burst at the shared 2.5/s history budget.

Now today's bars of a contract on the stream come from the collector's closed minutes, closed sessions from market-data's
held days, and Kite only when the stream cannot have them. Every candle is SIMULATED; no Kite, no network; a fixed clock."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from shared.contracts.engine_bars import closed_days_end
from shared.contracts import stream_minutes
from shared.contracts.kite_history import last_bar_open
from src.services import chart_history_service as svc
from src.services import chart_stream_tail as tail

IST = svc.IST
DAY = (2026, 10, 23)            # a Friday session
TOKEN = 738561
PREVIOUS = datetime(2026, 10, 22, tzinfo=IST)
INTRADAY = ("minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute")


def ist(hh: int, mm: int, ss: int = 0, day: tuple = DAY) -> datetime:
    return datetime(*day, hh, mm, ss, tzinfo=IST)


NOW = ist(11, 2, 30)            # in session: the 11:01 minute is the last closed one
WHOLE_WAIT_S = 30.0             # market-data's fake answers at once: every top-up of ``read`` finishes inside its read


def _minutes() -> dict[datetime, tuple]:
    """SIMULATED minute bars of the session before and of the test day up to 16:00; 09:40 did not trade."""
    out = {}
    for day, last in ((PREVIOUS, (15, 29)), (ist(0, 0), (15, 29))):
        at = day.replace(hour=9, minute=15)
        n = 0
        while at <= day.replace(hour=last[0], minute=last[1]):
            n += 1
            if not (at.hour == 9 and at.minute == 40):
                price = 100.0 + (n % 37) * 0.25
                out[at] = (price, price + 0.5, price - 0.5, price + 0.25, 100 + n)
            at += timedelta(minutes=1)
    return out


MINUTES = _minutes()


def kite_rows(interval: str, start: datetime, end: datetime, seen: datetime | None = None) -> list[list]:
    """What a Kite read gives: bars on the session grid built from the minutes that traded and happened before ``seen``,
    the forming bar too. Rows selected by open time."""
    bars: dict[datetime, list] = {}
    for at in sorted(MINUTES):
        if seen is not None and at + timedelta(minutes=1) > seen:
            continue
        bucket = last_bar_open(interval, at).replace(tzinfo=IST)
        if not start <= bucket <= end:
            continue
        o, h, l, c, v = MINUTES[at]
        row = bars.setdefault(bucket, [bucket.isoformat(), o, h, l, c, 0])
        row[2], row[3], row[4], row[5] = max(row[2], h), min(row[3], l), c, row[5] + v
    return [bars[t] for t in sorted(bars)]


class Resp:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload


class MarketData:
    """market-data's history endpoint: records every window, and which of them reach today (a Kite call)."""

    def __init__(self, seen: datetime | None = NOW, volume_factor: int = 1):
        self.calls, self.seen, self.volume_factor = [], seen, volume_factor

    async def get(self, url, headers=None, params=None):
        interval = url.rsplit("/", 1)[-1]
        start = datetime.fromisoformat(params["from"]).replace(tzinfo=IST)
        end = datetime.fromisoformat(params["to"]).replace(tzinfo=IST)
        self.calls.append({"interval": interval, "from": start, "to": end, "recheck": params.get("recheck"),
                           "caller": (headers or {}).get("X-MarketMind-Caller")})
        rows = kite_rows(interval, start, end, self.seen)
        if self.volume_factor != 1:
            rows = [r[:5] + [r[5] * self.volume_factor] for r in rows]
        return Resp({"provider": "KITE", "candles": rows})

    def asked_today(self) -> list[dict]:
        return [c for c in self.calls if c["to"] >= ist(9, 15)]

    async def aclose(self):
        pass


class Collector:
    """The collector's GET /bars/{token} (contract: collector/bars_read.py) on the same minutes."""

    def __init__(self, through: datetime = ist(11, 2), covers: datetime | None = ist(9, 15), status: int = 200,
                 error: str | None = None, raises: Exception | None = None):
        self.through, self.covers, self.status, self.error, self.raises = through, covers, status, error, raises
        self.reads: list[dict] = []

    async def get(self, url, params=None, timeout=None):
        self.reads.append({"url": url, "params": params, "timeout": timeout})
        if self.raises is not None:
            raise self.raises
        if self.error:
            return Resp({"error": self.error}, 404)
        if self.status != 200:
            return Resp({}, self.status)
        since = datetime.fromisoformat(params["since"])
        rows = [{"ts_open": at.astimezone(timezone.utc).isoformat(), "o": MINUTES[at][0], "h": MINUTES[at][1],
                 "l": MINUTES[at][2], "c": MINUTES[at][3], "v": MINUTES[at][4]}
                for at in sorted(MINUTES) if at >= since and at + timedelta(minutes=1) <= self.through]
        return Resp({"token": TOKEN, "tf": "1m", "covers_from": self.covers.isoformat() if self.covers else None,
                     "complete_through": self.through.isoformat(), "bars": rows})


def reader(collector: Collector, clock=lambda: 1000.0) -> tail.StreamReader:
    return tail.StreamReader(base="http://collector:8005", client=collector, clock=clock)


def _clear():
    for table in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS, svc._GAP_CHECKED,
                  svc._CLOSED_DAYS_READ, svc._FILE_WRITTEN):
        table.clear()


@pytest.fixture(autouse=True)
def _clean():
    _clear()
    yield
    _clear()


def seed(base, symbol: str, interval: str, through: datetime = ist(15, 29, day=(2026, 10, 22))) -> list[dict]:
    """The display cache: Kite's bars of the session before, through ``through``."""
    rows = svc.parse_rows(kite_rows(interval, PREVIOUS, through), interval)
    svc.save_cache(symbol, interval, rows, base)
    return rows


def read(base, md, stream, interval="5minute", symbol="RELIANCE", now=NOW, to=None, from_dt=PREVIOUS, **kw):
    async def go():
        return await svc.get_candles(symbol, interval, from_dt.astimezone(timezone.utc),
                                     (to or now).astimezone(timezone.utc), client_factory=lambda: md, cache_base=base,
                                     token=TOKEN, now=now.astimezone(timezone.utc), tail_wait_seconds=WHOLE_WAIT_S,
                                     stream_reader=stream, **kw)
    return asyncio.run(go())


def day_checked(symbol="RELIANCE", interval="5minute", base=None):
    """The equity's re-adjust check of this session already ran (tested on its own below)."""
    svc._READJUST_CHECKED[(str(base), symbol, interval)] = "2026-10-23"


def test_in_session_todays_bars_cost_no_kite_call(tmp_path):
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    md, on_stream = MarketData(), Collector()
    first = read(tmp_path, md, reader(on_stream))
    assert md.asked_today() == [], "today's bars were asked of Kite"
    assert first["candles"][-1]["time"] == int(ist(11, 0).timestamp())
    assert first["source"] == "stream+cache" and first["tail_pending"] is False and first["partial"] is False
    assert on_stream.reads[0]["params"]["leased"] == "true"     # a leased option contract is on the stream too
    closed_reads = list(md.calls)
    assert len(closed_reads) == 1 and closed_reads[0]["to"] == ist(15, 39, 59, day=(2026, 10, 22))   # held days: no Kite
    read(tmp_path, md, reader(on_stream))
    assert md.calls == closed_reads, "the closed sessions are read once per session"


@pytest.mark.parametrize("interval", INTRADAY)
def test_stream_bars_equal_a_kite_read(tmp_path, interval):
    seed(tmp_path, "RELIANCE", interval)
    day_checked(interval=interval, base=tmp_path)
    got = read(tmp_path, MarketData(), reader(Collector()), interval=interval)["candles"]
    today = [c for c in got if c["time"] >= int(ist(9, 15).timestamp())]
    kite = svc.parse_rows(kite_rows(interval, ist(9, 15), NOW, seen=ist(11, 2)), interval)
    assert today and today == kite
    whole = svc.parse_rows(kite_rows(interval, PREVIOUS, NOW, seen=ist(11, 2)), interval)
    assert got == whole, "closed sessions + today must read as one Kite read of the window"


def test_index_volume_is_zero_as_in_kites_index_candles(tmp_path):
    rows = tail.chart_rows([tail.MinuteRow(ist(9, 15).astimezone(timezone.utc), 10.0, 11.0, 9.0, 10.5, 77)], "5minute", index=True)
    assert rows[0]["volume"] == 0
    rows = tail.chart_rows([tail.MinuteRow(ist(9, 15).astimezone(timezone.utc), 10.0, 11.0, 9.0, 10.5, 77)], "5minute", index=False)
    assert rows[0]["volume"] == 77


def test_a_page_burst_of_one_contract_is_one_collector_read(tmp_path):
    collector, clock_at = Collector(), [1000.0]
    stream = reader(collector, clock=lambda: clock_at[0])
    md = MarketData()

    async def burst():
        return await asyncio.gather(*(svc.get_candles("RELIANCE", i, PREVIOUS.astimezone(timezone.utc),
                                                      NOW.astimezone(timezone.utc), client_factory=lambda: md,
                                                      cache_base=tmp_path, token=TOKEN, now=NOW.astimezone(timezone.utc),
                                                      tail_wait_seconds=WHOLE_WAIT_S, stream_reader=stream)
                                      for i in ("minute", "5minute", "15minute", "60minute")))
    for interval in ("minute", "5minute", "15minute", "60minute"):
        seed(tmp_path, "RELIANCE", interval)
        day_checked(interval=interval, base=tmp_path)
    asyncio.run(burst())
    assert len(collector.reads) == 1 and md.asked_today() == []


@pytest.mark.parametrize("name,collector", [
    ("not on the stream", Collector(error="UNKNOWN_TOKEN")),
    ("a gap is open", Collector(covers=None)),
    ("the stream started after today's first bar", Collector(covers=ist(10, 0))),
    ("behind", Collector(through=ist(10, 30))),
    ("down", Collector(raises=OSError("refused"))),
    ("malformed", Collector(status=500)),
])
def test_when_the_stream_cannot_prove_today_one_kite_read_answers(tmp_path, name, collector):
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    md = MarketData()
    got = read(tmp_path, md, reader(collector))
    assert len(md.asked_today()) == 1, name
    assert md.asked_today()[0]["from"] == ist(15, 25, day=(2026, 10, 22))
    assert got["source"] == "kite+cache" and got["candles"][-1]["time"] == int(ist(11, 0).timestamp())


def test_a_stream_that_started_late_serves_once_the_cache_reaches_it(tmp_path):
    """A collector restart at 10:00: the cache holds today up to 10:30 from an earlier Kite read, the stream proves the rest."""
    rows = svc.parse_rows(kite_rows("5minute", PREVIOUS, ist(10, 30), seen=ist(10, 35)), "5minute")
    svc.save_cache("RELIANCE", "5minute", rows, tmp_path)
    day_checked(base=tmp_path)
    md = MarketData()
    got = read(tmp_path, md, reader(Collector(covers=ist(10, 0))))
    assert md.calls == []
    assert got["candles"] == svc.parse_rows(kite_rows("5minute", PREVIOUS, NOW, seen=ist(11, 2)), "5minute")


def test_not_on_the_stream_is_not_asked_again_for_a_while(tmp_path):
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    collector, clock_at = Collector(error="UNKNOWN_TOKEN"), [1000.0]
    stream = reader(collector, clock=lambda: clock_at[0])
    read(tmp_path, MarketData(), stream)
    clock_at[0] += stream_minutes.UNKNOWN_TOKEN_BACKOFF_S - 1
    read(tmp_path, MarketData(), stream)
    assert len(collector.reads) == 1
    clock_at[0] += 2
    read(tmp_path, MarketData(), stream)
    assert len(collector.reads) == 2


def test_stream_rows_are_never_stored_and_kites_final_bars_replace_them_after_the_close(tmp_path):
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    read(tmp_path, MarketData(), reader(Collector()))
    assert svc.load_cache("RELIANCE", "5minute", tmp_path)[-1]["time"] < int(ist(9, 15).timestamp())

    after = ist(16, 30)
    kite_volumes = MarketData(seen=after, volume_factor=2)     # Kite's volume differs from the stream's tick delta
    collector = Collector(through=ist(15, 30))
    got = read(tmp_path, kite_volumes, reader(collector), now=after)
    assert kite_volumes.asked_today(), "the first read after the close takes Kite's final bars"
    assert got["candles"][-1]["time"] == int(ist(15, 25).timestamp())
    expected = svc.parse_rows(kite_rows("5minute", ist(9, 15), after, seen=after), "5minute")
    assert [c for c in got["candles"] if c["time"] >= int(ist(9, 15).timestamp())] == \
        [{**c, "volume": c["volume"] * 2} for c in expected]
    assert got["source"] == "kite+cache"


def test_after_the_close_the_stream_stands_in_while_kites_read_is_queued(tmp_path):
    """A cache that stopped at yesterday must not show an empty today while the final read waits on the Kite budget."""
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)

    class Queued(MarketData):
        async def get(self, url, headers=None, params=None):
            await asyncio.Event().wait()

    after = ist(16, 30)
    md = Queued(seen=after)

    async def go():
        got = await svc.get_candles("RELIANCE", "5minute", PREVIOUS.astimezone(timezone.utc), after.astimezone(timezone.utc),
                                    client_factory=lambda: md, cache_base=tmp_path, token=TOKEN,
                                    now=after.astimezone(timezone.utc), tail_wait_seconds=0.01,
                                    stream_reader=reader(Collector(through=ist(15, 30))))
        for task in svc._TAIL_TASKS.values():
            task.cancel()
        return got
    got = asyncio.run(go())
    assert got["tail_pending"] is True and got["source"] == "stream+cache"
    assert got["candles"][-1]["time"] == int(ist(15, 25).timestamp())


def test_after_a_stocks_own_close_kite_answers_and_the_stream_stands_in_only_until_then(tmp_path):
    """15:20: the F&O market still moves, a stock's series ended at its continuous close, so the stream is behind."""
    close = ist(15, 15)
    now = ist(15, 25)
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    md = MarketData(seen=now)
    got = read(tmp_path, md, reader(Collector(through=close)), now=now)
    assert len(md.asked_today()) == 1 and got["source"] == "kite+cache"
    _clear()
    svc.save_cache("RELIANCE", "5minute", svc.parse_rows(kite_rows("5minute", PREVIOUS, ist(15, 29, day=(2026, 10, 22))), "5minute"),
                   tmp_path)
    day_checked(base=tmp_path)

    class Queued(MarketData):
        async def get(self, url, headers=None, params=None):
            await asyncio.Event().wait()

    async def go():
        got = await svc.get_candles("RELIANCE", "5minute", PREVIOUS.astimezone(timezone.utc), now.astimezone(timezone.utc),
                                    client_factory=lambda: Queued(seen=now), cache_base=tmp_path, token=TOKEN,
                                    now=now.astimezone(timezone.utc), tail_wait_seconds=0.01,
                                    stream_reader=reader(Collector(through=close)))
        for task in svc._TAIL_TASKS.values():
            task.cancel()
        return got
    got = asyncio.run(go())
    assert got["tail_pending"] is True and got["source"] == "stream+cache"
    assert got["candles"][-1]["time"] == int(ist(15, 10).timestamp())


def test_the_re_adjust_check_still_runs_once_a_session_and_never_holds_the_answer(tmp_path):
    seed(tmp_path, "RELIANCE", "5minute")

    class Recheck(MarketData):
        def __init__(self):
            super().__init__()
            self.release = None

        async def get(self, url, headers=None, params=None):
            if params.get("recheck"):
                await self.release.wait()
            return await super().get(url, headers=headers, params=params)

    md = Recheck()

    async def go():
        md.release = asyncio.Event()
        svc._CLOSED_DAYS_READ[(str(tmp_path), "RELIANCE", "5minute")] = closed_days_end(NOW.date())
        got = await svc.get_candles("RELIANCE", "5minute", PREVIOUS.astimezone(timezone.utc), NOW.astimezone(timezone.utc),
                                    client_factory=lambda: md, cache_base=tmp_path, token=TOKEN,
                                    now=NOW.astimezone(timezone.utc), tail_wait_seconds=0.25,
                                    stream_reader=reader(Collector()))
        assert got["tail_pending"] is False and got["candles"][-1]["time"] == int(ist(11, 0).timestamp())
        md.release.set()
        await svc._TAIL_TASKS[(str(tmp_path), "RELIANCE", "5minute")]
    asyncio.run(go())
    assert [c["recheck"] for c in md.calls] == ["true"]
    assert svc._READJUST_CHECKED[(str(tmp_path), "RELIANCE", "5minute")] == "2026-10-23"


def test_an_index_needs_no_re_adjust_check_and_shows_zero_volume(tmp_path):
    seed(tmp_path, "NIFTY 50", "5minute")
    md = MarketData()
    got = read(tmp_path, md, reader(Collector()), symbol="NIFTY 50")
    assert [c["recheck"] for c in md.calls] == [None]
    assert got["candles"][-1]["volume"] == 0


@pytest.mark.parametrize("name,now", [("a Saturday", ist(10, 0, day=(2026, 10, 24))), ("before the first bar", ist(9, 15, 30)),
                                      ("in the pre-open", ist(9, 5))])
def test_no_stream_read_when_no_closed_bar_of_today_can_exist(tmp_path, name, now):
    seed(tmp_path, "RELIANCE", "5minute")
    day_checked(base=tmp_path)
    collector = Collector()
    got = read(tmp_path, MarketData(seen=now), reader(collector), now=now)
    assert collector.reads == [], name
    assert got["candles"]                       # last good bars, as before
    assert got["source"] != "stream+cache"


def test_a_scroll_back_read_is_not_the_streams(tmp_path):
    seed(tmp_path, "RELIANCE", "5minute")
    collector = Collector()
    read(tmp_path, MarketData(), reader(collector), to=ist(12, 0, day=(2026, 10, 22)), from_dt=PREVIOUS)
    assert collector.reads == []


def test_no_engine_url_means_no_stream_read(monkeypatch):
    monkeypatch.delenv(stream_minutes.ENGINE_URL_ENV, raising=False)
    assert tail.StreamReader().enabled() is False
