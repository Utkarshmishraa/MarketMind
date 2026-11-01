"""Fake Kite harness for the live idea pass (WS-C / T-252).

The service is the real ``IdeasService``; only ``fetch_zerodha_candles`` (the single network call) is replaced. The
fake records every request and the largest number in flight, and serves bars up to the requested ``to`` time, so a
pass behaves like production without credentials. Real time is scaled: ``scale`` = 400 means the production
limiter's 2 requests/s becomes 800/s and a 0.7 s Kite round trip becomes 1.75 ms; multiply measured seconds by
``scale`` to read them as production seconds.
"""
from __future__ import annotations

import asyncio
import time as _time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from ideas.candles import Candle
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import IdeaStore

SESSION = date(2026, 10, 6)
EXPIRY = date(2026, 10, 27)
INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "day": 375}


def at_ist(day: date, hhmm: str) -> datetime:
    hours, minutes = hhmm.split(":")
    return datetime(day.year, day.month, day.day, int(hours), int(minutes), tzinfo=IST)


class FakeKite:
    def __init__(self, *, scale: float = 400.0, latency_s: float = 0.7, sessions: set[date] | None = None) -> None:
        self.scale, self.latency = scale, latency_s / scale
        self.requests: list[tuple[int, str, datetime, datetime]] = []
        self.in_flight = self.peak_in_flight = 0
        self.stamps: list[float] = []
        self.breakout: set[int] = set()   # underlying tokens that push through the previous-day high today
        self.fail_tokens: set[int] = set()
        self.sessions = sessions
        self.prices: dict[str, float] = {}      # last price per underlying for the quote screen (default 100.0)
        self.quote_requests = 0
        self.clock = None                       # T-267: virtual wall clock (callable -> aware datetime) or None
        self.publish_delay_s = 0.0              # T-267: a bar is served only this long after it closed
        self.stamp_clock = _time.monotonic      # T-267: the virtual-clock test stamps requests in loop time
        self.option_book: dict[str, dict] = {}  # T-939: tradingsymbol -> live option quote served to the stop watch
        self.option_quote_requests = 0

    @property
    def count(self) -> int:
        return len(self.requests)

    def production_seconds(self, started: float, ended: float) -> float:
        return (ended - started) * self.scale

    def max_rate_per_production_second(self) -> float:
        """Largest number of requests started inside any one production second (the limiter must keep this <= rps)."""
        window = 1.0 / self.scale
        stamps, best, left = sorted(self.stamps), 0, 0
        for right, stamp in enumerate(stamps):
            while stamp - stamps[left] >= window:
                left += 1
            best = max(best, right - left + 1)
        return float(best)

    @staticmethod
    def underlying_of(token: int) -> int | None:
        return None if token < 100_000 else ((token - 100_000) % 1_000_000) // 100

    def price_at(self, token: int, minutes: float, today: bool) -> float:
        """Underlying: flat 100 (a breakout token drifts up 0.012 per minute from the open). Option premium: flat
        around 4-5, and for a breakout token rising, dipping at minute 100 (the pull-back an IDEA waits for) and
        then rising again through the quoted entry."""
        underlying = token < 100_000 or token == 256265
        if underlying:
            return round(100.0 + (0.012 * minutes if today and token in self.breakout else 0.0), 2)
        base = 4.0 + (token % 7) * 0.2
        if not today or self.underlying_of(token) not in self.breakout:
            return round(base, 2)
        if minutes < 100:
            return round(base + 0.004 * minutes, 2)
        peak = base + 0.4
        if minutes < 106:
            return round(peak * 0.88, 2)
        return round(peak * 0.88 + 0.06 * (minutes - 105), 2)

    def bars(self, token: int, interval: str, start: datetime, end: datetime) -> list[Bar]:
        step = INTERVAL_MINUTES[interval]
        out: list[Bar] = []
        day = start.astimezone(IST).date()
        last = end.astimezone(IST).date()
        while day <= last:
            if day.weekday() < 5 and (self.sessions is None or day in self.sessions or day == SESSION):
                clock = at_ist(day, "09:15")
                close = at_ist(day, "15:30")
                while clock < close:
                    if clock >= start and clock + timedelta(minutes=step) <= end:
                        minutes = (clock - at_ist(day, "09:15")).total_seconds() / 60
                        price = self.price_at(token, minutes, day == SESSION)
                        # T-900: one volume model for every interval: minute m of the session trades 1000 + m, and
                        # a longer bar carries the sum of its minutes (was 1000 + bar index for every interval, so a
                        # 5-minute bucket of 1-minute bars was ~5x the same slot's 5-minute bar of earlier sessions
                        # and the T-876 time-of-day relative volume saw a permanent 5x surge)
                        first = int(minutes)
                        volume = sum(1000 + first + j for j in range(step))
                        out.append(Bar(clock, price, price + 0.03, price - 0.03, price, volume))
                    clock += timedelta(minutes=step)
            day += timedelta(days=1)
        return out

    async def quotes(self, client, api_base, api_key, access_token, symbols: list[str]) -> list[dict]:
        """The one batch quote request of a fast pass (a different Kite endpoint from history; counted apart)."""
        self.quote_requests += 1
        await asyncio.sleep(self.latency)
        rows = []
        for symbol in symbols:
            name = symbol.split(":", 1)[-1]
            rows.append({"symbol": name, "last_price": self.prices.get(name, 100.0), "status": "VALID"})
        return rows

    async def option_quotes(self, contracts: list[dict]) -> dict:
        """T-939: the stop watch's one option-quote read (liquidity.prefetch_contract_quotes shape: tradingsymbol ->
        (quote, reason)). A contract not in ``option_book`` gets no answer, as when Insight has none; never a network
        call (the real path would try the engine WebSocket and Insight on loopback)."""
        self.option_quote_requests += 1
        await asyncio.sleep(self.latency)
        out = {}
        for contract in contracts:
            ts = str(contract.get("tradingsymbol") or "").upper()
            if ts in self.option_book:
                out[ts] = (self.option_book[ts], None)
        return out

    async def fetch(self, *, client=None, instrument_token: int,
                    interval: str, from_dt: datetime, to_dt: datetime, strict: bool = False, recheck=None):
        if recheck is not None:            # T-2638: market-data's re-adjust read; this fake never re-adjusts
            recheck(False)
        self.requests.append((instrument_token, interval, from_dt, to_dt))
        self.stamps.append(self.stamp_clock())
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.latency)
            if instrument_token in self.fail_tokens:
                raise RuntimeError("fake Kite failure")
            if interval != "day":               # T-1313: Kite selects by bar OPEN; a 'to' strictly inside a bar
                step = timedelta(minutes=INTERVAL_MINUTES[interval])   # holds that bar (the close-bound below)
                anchor = to_dt.astimezone(IST).replace(hour=9, minute=15, second=0, microsecond=0)
                opened = anchor + step * ((to_dt.astimezone(IST) - anchor) // step)
                if opened != to_dt:
                    to_dt = opened + step
            if self.clock is not None:          # never a bar Kite has not published yet (closed + publish delay)
                to_dt = min(to_dt, self.clock() - timedelta(seconds=self.publish_delay_s))
            rows = self.bars(instrument_token, interval, from_dt, to_dt)
        finally:
            self.in_flight -= 1
        minutes = INTERVAL_MINUTES[interval]
        return [Candle(b.ts.astimezone(timezone.utc), b.ts.astimezone(timezone.utc) + timedelta(minutes=minutes),
                       b.open, b.high, b.low, b.close, int(b.volume), True, interval) for b in rows]


class FakeSessions:
    def __init__(self, session: str = "ACTIVE") -> None:
        self.session = session

    def current_session(self, now):
        return SimpleNamespace(value=self.session)

    def is_market_open_today(self, day):
        return day.weekday() < 5

    def calendar_verified(self, day):
        return True


class FakeWatchMarket:
    def __init__(self, symbols: list[str]) -> None:
        rows = []
        for i, symbol in enumerate(symbols):
            rows.append({"symbol": symbol, "instrument_token": i + 1, "exchange": "NSE", "segment": "NSE"})
            for kind in ("CE", "PE"):
                for strike in (95, 100, 105, 110, 115):
                    token = 100_000 + (i + 1) * 100 + strike // 5 + (1_000_000 if kind == "PE" else 0)
                    rows.append({"symbol": f"{symbol}26OCT{strike}{kind}", "instrument_token": token, "exchange": "NFO",
                                 "underlying": symbol, "expiry": EXPIRY.isoformat(), "strike": float(strike),
                                 "option_type": kind, "lot_size": 100, "segment": "NFO-OPT"})
        self.rows = rows

    async def catalogue(self):
        return self.rows


def lifecycle_only(monkeypatch) -> None:
    """T-1006: the staged loss filters off for a harness that pins the idea lifecycle or its timing alone (the fake NIFTY
    50 is flat and a fake premium of ~5 on a 100 lot cannot cover its costs, so every stock entry would be cancelled
    LOSS_FILTER). The filters have their own tests (test_t1006_loss_filters)."""
    from ideas.ideas import service as service_module
    real = service_module.load_params

    def params() -> dict:   # each caller its own copy, as load_params hands out
        out = real()
        out["staged"]["loss_filters"] = {"mode": "off"}
        return out
    monkeypatch.setattr(service_module, "load_params", params)


def build_service(tmp_path, *, symbols: int = 60, watch: int = 12, scale: float = 400.0, latency_s: float = 0.7,
                  monkeypatch=None):
    """(service, kite, names). ``monkeypatch`` patches the one network function and the option-bias filter."""
    from ideas.ideas import service as service_module
    from ideas.ideas import pacing as pacing_module
    from ideas.ideas.series import Bar as _Bar

    names = [f"S{i:03d}" for i in range(symbols)]
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    kite = FakeKite(scale=scale, latency_s=latency_s)
    yesterday = date(2026, 10, 5)
    daily: list[_Bar] = []
    day, count = yesterday, 0
    while count < 300:
        if day.weekday() < 5:
            daily.append(_Bar(at_ist(day, "09:15"), 99.5, 101.0, 99.0, 100.0 + count * 0.0, 100000))
            count += 1
        day -= timedelta(days=1)
    daily.sort(key=lambda b: b.ts)
    # The last daily bar fixes the previous-day high at 100.5 and low at 99.0
    daily[-1] = _Bar(daily[-1].ts, 99.8, 101.0, 99.0, 100.0, 100000)
    for name in names + ["NIFTY_50"]:
        store.upsert_daily_bars(name, daily)
    members = {n: {"symbol": n, "industry": f"IND{i % 8}", "company": n} for i, n in enumerate(names)}
    store.save_scan({"scan_id": "fake", "created_at": datetime.now(timezone.utc).isoformat(), "as_of": "2026-10-05",
                     "mode": "LIVE", "config_version": "x", "members": members, "watchlist": names[:watch],
                     "buy": [], "sell": []})
    settings = SimpleNamespace(zerodha_api_base_url="https://fake.invalid")
    manager = SimpleNamespace(zerodha_credentials=lambda: ("key", "token"), client=None)
    service = service_module.IdeasService(settings, manager, FakeWatchMarket(names), store, FakeSessions())
    service.limiter = pacing_module.RateLimiter(2.0 * scale)
    service._option_quotes = kite.option_quotes     # T-939: the stop watch never leaves the harness
    if monkeypatch is not None:
        monkeypatch.setattr("ideas.candles.fetch_zerodha_candles", kite.fetch)
        monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", kite.quotes)
        monkeypatch.setattr(service_module, "option_bias", lambda ctx: "CE")
    return service, kite, names
