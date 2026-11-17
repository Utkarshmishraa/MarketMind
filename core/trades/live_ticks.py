"""Live position prices (user, 8 Oct 2026: "position prices were not updating properly and lagging a lot").

Before: the only price of an open position was `last_price` of Kite's REST `/portfolio/positions`, read every 3-10 s
through the server, stamped with the server's fetch time (so `latency_seconds` read -0.2 s on every event of 8 Oct while Kite
minute candles show targets crossed 1-47 minutes before the alert). Now:

  Kite WebSocket (the signal engine's ONE connection, :8005) -> `/ticks/stream?tokens=` (SSE, loopback) -> TickFeed
  -> PersonalTracker.on_ticks (stop / target / trail checked on the tick, coalesced) -> inbox at once -> UI
  `/api/trades/personal/prices` (1 s while a position is open and the tab is visible).

The held contracts (NFO/BFO options and futures, carried legs included) are leased on the engine's connection; Kite
allows 3000 instruments per connection and 3 connections per API key (https://kite.trade/docs/connect/v3/websocket/,
read 8 Oct 2026), so no second connection and no extra REST call is made. When the stream is down or a contract has
not ticked within the quote age limit, the REST snapshot stays the price and is labelled "delayed".
Read-only: nothing here places, modifies or cancels an order; prices only, no account data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from shared.contracts.session_date import IST
from shared.observability.service_token import service_headers   # T-2528: the tick stream leases tokens
from trades import account_reads
from shared.contracts.numeric import parse_number
from trades.price_freshness import tick_is_live

log = logging.getLogger(__name__)
UTC = timezone.utc
WS_SOURCE, REST_SOURCE = "KITE_WS_TICK", "KITE_REST_POSITIONS"
# T-1523: THE price-state word every reader shows (Desk, Trades, quick view): one word per state, sent with the price, so
# no reader keeps its own wording of a source code. "live" = a fresh stream tick; "last trade" = the stream's last trade
# of a contract with no trade since; "delayed" = an old tick the stream cannot vouch for, or the REST snapshot;
# "market closed" = outside the session (the last price and its time).
PRICE_STATES = ("live", "last trade", "delayed", "market closed")
WS_LAST_SOURCE = "KITE_WS_TICK_LAST"   # the stream's last tick of a contract that has not traded within the quote age
# Code review 23 Oct #1: a stored stream tick the stream can no longer vouch for (stream down, contract not held, or not
# from today's session): a delayed price with its own tick age, never "no trade since"
WS_OLD_SOURCE = "KITE_WS_TICK_OLD"
TICK_SOURCES = (WS_SOURCE, WS_LAST_SOURCE)


def closed_price_label(session: str, at: datetime | None, source: str | None) -> str:
    """Off-market label of an open leg's price: "Last traded price · Wed 4 Nov close · traded 15:29" for a stream tick
    (its own exchange time; the date too when it is not that session's), "... · read 02:56" for the REST positions
    snapshot (Kite's last traded price; the time is the read, not the trade)."""
    return f"Last traded price · {session_close_words(session)} · {price_time_words(session, at, source)}"


def session_close_words(session: str) -> str:
    """The price basis of a closed session: "Wed 4 Nov close" (T-2791: the day net's tooltip says it too)."""
    day = datetime.fromisoformat(session).date()
    return f"{day:%a} {day.day} {day:%b} close"


def price_time_words(session: str, at: datetime | None, source: str | None) -> str:
    """What the time of a price is: "traded 15:29" for a stream tick (its exchange time; the date too when it is not
    that session's), "read 02:56" for a REST snapshot (when MarketMind read it, never a trade time; T-3177: "read Sat
    01:32" when that is not the session's own day, so a read after midnight is not taken for that session's time)."""
    if at is None:
        return "time unknown"
    day, local = datetime.fromisoformat(session).date(), at.astimezone(IST)
    if source in (WS_SOURCE, WS_LAST_SOURCE, WS_OLD_SOURCE):
        return f"traded {local:%H:%M}" if local.date() == day else f"traded {local.day} {local:%b} {local:%H:%M}"
    return f"read {local:%H:%M}" if local.date() == day else f"read {local:%a} {local:%H:%M}"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


# The tick path re-checks a position at most this often (coalesced: the newest tick is always the one checked, none is
# dropped). A load control, not a market number.
TICK_EVAL_MIN_SECONDS = _env_float("PERSONAL_TICK_EVAL_MIN_SECONDS", 0.25)
# Code review 23 Oct #2: the engine's "still subscribed" keeps an old tick over a REST price that differs for at most
# this many quote ages. A safety bound, not a market number.
LAST_TICK_HELD_MAX_AGE = _env_float("PERSONAL_LAST_TICK_HELD_MAX_AGE", 4)


@dataclass(frozen=True)
class LiveTick:
    token: int
    ltp: float
    at: datetime            # Kite exchange timestamp of the tick (receive time when the packet had none)
    recv: datetime          # when the engine received it
    at_basis: str           # KITE_EXCHANGE_TIME | ENGINE_RECEIVE_TIME
    # T-2844: the contract's own last trade time (Kite full-mode last_trade_time; None when the packet had none). The
    # first packet of a session carries the PREVIOUS session's last price under today's exchange timestamp.
    traded: datetime | None = None
    # T-3194: the top of the book and the day's volume of a full-mode packet (collector._book; None when absent): a stop
    # is read on a real trade or on the best bid with its age (trades/stop_read.py)
    bid: float | None = None
    ask: float | None = None
    volume: float | None = None


def _parse(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _traded_iso(tick: LiveTick) -> str | None:
    return tick.traded.isoformat() if tick.traded is not None else None


def _book_of(tick: LiveTick, before: dict | None = None) -> dict | None:
    """T-3194: the tick's book as the leg keeps it; ``previous_volume`` = the day's volume at the last different read, so a
    trade's size is the difference. None for a packet with no book and no volume (an ltp-mode packet)."""
    if tick.bid is None and tick.ask is None and tick.volume is None:
        return None
    was = before if isinstance(before, dict) else {}
    previous = was.get("volume") if was.get("volume") != tick.volume else was.get("previous_volume")
    return {"bid": tick.bid, "ask": tick.ask, "volume": tick.volume, "previous_volume": previous,
            "at": tick.at.isoformat()}


def parse_ticks(payload: dict) -> dict[int, LiveTick]:
    out = {}
    for key, row in (payload.get("ticks") or {}).items():
        try:
            token, ltp = int(key), float(row["ltp"])
        except (KeyError, TypeError, ValueError):
            continue
        recv = _parse(row.get("recv_ts"))
        exch = _parse(row.get("exchange_ts"))
        if recv is None or ltp <= 0:
            continue
        out[token] = LiveTick(token, ltp, exch or recv, recv, "KITE_EXCHANGE_TIME" if exch else "ENGINE_RECEIVE_TIME",
                              _parse(row.get("last_trade_ts")), parse_number(row.get("bid")), parse_number(row.get("ask")),
                              parse_number(row.get("volume")))
    return out


# T-3305 (live 6-12 Nov 2026: personal_tick_stream_down ~1,790 times an hour all night while the collector rested): off
# market a stream that cannot be read is the collector resting, not a fault. The retry backs off along these waits
# (seconds; the last repeats) and the state says "resting"; in session the retry stays retry_s. A load control, not a
# market number.
RESTING_BACKOFF_S = (30.0, 60.0, 120.0, 300.0)
RESTING_REASON = "collector resting (market closed)"


class TickFeed:
    """One SSE reader of the engine's watched ticks for a set of instrument tokens; reconnects when the set changes.

    ``resting(now)``: True while no price can move (the Tracker passes shared.session's quiet spell on its calendar,
    personal_config.quiet_since): a failed read then backs off along RESTING_BACKOFF_S with the state "resting"
    instead of "down", and the wait ends early once the quiet spell ends. None (or False) = the in-session retry.

    ``rested(now)`` (T-3475): True while the collector rests for the night by the rest cycle (shared.collector_state):
    no stream is opened at all and nothing is logged as a failure; the state is "resting" until it ends (the morning
    start or the pre-open), re-checked every retry_s."""

    def __init__(self, base: str, transport: httpx.AsyncBaseTransport | None = None, heartbeat_s: float = 2.0,
                 retry_s: float = 2.0, resting: Callable[[datetime], bool] | None = None,
                 clock: Callable[[], datetime] | None = None, resting_backoff_s: tuple[float, ...] = RESTING_BACKOFF_S,
                 rested: Callable[[datetime], bool] | None = None):
        self.base, self.transport = base.rstrip("/"), transport
        self.heartbeat_s, self.retry_s = heartbeat_s, retry_s
        self.resting, self.clock, self.rested = resting, clock or (lambda: datetime.now(UTC)), rested
        self.resting_backoff_s, self._resting_failures = tuple(resting_backoff_s), 0
        self.tokens: frozenset[int] = frozenset()
        self.latest: dict[int, LiveTick] = {}
        self.state: dict[str, Any] = {"stream": "idle", "ws": None, "connected": False, "since": None,
                                      "error": None, "refused": []}
        # Review 23 Oct: the leased tokens the engine's socket confirms it holds (None = not reported by the engine).
        self.subscribed: frozenset[int] | None = None
        self._changed = asyncio.Event()
        self._stopping = False

    def set_tokens(self, tokens) -> bool:
        new = frozenset(int(t) for t in tokens if t is not None)
        if new == self.tokens:
            return False
        self.tokens = new
        for t in [t for t in self.latest if t not in new]:
            del self.latest[t]
        self._changed.set()
        return True

    def connected(self) -> bool:
        return bool(self.state.get("connected"))

    def _mark(self, stream: str, ws: dict | None = None, error: str | None = None) -> None:
        connected = stream == "open" and bool((ws or {}).get("connected"))
        if connected != self.state.get("connected") or stream != self.state.get("stream"):
            self.state["since"] = datetime.now(UTC).isoformat()
        self.state.update(stream=stream, connected=connected, error=error,
                          ws=(ws or {}).get("state") if ws is not None else self.state.get("ws"))

    def apply(self, payload: dict) -> dict[int, LiveTick]:
        """One SSE payload -> updated ticks (only the leased tokens)."""
        self._mark("open", payload.get("ws") or {})
        self._resting_failures = 0
        self.state.pop("reason", None)
        self.state["refused"] = list(payload.get("refused") or [])
        held = payload.get("subscribed")
        try:
            self.subscribed = None if held is None else frozenset(int(t) for t in held)
        except (TypeError, ValueError):
            self.subscribed = None
        fresh = {t: k for t, k in parse_ticks(payload).items() if t in self.tokens}
        self.latest.update(fresh)
        return fresh

    async def _read(self, tokens: frozenset[int], on_ticks: Callable[[dict[int, LiveTick]], Awaitable[None]]) -> None:
        url = f"{self.base}/ticks/stream"
        # DF-4 / T-808: open positions are tier D, the highest; no contract or chart lease can evict them.
        params = {"tokens": ",".join(str(t) for t in sorted(tokens)), "heartbeat_s": self.heartbeat_s, "tier": "D"}
        timeout = httpx.Timeout(connect=5.0, read=max(10.0, 4 * self.heartbeat_s), write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            async with client.stream("POST", url, params=params, headers=service_headers()) as response:   # T-2528
                if response.status_code != 200:
                    raise RuntimeError(f"tick stream HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        payload = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    fresh = self.apply(payload)
                    if fresh:
                        await on_ticks(fresh)
        raise RuntimeError("tick stream ended")

    async def run(self, on_ticks: Callable[[dict[int, LiveTick]], Awaitable[None]]) -> None:
        while not self._stopping:
            tokens = self.tokens
            self._changed.clear()
            if not tokens:
                self._mark("idle")
                try:
                    await asyncio.wait_for(self._changed.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    pass
                continue
            if self._collector_rested():
                self._mark("resting")
                self.state["reason"] = RESTING_REASON
                await self._rested_wait()
                continue
            reader = asyncio.create_task(self._read(tokens, on_ticks))
            changed = asyncio.create_task(self._changed.wait())
            done, _ = await asyncio.wait({reader, changed}, return_when=asyncio.FIRST_COMPLETED)
            for task in (reader, changed):
                if task not in done:
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):   # noqa: BLE001 - a cancelled read is expected
                        pass
            if reader in done:
                delay = self.after_failure(reader.exception())
                if self.state.get("stream") == "resting":
                    await self._resting_wait(delay)
                else:
                    await asyncio.sleep(delay)

    def after_failure(self, exc: BaseException | None) -> float:
        """T-3305: one failed or ended read -> the state, one log line (the exception's type and message) and the wait
        before the next try. Off market (``resting(clock())``): "resting", INFO, the RESTING_BACKOFF_S step; in session
        (or without a session rule): "down", WARNING, retry_s as before."""
        name = type(exc).__name__ if exc else "ended"
        detail = str(exc)[:300] if exc else ""
        now = self.clock()
        if self.resting is not None and self.resting(now):
            steps = self.resting_backoff_s or (self.retry_s,)
            delay = steps[min(self._resting_failures, len(steps) - 1)]
            self._resting_failures += 1
            reason = RESTING_REASON
            if account_reads.peer_refused(exc):
                # T-3600: the collector's port refuses (it is starting, e.g. after a WSL restart): retry in seconds
                # (bounded), so the stream is back within ~30 s of the collector, not up to 300 s later
                delay, reason = min(delay, account_reads.peer_starting_wait(self._resting_failures)),                     account_reads.PEER_STARTING_REASON
            self._mark("resting", error=name)
            self.state["reason"] = reason
            # one INFO line per outage, repeats at DEBUG (a refused peer retries every <= 30 s)
            log.log(logging.INFO if self._resting_failures == 1 or reason == RESTING_REASON else logging.DEBUG,
                    "personal_tick_stream_resting why=%s retry_s=%s tries=%s error=%s detail=%s", reason, delay,
                    self._resting_failures, name, detail)   # T-3807: the words first; the detail runs to the line end
            return delay
        self._resting_failures = 0
        self._mark("down", error=name)
        self.state.pop("reason", None)
        log.warning("personal_tick_stream_down error=%s detail=%s", name, detail)
        return self.retry_s

    async def _resting_wait(self, delay: float) -> None:
        """The off-market back-off, re-checked every retry_s: it ends at once when the quiet spell ends (the pre-open),
        when the token set changes or when the feed stops."""
        end = time.monotonic() + delay
        while not self._stopping and (left := end - time.monotonic()) > 0:
            try:
                await asyncio.wait_for(self._changed.wait(), timeout=min(self.retry_s, left))
                return
            except asyncio.TimeoutError:
                pass
            if not (self.resting is not None and self.resting(self.clock())):
                return

    def _collector_rested(self) -> bool:
        return self.rested is not None and self.rested(self.clock())

    async def _rested_wait(self) -> None:
        """T-3475: wait, without a request, until the collector's rest ends, the token set changes or the feed stops."""
        while not self._stopping and self._collector_rested():
            try:
                await asyncio.wait_for(self._changed.wait(), timeout=self.retry_s)
                return
            except asyncio.TimeoutError:
                pass

    def stop(self) -> None:
        self._stopping = True
        self._changed.set()


class LivePriceMixin:
    """The tick path of PersonalTracker. Every state change goes through the tracker's own lock and storage, so the
    REST pass and the tick path never overwrite each other's position record."""

    feed: TickFeed | None = None

    # ── prices ──
    def live_tick(self, token, now: datetime) -> LiveTick | None:
        """A tick for `token` that is usable as the position's price: stream up, the tick within the quote age and the
        contract not silent (T-1600: price_freshness.tick_is_live)."""
        feed = self.feed
        if feed is None or token is None or not feed.connected():
            return None
        try:
            tick = feed.latest.get(int(token))
        except (TypeError, ValueError):
            return None
        if tick is None or not tick_is_live(tick.at, tick.recv, now, self.cfg.quote_max_age_seconds):
            return None
        return tick

    def _held(self, tok: int) -> bool:
        """The stream can vouch for `tok` now: connected, the token leased, and (when the engine reports its subscribed
        set) still subscribed on the engine's socket."""
        feed = self.feed
        return (feed is not None and feed.connected() and tok in feed.tokens
                and (feed.subscribed is None or tok in feed.subscribed))

    def _in_session_today(self, at: datetime, now: datetime) -> bool:
        from trades.personal_config import session_bounds
        local = at.astimezone(IST)
        if local.date() != now.astimezone(IST).date():
            return False
        bounds = session_bounds(self.cfg, local.date())
        return bounds is not None and bounds[0] <= local.time() <= bounds[1]

    def _session_open_at(self, now: datetime) -> datetime | None:
        """Today's (IST) open of the Tracker's fill/quote window (session_bounds: the shared.session schedule). None: no
        session today (callers fail closed)."""
        from trades.personal_config import session_bounds
        day = now.astimezone(IST).date()
        bounds = session_bounds(self.cfg, day)
        return None if bounds is None else datetime.combine(day, bounds[0], tzinfo=IST)

    def _premium_today(self, pos: dict, now: datetime) -> bool:
        """T-2844 (live 5 Nov 09:15:00 BANKNIFTY 55700 CE: STOP_NEAR quoting the premium 848.4, the previous session's
        price, one second before the first trade of the day at 1,371.3): the leg's premium is a trade of today's
        session. A stream tick carries the contract's own last trade time (Kite full mode); the first packet of a
        session repeats the previous session's last trade under today's exchange timestamp. A REST positions
        last_price has no trade time: equal to Kite's close_price (the previous session's close) it is no trade of
        today yet. Fails closed: no price alert until a trade of today is seen."""
        opened = self._session_open_at(now)
        if opened is None:
            return False
        traded = _parse(pos.get("price_traded_at"))
        if traded is not None and traded < opened:
            return False
        close, ltp = parse_number(pos.get("close_price")), parse_number(pos.get("ltp"))
        return not (pos.get("price_source") == REST_SOURCE and close is not None and ltp is not None
                    and abs(ltp - close) < 1e-9)

    def last_tick(self, token, now: datetime, rest_ltp=None, rest_at: datetime | None = None) -> LiveTick | None:
        """T-1327: the stream's last tick of `token` this IST session, older than the quote age, while the stream is
        connected. A contract that has not traded since keeps its last traded price from the stream: that IS its price
        (with its age), not the REST positions snapshot, whose last_price is Kite's own delayed copy.
        Review 23 Oct: an old tick is only proof of "no trade since" when the REST last_price agrees with it.
        Code review 23 Oct #2: a REST last_price that DIFFERS and was read after the tick means a trade happened since
        (the subscription may have gone silent while the engine still lists the token): REST wins, so a frozen tick can
        never hide a stop or a target. The engine's "still subscribed" counts only when the REST read is older than the
        tick, and then only for a tick within LAST_TICK_HELD_MAX_AGE x the quote age."""
        feed = self.feed
        if feed is None or token is None or not feed.connected():
            return None
        try:
            tok = int(token)
        except (TypeError, ValueError):
            return None
        tick = feed.latest.get(tok)
        if tick is None or tick.at.astimezone(IST).date() != now.astimezone(IST).date():
            return None
        if rest_ltp is not None and abs(float(rest_ltp) - tick.ltp) < 1e-9:
            return tick
        rest_older = rest_at is not None and rest_at < tick.at
        young = (now - tick.at).total_seconds() <= LAST_TICK_HELD_MAX_AGE * self.cfg.quote_max_age_seconds
        held = feed.subscribed is not None and tok in feed.subscribed
        return tick if held and rest_older and young else None

    def _today_tick(self, token, now: datetime) -> dict | None:
        """T-3194: the stream's last trade of today beside a REST price, which the stop read compares it with (FORCEMOT
        18250 CE 6 Nov 14:46: REST 894.40 ten seconds after a tick at 1,057). None: no tick of this contract today."""
        feed = self.feed
        tok = _int(token)
        tick = None if feed is None or tok is None else feed.latest.get(tok)
        if tick is None or tick.at.astimezone(IST).date() != now.astimezone(IST).date():
            return None
        return {"ltp": tick.ltp, "at": tick.at.isoformat(), "traded": _traded_iso(tick)}

    def _live_overlay(self, fresh: dict, now: datetime, rest_at: datetime | None) -> None:
        """REST row -> its price source: the stream's tick when there is one today (fresh, or the last one of a contract
        that has not traded since: T-1327), else the REST snapshot (labelled delayed). Before T-1327 a tick older than
        the quote age lost to the REST last_price, so the stored price flipped between the tick and Kite's snapshot
        (22 Oct RELIANCE NOV 1190 PE: Desk 33.90 'delayed (Kite snapshot)', the stream's last trade 33.45)."""
        token = fresh.get("instrument_token")
        tick = self.live_tick(token, now)
        if tick is not None:
            fresh.update(ltp=tick.ltp, price_source=WS_SOURCE, price_at=tick.at.isoformat(),
                         price_traded_at=_traded_iso(tick), book=_book_of(tick), last_tick=None)
        elif (tick := self.last_tick(token, now, fresh.get("ltp"), rest_at)) is not None:
            # Code review 23 Oct #10: an old tick is stored as the stream's last trade, so an alert raised on it says
            # "no trade since" (its latency measured from that trade), never "a live tick, alerted N minutes late"
            fresh.update(ltp=tick.ltp, price_source=WS_LAST_SOURCE, price_at=tick.at.isoformat(),
                         price_traded_at=_traded_iso(tick), book=_book_of(tick), last_tick=None)
        else:
            fresh.update(price_source=REST_SOURCE, price_at=rest_at.isoformat() if rest_at else None,
                         price_traded_at=None, book=None, last_tick=self._today_tick(token, now))

    def _price_time(self, pos: dict) -> tuple[datetime | None, str]:
        if pos.get("price_source") in TICK_SOURCES and pos.get("price_at"):
            return _parse(pos["price_at"]), "KITE_TICK_TIME"
        # The REST positions read has no quote time; this is the server's fetch time (T-253), not the Kite tick time.
        return self._quote_at, "SERVER_FETCH_TIME"

    @staticmethod
    def _unrealised(pos: dict, ltp: float | None) -> float | None:
        from trades import fills_basis
        if pos.get("pnl_basis") != fills_basis.BASIS or pos.get("avg_price") is None or not pos.get("quantity"):
            return None   # unknown stays unknown (no fills basis: no P&L, T-253)
        return fills_basis.unrealised({"status": "OPEN", "side": pos.get("side"), "open_avg": pos["avg_price"],
                                       "open_quantity": abs(pos["quantity"])}, ltp)

    def _set_price(self, pos: dict, tick: LiveTick) -> None:
        pos.update(ltp=tick.ltp, price_source=WS_SOURCE, price_at=tick.at.isoformat(),
                   price_traded_at=_traded_iso(tick), book=_book_of(tick, pos.get("book")), last_tick=None)
        un = self._unrealised(pos, tick.ltp)
        if un is not None:
            pos["unrealised"] = pos["pnl"] = un
            pos["leg_pnl"] = None if pos.get("realised") is None else round(pos["realised"] + un, 2)

    # ── tick path ──
    async def on_ticks(self, ticks: dict[int, LiveTick], now: datetime | None = None) -> int:
        """Check stop / target / trail of every open position whose contract ticked. Returns positions checked."""
        from trades.personal_config import market_open
        if not ticks:
            return 0
        now = now or datetime.now(UTC)
        if not market_open(now, self.cfg)[0]:
            return 0    # outside the session no price alert is raised (T-253); the price still shows via /prices
        checked = 0
        async with self._lock:
            self.initialize()
            with self.repo.connect() as conn:
                stored = self._open_rows(conn)
            due = [p for p in stored.values() if _int(p.get("instrument_token")) in ticks]
            if not due:
                return 0
            async with self._client() as client:
                for pos in due:
                    tick = ticks[_int(pos["instrument_token"])]
                    if not self._quote_ok(tick.at, now):
                        continue
                    self._set_price(pos, tick)
                    await self._check(client, pos, now)
                    checked += 1
            if checked:
                await self.deliver_pending()   # the alert leaves for the inbox now, not at the next REST pass
        return checked

    async def tick_worker(self) -> None:
        """Run the feed and a coalescing evaluator; keep the leased tokens = open positions' contracts."""
        beat = getattr(self, "tick_beat", None) or (lambda: None)
        if self.feed is None:
            from trades.personal_config import collector_resting, quiet_since
            # T-3305: off market (shared.session's quiet spell on the Tracker's calendar) the collector rests;
            # T-3475: once the rest cycle has stopped it (its record), no request at all until the morning start
            self.feed = TickFeed(self.cfg.signal_engine_base,
                                 resting=lambda now: quiet_since(now, self.cfg) is not None,
                                 rested=lambda now: collector_resting(now, self.cfg))
        feed, dirty, wake = self.feed, {}, asyncio.Event()

        async def collect(fresh: dict[int, LiveTick]) -> None:
            dirty.update(fresh)
            wake.set()
            # owner 8 Nov 2026: the Trades view re-prices its open rows (trades.trades_view, at most once a second)
            changed = getattr(self, "changed", None)
            if changed is not None:
                changed("price")

        async def evaluate() -> None:
            while True:
                await wake.wait()
                wake.clear()
                batch = dict(dirty)
                dirty.clear()
                started = time.monotonic()
                try:
                    await self.on_ticks(batch)
                except Exception as exc:   # noqa: BLE001 - the tick path must survive one bad pass
                    log.warning("personal_tick_check_failed error=%s", type(exc).__name__)
                await asyncio.sleep(max(0.0, TICK_EVAL_MIN_SECONDS - (time.monotonic() - started)))

        async def follow_positions() -> None:
            while True:
                beat()
                try:
                    feed.set_tokens(await asyncio.to_thread(self.open_tokens))
                except Exception as exc:   # noqa: BLE001
                    log.warning("personal_tick_tokens_failed error=%s", type(exc).__name__)
                await asyncio.sleep(1.0)

        tasks = [asyncio.create_task(feed.run(collect)), asyncio.create_task(evaluate()),
                 asyncio.create_task(follow_positions())]
        try:
            await asyncio.gather(*tasks)
        finally:
            feed.stop()
            for t in tasks:
                t.cancel()

    def open_tokens(self) -> set[int]:
        self.initialize()
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        return {t for t in (_int(p.get("instrument_token")) for p in stored.values()) if t is not None}

    # ── read model: the 1 s UI price feed ──
    def live_quote(self, now: datetime, base: dict) -> dict:
        """Price-source fields added to quote_state: live (Kite stream) or delayed (REST snapshot)."""
        feed = self.feed
        stream = None if feed is None else {"connected": feed.connected(), "state": feed.state.get("stream"),
                                             "ws": feed.state.get("ws"), "since": feed.state.get("since"),
                                             "watched": len(feed.tokens), "refused": feed.state.get("refused")}
        if base.get("state") not in ("LIVE", "STALE"):
            return {"source": None, "stream": stream}
        ticks = [self.live_tick(t, now) for t in (feed.tokens if feed else ())]
        ticks = [t for t in ticks if t is not None]
        if ticks:
            newest = max(t.at for t in ticks)
            return {"source": "KITE_WS", "stream": stream, "state": "LIVE", "label": "live · Kite stream",
                    "as_of": newest.isoformat(), "age_seconds": round(max(0.0, (now - newest).total_seconds()), 1),
                    "delayed": False}
        why = ("live stream not running" if feed is None else _down_words(feed) if not feed.connected()
               else "no live tick yet")
        return {"source": "KITE_REST", "stream": stream, "delayed": True,
                "label": f"delayed · Kite positions snapshot ({why})" if base.get("state") == "LIVE" else base.get("label")}

    def position_price(self, pos: dict, now: datetime) -> dict:
        """T-1327: THE price of an open position and its age, for every reader (the 1 s price feed, the positions read,
        the Orchestrator monitor, the Desk, Trades and charts): a fresh stream tick (live); else the stream's last tick
        (KITE_WS_TICK_LAST: no trade since, its own exchange time as the age); else the REST snapshot (delayed).
        Code review 23 Oct #1: "no trade since" only while the stream can vouch for it (connected, the token held, the
        tick inside today's session); a stored tick it cannot vouch for is KITE_WS_TICK_OLD, delayed with its own age.
        `stale` is the server's one answer for every reader (the Desk follows it): in the session, a price older than
        the quote age, or any price not live while the last positions sync is older than it (the staleness ceiling).
        After the close the label is the closed session, the last price and its time, never live or stale."""
        from trades.personal_config import market_open, session_day
        tick = self.live_tick(pos.get("instrument_token"), now)
        why = None
        if tick is not None:
            ltp, at, source = tick.ltp, tick.at, WS_SOURCE
        else:
            at = _parse(pos.get("price_at")) or self._quote_at
            ltp, source = pos.get("ltp"), pos.get("price_source") or REST_SOURCE
            if source in TICK_SOURCES:   # the last tick the tracker kept; the stream has none fresher
                tok, feed = _int(pos.get("instrument_token")), self.feed
                why = ("live stream not running" if feed is None else _down_words(feed) if not feed.connected()
                       else "contract not held on the stream" if tok is None or not self._held(tok)
                       else "tick not from today's session" if at is None or not self._in_session_today(at, now)
                       else None)
                source = WS_OLD_SOURCE if why else WS_LAST_SOURCE
        age = round(max(0.0, (now - at).total_seconds()), 1) if at else None
        when = at.astimezone(IST).strftime("%H:%M:%S") if at else "time unknown"
        open_, market = market_open(now, self.cfg)
        limit = self.cfg.quote_max_age_seconds
        sync = getattr(self, "_quote_at", None)
        sync_old = sync is None or (now - sync).total_seconds() > limit
        too_old = age is None or age > limit
        stale = bool(open_ and source != WS_SOURCE and (sync_old or (source != WS_LAST_SOURCE and too_old)))
        # T-2890 (live 5 Nov 09:15:00 BANKNIFTY 55700 CE: the premium 848.4 was the previous session's): in the session a
        # premium that is no trade of today (the one test, _premium_today: a tick's own last trade time before
        # the open, or a REST last_price equal to Kite's previous close) is stale for every reader, so the ideas
        # service's early-exit warnings (monitor quote_stale) never judge it either
        traded = tick.traded.isoformat() if tick is not None and tick.traded is not None else (
            None if tick is not None else pos.get("price_traded_at"))
        if open_ and not stale:
            stale = not self._premium_today({**pos, "ltp": ltp, "price_source": source, "price_traded_at": traded},
                                            now)
        if not open_ and market in ("OUTSIDE_SESSION_HOURS", "MARKET_CLOSED_TODAY"):
            word = "market closed"
            # T-2158: overnight the open leg keeps its P&L at the last price, labelled with the session it closed
            # (shared.session via session_day: 00:20 / 06:30 IST -> the previous session, never the calendar date).
            # Owner 5 Nov 03:08: the time said is what it is: a stream tick's own trade time ("traded 15:29"), but a
            # REST snapshot's time is when MarketMind READ it ("read 02:56"), never the time the contract last traded
            label = closed_price_label(session_day(now, self.cfg), at, source)
        else:
            word = "live" if source == WS_SOURCE else "last trade" if source == WS_LAST_SOURCE else "delayed"
            label = ("live · Kite stream" if source == WS_SOURCE else
                     f"last trade {when} · Kite stream (no trade since)" if source == WS_LAST_SOURCE else
                     f"delayed · last Kite stream tick {when} ({why})" if source == WS_OLD_SOURCE else
                     f"delayed · Kite positions snapshot read {when}")
        return {"ltp": ltp, "price_at": at.isoformat() if at else None, "source": source, "age_seconds": age,
                "delayed": source != WS_SOURCE, "stale": stale, "label": label, "state": word}

    def live_prices(self, now: datetime | None = None) -> dict:
        """Open positions' price, its source and age, P&L at that price, and the alert sequence (a new number means a
        new alert: the desk refreshes its alert list at once). One small read; no Kite call."""
        self.initialize()
        now = now or datetime.now(UTC)
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
            seq = conn.execute("SELECT MAX(rowid) FROM personal_events").fetchone()[0] or 0
        items = []
        for pos in stored.values():
            price = self.position_price(pos, now)
            ltp = price["ltp"]
            un = self._unrealised(pos, ltp) if ltp is not None else None
            items.append({"id": pos["id"], "instrument_token": pos.get("instrument_token"),
                          "tradingsymbol": pos.get("tradingsymbol"), "exchange": pos.get("exchange"), "ltp": ltp,
                          "price_at": price["price_at"], "source": price["source"], "age_seconds": price["age_seconds"],
                          "delayed": price["delayed"], "stale": price["stale"], "price_label": price["label"],
                          "price_state": price["state"],
                          "unrealised": un, "pnl": un,
                          "leg_pnl": None if un is None or pos.get("realised") is None
                          else round(pos["realised"] + un, 2)})
        return {"as_of": now.isoformat(), "items": items, "alert_seq": seq, "quote": self.quote_state(now),
                "label": "Live prices of your open positions — decision support only, no orders placed"}


def _down_words(feed: TickFeed) -> str:
    """Why a feed is not connected, in the reader's words (T-3305: off market the collector rests, it is not down)."""
    return RESTING_REASON if feed.state.get("stream") == "resting" else "live stream down"


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
