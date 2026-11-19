"""Synthetic data for the channel watch tests (T-4238). Every post, name and number here is invented: the format follows the
studied channel's template words, but no real post is copied (owner 30 Oct: nothing of the channel is redistributed).
The day is Thu 19 Nov 2026 (a trading day in core/config/market_calendar.json)."""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aiad.channel_watch.contracts import Post
from aiad.channel_watch.evidence import Bar
from aiad.channel_watch.window import Clock

IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2] / "core"
DAY = date(2026, 11, 19)


def at(h: int, m: int, s: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, s, tzinfo=IST)


@pytest.fixture
def clock(monkeypatch):
    """The real session owner over the repository's schedule and holiday list."""
    try:
        import shared.session  # noqa: F401
    except ImportError:
        monkeypatch.syspath_prepend(str(CORE))
        sys.modules.pop("shared", None)
    return Clock()


WATCHLIST = "WATCHLIST\nNIFTY 23200 CE NOV 25\nACMEBANK 1500 PE NOV"
IDEA_INDEX = ("New Options Idea Posted on Liquide App\nBUY NIFTY 23200 CE 25 NOV @ 184\nTarget: 205 / 220 / 260\nStop Loss: 160")
UPDATE_T1 = "NIFTY 23200 CE Target 1 achieved at 208.8. Book partial profit. SL to cost"
UPDATE_BOOK = "NIFTY 23200 CE book profit at 204.4"
IDEA_STOCK = "BUY ACMEBANK 1500 PE NOV @ 24.8\nTargets 29 / 34\nSL 18"
UPDATE_EXIT_ALERT = "ACMEBANK 1500 PE exit alert"
CHATTER = "Intraday outlook: NIFTY above 23250 is bullish"
GIBBERISH = "xyz qq 123 lorem"
IDEA_TRIGGER = "BUY NIFTY 23300 CE above 23280 target 23350 sl 23220"


def day_posts() -> list[Post]:
    """One synthetic day, in time order (post ids are the channel's message numbers)."""
    return [
        Post("100", at(9, 30), WATCHLIST),
        Post("101", at(9, 36), IDEA_INDEX, has_image=True),
        Post("102", at(9, 38), UPDATE_T1, reply_to="101"),
        Post("103", at(9, 50), UPDATE_BOOK, reply_to="101"),
        Post("104", at(10, 5), IDEA_STOCK),
        Post("105", at(10, 40), UPDATE_EXIT_ALERT),
        Post("106", at(11, 0), CHATTER),
        Post("107", at(11, 15), GIBBERISH),
        Post("108", at(12, 0), IDEA_TRIGGER),
    ]


INSTRUMENTS = [
    {"tradingsymbol": "NIFTY26NOV23200CE", "name": "NIFTY", "expiry": "2026-11-25", "strike": 23200.0, "instrument_type": "CE",
     "lot_size": 75, "instrument_token": 111, "segment": "NFO-OPT"},
    {"tradingsymbol": "NIFTY26DEC23200CE", "name": "NIFTY", "expiry": "2026-12-29", "strike": 23200.0, "instrument_type": "CE",
     "lot_size": 75, "instrument_token": 112, "segment": "NFO-OPT"},
    {"tradingsymbol": "NIFTY26NOV23300CE", "name": "NIFTY", "expiry": "2026-11-25", "strike": 23300.0, "instrument_type": "CE",
     "lot_size": 75, "instrument_token": 113, "segment": "NFO-OPT"},
    {"tradingsymbol": "ACMEBANK26NOV1500PE", "name": "ACMEBANK", "expiry": "2026-11-25", "strike": 1500.0, "instrument_type": "PE",
     "lot_size": 500, "instrument_token": 222, "segment": "NFO-OPT"},
]


def minute_bars(start: datetime, prices: list[tuple[float, float, float, float]]) -> list[Bar]:
    return [Bar(start + timedelta(minutes=i), *p) for i, p in enumerate(prices)]


def index_option_bars() -> list[Bar]:
    """NIFTY 23200 CE from 09:36: opens at their 184, first target 205 is touched at 09:38, they book 204.4 at 09:50."""
    prices = [(184, 186, 183, 185), (185, 190, 184, 189), (189, 210, 188, 208)] + [(208, 209, 203, 205)] * 11 + [(205, 206, 203, 204.4)]
    return minute_bars(at(9, 36), prices)


