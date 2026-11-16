"""Event-driven account reads (T-1556, owner 24 Oct 2026): when the Tracker reads the owner's Kite account.

Today (mode ``poll``, the default) every Tracker pass reads positions, GTTs and the trade journal through the server,
one pass every 3 s in session: most of the server's ~18,000 Kite account reads a day (docs/architecture/
market-data-calls.md). In mode ``events`` a Kite order update (the WebSocket order postback, passed through by
live-signals) starts a read at once, and between updates the routine reads drop to reconcile intervals
(config/tracker.yaml). This module only DECIDES which reads are due; the reads themselves stay in
``PersonalTracker.sync_once`` and go through the server and its shared kite_limiter as before.

Safety (alerts drive stops; nothing here relaxes T-1514):
* the stop / target / trail check still runs every pass on the open positions' fresh live ticks (``local_pass``), the
  same price the REST pass used (a fresh tick always overrode the REST last_price);
* any open position without a fresh live tick -> positions are read every pass, exactly as today;
* the update stream unhealthy (not connected, Kite socket down, or silent beyond ``stream_silence_seconds``), a failed
  positions read, or a positions change no update announced -> every read every pass (today's cadence);
* an update or a recovery -> every read every pass for ``burst_seconds`` (Kite's positions and trades may trail the
  postback by a moment; partial fills come as several updates).

Consumed contract (live-signals passthrough, T-1552 item 5, docs/architecture/market-data-owner.md section 7):
``GET {SIGNAL_ENGINE_URL}/orders/stream?after=<seq>&heartbeat_s=N`` server-sent events, one ``data:`` JSON per batch
and per heartbeat: ``{"seq": int, "first_seq": int, "missed": bool, "updates": [{"seq", "received_at", "order":
{...}}], "ws": {"connected": bool, "state": str, ...}}``. The reader keeps the last ``seq`` it handled and reconnects
``after=`` it; ``missed`` (the engine's ring dropped updates) or an engine restart (``seq`` below the cursor) counts as
an update with a fill (read everything). Only ``status``, ``filled_quantity`` and ``order_id`` are read (to tell a fill
from a placement); nothing of an update is stored or logged. Read-only: no order API anywhere.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

log = logging.getLogger(__name__)

MODES = ("poll", "events")
POSITIONS, GTTS, FILLS = "positions", "gtts", "fills"
ALL_READS = frozenset((POSITIONS, GTTS, FILLS))
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"

# T-3600 (owner log 14 Nov 2026: after a WSL restart trades started before broker / the collector; a refused positions
# read waited 900 s and the tick stream backed off to 300 s, so positions and prices were 5-15 min late once the peer
# was up). A refused connection (the peer's port is not listening yet: it is starting) is retried along these waits
# (seconds; the last repeats), never slower than the normal back-off. Nothing reaches Kite while the peer refuses, so a
# fast retry costs one local connect attempt. A load control, not a market number.
PEER_STARTING_BACKOFF_S = (2.0, 5.0, 10.0, 20.0, 30.0)
PEER_STARTING_REASON = "peer starting (connection refused)"


def peer_refused(exc: BaseException | None) -> bool:
    """True when ``exc`` is a refused or timed-out connect to a local MarketMind peer (it is starting or down), not an
    answer from it (an HTTP error, a logged-out Kite)."""
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


class PeerNotReady(RuntimeError):
    """A 503 from the broker that is not a Kite-login answer (no ``X-MarketMind-Unavailable: kite-login``): the broker
    answers, but its positions read is not ready yet (16 Nov 2026 06:35 IST, right after a start-up)."""


def peer_starting(exc: BaseException | None, first_read_pending: bool, tries: int) -> bool:
    """T-3600 root cause (16 Nov 2026: trades started at 06:35 IST, the broker's /kite/positions answered 503, which is
    a RuntimeError, not a refused connect, so the next try waited the off-hours 900 s): the start-up fast lane
    (``peer_starting_wait``) also covers a not-ready 503 before this process's first good read, for at most
    len(PEER_STARTING_BACKOFF_S) tries in a row (about a minute; that read may reach Kite), then the normal wait. A
    refused connect stays in the lane at any time (nothing reaches Kite); a Kite-login answer never enters it."""
    if peer_refused(exc):
        return True
    return first_read_pending and isinstance(exc, PeerNotReady) and tries < len(PEER_STARTING_BACKOFF_S)


def peer_starting_wait(refused_in_a_row: int) -> float:
    """The wait before the next try after ``refused_in_a_row`` (>= 1) refused connects in a row."""
    steps = PEER_STARTING_BACKOFF_S
    return steps[min(max(refused_in_a_row, 1), len(steps)) - 1]


@dataclass(frozen=True)
class AccountReadsConfig:
    mode: str = "poll"
    positions_reconcile_seconds: float = 20.0
    gtts_reconcile_seconds: float = 60.0
    trades_reconcile_seconds: float = 300.0
    burst_seconds: float = 15.0
    stream_silence_seconds: float = 15.0
    stream_heartbeat_seconds: float = 5.0
    stream_path: str = "/orders/stream"
    source: str = "default"

    @property
    def events(self) -> bool:
        return self.mode == "events"


QUOTE_AGE_ENV = "PERSONAL_QUOTE_MAX_AGE_SECONDS"
QUOTE_AGE_KEY = "personal_quote_max_age_seconds"


def personal_quote_max_age_seconds(path: Path | None = None) -> float:
    """T-1930: the oldest quote a personal price alert acts on, from its one source: config/tracker.yaml
    `tracker.personal_quote_max_age_seconds` (registry alerts.personal_quote_age), which the environment
    PERSONAL_QUOTE_MAX_AGE_SECONDS overrides on one machine. Before, the code held its own 30 s default while the
    registry said 180 s. There is no default here: a missing or invalid file value raises (fail closed, no price alert
    on a guessed age); an invalid environment value is ignored with a warning."""
    env = (os.getenv(QUOTE_AGE_ENV) or "").strip()
    if env:
        try:
            value = float(env)
            if value > 0:
                return value
        except ValueError:
            pass
        log.warning("tracker_quote_age_env_invalid name=%s using=config/tracker.yaml", QUOTE_AGE_ENV)
    from config_cache import load_yaml
    raw = ((load_yaml(path or CONFIG_PATH) or {}).get("tracker")) or {}
    value = float(raw[QUOTE_AGE_KEY])
    if value <= 0:
        raise ValueError(f"config/tracker.yaml tracker.{QUOTE_AGE_KEY} must be above 0, got {value}")
    return value


def load_config(path: Path | None = None, quote_max_age_seconds: float | None = None) -> AccountReadsConfig:
    """config/tracker.yaml `tracker` block; TRACKER_ACCOUNT_READS overrides the mode. Anything unreadable or unknown is
    mode poll (today's design): a broken file can only make the Tracker read MORE, never less."""
    raw: dict[str, Any] = {}
    source = "default"
    try:
        from config_cache import load_yaml
        raw = ((load_yaml(path or CONFIG_PATH) or {}).get("tracker")) or {}
        source = "config/tracker.yaml"
    except Exception as exc:   # noqa: BLE001 - fail to poll mode, said once
        log.warning("tracker_account_reads_config_unreadable error=%s mode=poll", type(exc).__name__)
    mode = str(raw.get("account_reads") or "poll").strip().lower()
    env = os.getenv("TRACKER_ACCOUNT_READS", "").strip().lower()
    if env:
        mode, source = env, "env TRACKER_ACCOUNT_READS"
    if mode not in MODES:
        log.warning("tracker_account_reads_mode_unknown mode=%s using=poll", mode)
        mode = "poll"
    ev = raw.get("events") if isinstance(raw.get("events"), dict) else {}
    base = AccountReadsConfig()

    def num(key: str) -> float:
        try:
            value = float(ev.get(key, getattr(base, key)))
        except (TypeError, ValueError):
            return getattr(base, key)
        return value if value > 0 else getattr(base, key)
    # the positions snapshot must never age into STALE (quote age limit) between two reconcile reads
    if quote_max_age_seconds is None:
        quote_max_age_seconds = personal_quote_max_age_seconds()
    positions = min(num("positions_reconcile_seconds"), quote_max_age_seconds * 2 / 3)
    return AccountReadsConfig(mode=mode, positions_reconcile_seconds=positions,
                              gtts_reconcile_seconds=num("gtts_reconcile_seconds"),
                              trades_reconcile_seconds=num("trades_reconcile_seconds"),
                              burst_seconds=num("burst_seconds"), stream_silence_seconds=num("stream_silence_seconds"),
                              stream_heartbeat_seconds=num("stream_heartbeat_seconds"),
                              stream_path=str(ev.get("stream_path") or base.stream_path), source=source)


async def sleep_or_wake(wake: asyncio.Event, seconds: float) -> bool:
    """``asyncio.sleep(seconds)``, cut short when ``wake`` is set; True when woken (the event is then cleared)."""
    sleeper = asyncio.ensure_future(asyncio.sleep(seconds))
    waiter = asyncio.ensure_future(wake.wait())
    try:
        done, _ = await asyncio.wait({sleeper, waiter}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sleeper, waiter):
            if not task.done():
                task.cancel()
    if sleeper in done and waiter not in done:
        sleeper.result()   # a cancelled or failed sleep propagates, like a plain asyncio.sleep
        return False
    wake.clear()
    return True


def _int(value: Any) -> int | None:
    try:
        return None if isinstance(value, bool) else int(value)
    except (TypeError, ValueError):
        return None


class OrderUpdateFeed:
    """One SSE reader of the live-signals order-update passthrough. Health = connected, the Kite socket up per the
    last message, and a message (update or heartbeat) within ``silence_s``. ``clock`` is monotonic seconds."""

    def __init__(self, base: str, cfg: AccountReadsConfig, transport: httpx.AsyncBaseTransport | None = None,
                 clock: Callable[[], float] = time.monotonic, retry_s: float = 2.0,
                 rested: Callable[[], bool] | None = None):
        self.base, self.cfg, self.transport, self.clock, self.retry_s = base.rstrip("/"), cfg, transport, clock, retry_s
        # T-3520: True while the collector rests for the night (shared.collector_state): no stream is opened, no
        # failure is logged; the state says "resting" and the schedule reads at today's cadence (healthy() is False)
        self.rested = rested or (lambda: False)
        self.resting = False
        self.connected = False
        self.ws_connected = False
        self.last_message: float | None = None
        self.updates = 0
        self.fills = 0
        self.error: str | None = None
        self._filled: dict[str, float] = {}   # order id -> filled quantity seen (memory only, never logged)
        self.cursor: int | None = None        # the last update seq handled (reconnects ask after= it)
        self._stopping = False

    def healthy(self, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        return (self.connected and self.ws_connected and self.last_message is not None
                and now - self.last_message <= self.cfg.stream_silence_seconds)

    def state(self, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        return {"healthy": self.healthy(now), "connected": self.connected, "kite_socket": self.ws_connected,
                "silent_seconds": None if self.last_message is None else round(now - self.last_message, 1),
                "updates": self.updates, "fills": self.fills, "error": self.error,
                "state": "resting" if self.resting else ("connected" if self.connected else "down")}

    def apply(self, payload: dict) -> list[dict]:
        """One message -> the new order updates it carries, each tagged ``fill`` (True when it filled quantity). A
        ``missed`` ring or an engine restart is one synthetic fill update (the positions read is the authority)."""
        self.connected, self.last_message, self.error = True, self.clock(), None
        ws = payload.get("ws") if isinstance(payload.get("ws"), dict) else {}
        self.ws_connected = bool(ws.get("connected"))
        out = []
        head = _int(payload.get("seq"))
        if head is not None and self.cursor is not None and head < self.cursor:   # the engine restarted: seq from 1
            self.cursor = 0
            out.append({"fill": True, "status": "ENGINE_RESTARTED"})
        if payload.get("missed"):
            out.append({"fill": True, "status": "MISSED"})
        for item in payload.get("updates") or []:
            seq = _int(item.get("seq")) if isinstance(item, dict) else None
            order = item.get("order") if isinstance(item, dict) else None
            if seq is None or not isinstance(order, dict) or (self.cursor is not None and seq <= self.cursor):
                continue
            self.cursor = seq
            oid = str(order.get("order_id") or "")
            try:
                filled = float(order.get("filled_quantity") or 0)
            except (TypeError, ValueError):
                filled = 0.0
            before = self._filled.get(oid, 0.0)
            fill = filled > before or str(order.get("status") or "").upper() == "COMPLETE"
            if oid:
                self._filled[oid] = max(before, filled)
            self.updates += 1
            self.fills += 1 if fill else 0
            out.append({"fill": fill, "status": str(order.get("status") or "").upper()})
        if head is not None and (self.cursor is None or head > self.cursor) and not payload.get("updates"):
            self.cursor = head   # first heartbeat: start after what the engine already holds
        return out

    def mark_down(self, error: str) -> None:
        self.connected, self.ws_connected, self.error = False, False, error

    async def _read(self, on_updates: Callable[[list[dict]], Awaitable[None]]) -> None:
        params = {"heartbeat_s": self.cfg.stream_heartbeat_seconds, "after": self.cursor or 0}
        timeout = httpx.Timeout(connect=5.0, read=max(10.0, 3 * self.cfg.stream_heartbeat_seconds), write=5.0, pool=5.0)
        async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            async with client.stream("GET", self.base + self.cfg.stream_path, params=params) as response:
                if response.status_code != 200:
                    raise RuntimeError(f"order update stream HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        payload = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if isinstance(payload, dict):
                        await on_updates(self.apply(payload))
        raise RuntimeError("order update stream ended")

    async def run(self, on_updates: Callable[[list[dict]], Awaitable[None]],
                  on_down: Callable[[], None] = lambda: None) -> None:
        while not self._stopping:
            if self.rested():   # T-3520: the collector rests: nothing asked, nothing logged, re-checked every retry_s
                if not self.resting:
                    self.connected, self.ws_connected, self.error, self.resting = False, False, None, True
                    on_down()
                await asyncio.sleep(self.retry_s)
                continue
            self.resting = False
            try:
                await self._read(on_updates)
            except asyncio.CancelledError:
                raise
            except Exception as exc:   # noqa: BLE001 - a dead stream means poll cadence, then retry
                if self.connected:
                    log.warning("tracker_order_updates_down error=%s reads=today_cadence", type(exc).__name__)
                self.mark_down(type(exc).__name__)
                on_down()
            await asyncio.sleep(self.retry_s)

    def stop(self) -> None:
        self._stopping = True


class AccountReadSchedule:
    """Which account reads are due on this pass. Pure: a monotonic clock and the facts the Tracker passes in."""

    def __init__(self, cfg: AccountReadsConfig, clock: Callable[[], float] = time.monotonic):
        self.cfg, self.clock = cfg, clock
        self.last: dict[str, float | None] = {POSITIONS: None, GTTS: None, FILLS: None}
        self.burst_until = 0.0
        self.fills_until = 0.0       # the trade journal is read in a burst only after a fill (or a positions change)
        self.failed = False          # last positions read failed: today's cadence until one succeeds
        self.fills_known = True      # last trade-journal read gave usable fills
        self._was_healthy = False
        self.reason = "poll mode"
        self.counts = {POSITIONS: 0, GTTS: 0, FILLS: 0}

    def note_event(self, fill: bool, why: str = "order update") -> None:
        """An order update (or a change no update announced): read everything now and for burst_seconds."""
        until = self.clock() + self.cfg.burst_seconds
        self.burst_until = max(self.burst_until, until)
        if fill:
            self.fills_until = max(self.fills_until, until)
        self.reason = why

    def due(self, stream_healthy: bool, prices_need_rest: bool, requested: bool = False) -> frozenset[str]:
        now = self.clock()
        if not self.cfg.events:
            self.reason = "poll mode"
            return ALL_READS
        if stream_healthy and not self._was_healthy:   # (re)connected: updates may have been missed while it was down
            self.note_event(True, "order update stream (re)connected")
        self._was_healthy = stream_healthy
        if not stream_healthy:
            self.reason = "order update stream unhealthy: today's cadence"
            return ALL_READS
        if self.failed or requested:
            self.reason = "last positions read failed" if self.failed else "read requested"
            return ALL_READS
        if now < self.burst_until:   # today's cadence after an update; trades only after a fill (owner 24 Oct)
            self.reason = "after an order update"
            return ALL_READS if now < self.fills_until or not self.fills_known else frozenset((POSITIONS, GTTS))
        due = set()
        if prices_need_rest or self._elapsed(POSITIONS, now) >= self.cfg.positions_reconcile_seconds:
            due.add(POSITIONS)
        if self._elapsed(GTTS, now) >= self.cfg.gtts_reconcile_seconds:
            due.add(GTTS)
        if not self.fills_known or self._elapsed(FILLS, now) >= self.cfg.trades_reconcile_seconds:
            due.add(FILLS)
        if due:
            due.add(POSITIONS)   # a pass is driven by a positions read (GTTs / fills attach to its rows)
        self.reason = ("an open position has no fresh live tick" if prices_need_rest else
                       "reconcile" if due else "stream healthy: live-tick checks only")
        return frozenset(due)

    def _elapsed(self, kind: str, now: float) -> float:
        last = self.last[kind]
        return float("inf") if last is None else now - last

    def note_read(self, kind: str, ok: bool) -> None:
        self.counts[kind] += 1
        if kind == POSITIONS:
            self.failed = not ok
        if kind == FILLS:
            self.fills_known = ok
        if ok:
            self.last[kind] = self.clock()

    def state(self) -> dict:
        now = self.clock()
        return {"mode": self.cfg.mode, "source": self.cfg.source, "reason": self.reason,
                "burst_seconds_left": round(max(0.0, self.burst_until - now), 1),
                "reads": dict(self.counts),
                "intervals": {"positions": self.cfg.positions_reconcile_seconds, "gtts": self.cfg.gtts_reconcile_seconds,
                              "trades": self.cfg.trades_reconcile_seconds}}