def stock_option_bars() -> list[Bar]:
    """ACMEBANK 1500 PE from 10:05: opens at 26 (above their 24.8), falls through their stop 18 well before any target."""
    prices = [(26, 26.5, 25, 25.5)] + [(25.5 - 0.25 * i, 25.6 - 0.25 * i, 25.2 - 0.25 * i, 25.3 - 0.25 * i) for i in range(1, 36)]
    return minute_bars(at(10, 5), prices)


def underlying_bars_5m(clock, last: datetime) -> list[Bar]:
    """Five-minute bars of NIFTY over the three sessions before DAY and DAY up to ``last``, rising all the way (an up trend)."""
    out: list[Bar] = []
    price = 22800.0
    for day in (date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18), DAY):
        opened = clock.session_open(day)
        for i in range(75):
            t = opened + timedelta(minutes=5 * i)
            if day == DAY and t + timedelta(minutes=5) > last:
                break
            out.append(Bar(t, price, price + 3, price - 1, price + 2))
            price += 2
    return out


def candles(bars: list[Bar]) -> list[list]:
    """Bars as Kite serves candles: [time, open, high, low, close, volume]."""
    return [[b.at.strftime("%Y-%m-%dT%H:%M:%S+0530"), b.o, b.h, b.l, b.c, 100] for b in bars]


class FakeReaders:
    """The reads of aiad.channel_watch.readers.Readers, answered from synthetic data."""

    def __init__(self, clock, *, quote=None, fail: set[str] | None = None) -> None:
        self.clock, self.quote, self.fail = clock, quote, fail or set()
        self.bars = {111: index_option_bars(), 222: stock_option_bars()}
        self.calls: list[str] = []

    def _maybe(self, name: str) -> None:
        from aiad.channel_watch.readers import ReadFailed
        self.calls.append(name)
        if name in self.fail:
            raise ReadFailed(f"{name} is down")

    def instruments(self):
        self._maybe("instruments")
        return INSTRUMENTS

    def option_quote(self, tradingsymbol):
        self._maybe("option_quote")
        return self.quote

    def option_minutes(self, token, start, end):
        self._maybe("option_minutes")
        return candles([b for b in self.bars.get(int(token), []) if start <= b.at <= end])

    def underlying_bars(self, symbol, start, end):
        self._maybe("underlying_bars")
        return candles([b for b in underlying_bars_5m(self.clock, end) if start <= b.at <= end])

    def ideas_of(self, day):
        self._maybe("ideas_of")
        return [{"symbol": "NIFTY", "family": "INDEX_BREAKOUT", "idea_id": "x1", "entry_at": "2026-11-19 09:40:00+05:30",
                 "contract": {"option_type": "CE"}},
                {"symbol": "OTHERCO", "family": "INDEX_BREAKOUT", "idea_id": "x2", "entry_at": "2026-11-19 09:36:00+05:30",
                 "contract": {"option_type": "CE"}},
                {"symbol": "NIFTY", "family": "INDEX_BREAKOUT", "idea_id": "x3", "entry_at": "2026-11-19 13:00:00+05:30",
                 "contract": {"option_type": "CE"}}]

    def family_record(self):
        self._maybe("family_record")
        return {"families": {"rows": [{"family": "INDEX_BREAKOUT", "side": "CE", "trades": 1000, "t1_rate": 0.3,
                                       "certification": "NOT_CERTIFIED", "from_session": "2018-01-01", "to_session": "2024-08-26"}]}}


def audit_trades(n: int = 120) -> tuple[list[dict], dict[str, dict]]:
    """Synthetic audit rows in the R-117 trades.json / verified.json shape: index CE ideas at 09:45 with a priced result."""
    trades, context = [], {}
    for i in range(n):
        up = i % 3 != 0     # two thirds end up
        trades.append({"id": f"S{i:05d}", "is_index": True, "side": "CE", "action": "BUY", "entry_type": "at_price", "entry": 100.0,
                       "targets": [130.0], "stop": 80.0, "idea_time": "2026-11-16T09:45+05:30", "expiry": "2026-11-25",
                       "outcome": "exit at price", "close_price": 110.0 if up else 90.0,
                       "partials": [{"price": 120.0}] if i % 2 == 0 else [], "target_hits": []})
        context[f"S{i:05d}"] = {"status": "ok", "ema15_up": True}
    return trades, context
