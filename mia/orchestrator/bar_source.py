"""The Orchestrator's ONE intraday bar path (T-1176, docs/ARCHITECTURE.md section 2 "one candle owner").

Order, per (instrument token, interval, window):

1. The signal engine's completed 1-minute bars (``GET {SIGNAL_ENGINE_URL}/bars/{token}``), for a token the engine holds
   on its one Kite WebSocket, resampled here to 5m / 15m. Only when the engine's series is gap-free from the start of
   the window (``covers_from``) and is current (``complete_through`` no more than one bar + ENGINE_MAX_LAG behind the
   window end). No Kite call, no history-limiter slot.
2. Otherwise the insight_data history endpoint (``orchestrator.candles.fetch_zerodha_candles``; insight_data is the
   one Kite REST history gateway, with its completed-candle cache and single flight, T-1173). The caller passes it in
   as ``history`` so its own rate limiter, credentials and typed failures (PermissionError, KiteHistoryError) stay
   exactly as they were.

Anything the engine says that is missing, malformed, stale or partial is NOT an answer: the read falls through to
the history endpoint (fail closed onto the authoritative source, never onto a guess). Day bars always come from the
history endpoint.

Engine contract (the engine owner adds the route; until it exists every read falls through after one 404):
    GET /bars/{token}?since=<ISO-8601 UTC>
    200 {"token": int, "tf": "1m", "covers_from": ISO | null, "complete_through": ISO,
         "bars": [{"ts_open": ISO, "o": float, "h": float, "l": float, "c": float, "v": number}, ...]}
        covers_from      the first minute from which the engine's 1m series has no gap (WebSocket outages move it on)
        complete_through every 1m bar that opens before this instant is CLOSED and final
    404 {"error": "UNKNOWN_TOKEN"}  the engine does not hold that token

Option contracts (T-1552 stage 3, docs/architecture/market-data-owner.md section 2): the switch
``ideas.option_bars_source`` (config/ideas.yaml) decides where an option contract's intraday bars come from.
``kite_history`` (the default, the behaviour before stage 3): the history endpoint only, the engine is never asked.
``stream``: the engine's bars of the LEASED contract first (``GET /bars/{token}?leased=true``), under exactly the rules
above; any window the engine cannot prove complete and current (lease not started, back-fill pending, a gap, a missing
or stale bar) falls through to the history endpoint for the whole window. The switch to ``stream`` is made only after a
replay of a recorded day with option tick tapes gives identical ideas / entries / exits
(replay_lab/tools/stage3_compare.py; owner rule).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from orchestrator.candles import IST, UTC, Candle
from orchestrator import clock as clk

_log = logging.getLogger(__name__)

ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
ENABLED_ENV = "ORCHESTRATOR_ENGINE_BARS"        # "false" turns step 1 off (unit tests; an engine incident)
ENGINE_TIMEOUT_S = 2.0
ENDPOINT_BACKOFF_S = 300.0      # engine down, route missing or unreadable: ask it again after this
UNKNOWN_TOKEN_BACKOFF_S = 900.0  # the engine does not hold this token: do not ask per pass
ENGINE_MAX_LAG = timedelta(seconds=30)   # UNCALIBRATED: engine flush grace (2 s) plus loop jitter, with margin
RESAMPLE_MINUTES = {"1m": 1, "5m": 5, "15m": 15}
LEASED_UNKNOWN_BACKOFF_S = 60.0  # a contract not (yet) leased: ask again soon (a lease starts within a pass)
KITE_HISTORY, STREAM = "kite_history", "stream"
OPTION_BARS_SOURCES = (KITE_HISTORY, STREAM)


def option_bars_source(params: dict | None) -> str:
    """``ideas.option_bars_source`` from the ideas params; anything unknown is the safe default (kite_history)."""
    value = str((params or {}).get("option_bars_source") or KITE_HISTORY).strip().lower()
    if value not in OPTION_BARS_SOURCES:
        _log.warning("option_bars_source_invalid value=%s using=%s", value[:40], KITE_HISTORY)
        return KITE_HISTORY
    return value

History = Callable[[int, str, datetime, datetime], Awaitable[list[Candle]]]


# ----------------------------------------------------------------------------- resampler (the one 1m -> 5m/15m)

def bucket_open(ts: datetime, minutes: int) -> datetime:
    """Open (UTC) of the 09:15-IST-anchored ``minutes`` bucket holding ``ts`` (Kite's intraday anchor).

    Both continuous-session lengths in config/session_schedule.yaml (09:15-15:30 = 375 min before 3 Aug 2026,
    09:15-15:15 = 360 min since) are whole multiples of 5 and 15, so no bucket is clipped at the close."""
    local = ts.astimezone(IST)
    anchor = local.replace(hour=9, minute=15, second=0, microsecond=0)
    step = timedelta(minutes=minutes)
    return (anchor + step * ((local - anchor) // step)).astimezone(UTC)


def resample(bars_1m: list[Candle], interval: str, through: datetime) -> list[Candle]:
    """Closed 1m candles -> closed ``interval`` candles whose bucket ends at or before ``through``.

    Like Kite, a bucket is built from the minutes that traded (a minute without trades has no 1m bar); a bucket that
    can still receive a minute (its end is after ``through``) is never returned."""
    minutes = RESAMPLE_MINUTES[interval]
    ordered = sorted((b for b in bars_1m if b.is_closed), key=lambda b: b.open_time)
    if minutes == 1:
        return [b for b in ordered if b.close_time <= through]
    step = timedelta(minutes=minutes)
    out: list[Candle] = []
    group: list[Candle] = []
    start: datetime | None = None

    def finish() -> None:
        if group and start is not None and start + step <= through:
            out.append(Candle(open_time=start, close_time=start + step, open=group[0].open,
                              high=max(b.high for b in group), low=min(b.low for b in group), close=group[-1].close,
                              volume=sum(b.volume for b in group), is_closed=True, interval=interval))

    for bar in ordered:
        bucket = bucket_open(bar.open_time, minutes)
        if bucket != start:
            finish()
            group, start = [], bucket
        group.append(bar)
    finish()
    return out


# ----------------------------------------------------------------------------- the engine's 1m bars

def _ts(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None   # a naive stamp is ambiguous: not an answer


def parse_engine_bars(payload) -> tuple[list[Candle], datetime | None, datetime] | None:
    """(closed 1m candles, covers_from, complete_through) from a /bars body; None when anything is malformed."""
    if not isinstance(payload, dict) or payload.get("tf") != "1m" or not isinstance(payload.get("bars"), list):
        return None
    through = _ts(payload.get("complete_through"))
    covers = _ts(payload.get("covers_from")) if payload.get("covers_from") is not None else None
    if through is None:
        return None
    out: list[Candle] = []
    for row in payload["bars"]:
        if not isinstance(row, dict):
            return None
        opened = _ts(row.get("ts_open"))
        try:
            o, h, l, c, v = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), int(float(row["v"])))
        except (KeyError, TypeError, ValueError):
            return None
        if opened is None or not (l <= min(o, c) and h >= max(o, c)) or l <= 0 or v < 0:
            return None
        close = opened + timedelta(minutes=1)
        if close > through:
            continue                                  # not final yet by the engine's own watermark
        out.append(Candle(opened, close, o, h, l, c, v, True, "1m"))
    return out, covers, through


class EngineBars:
    """Reads the signal engine's completed 1m bars. Holds only back-off state; the HTTP client is the caller's."""

    def __init__(self, base: str | None = None, clock: Callable[[], float] = clk.monotonic) -> None:
        self._base = base
        self._clock = clock
        self._down_until = 0.0
        self._unknown: dict[int, float] = {}
        self.counters = {"engine_reads": 0, "engine_served": 0, "engine_unavailable": 0, "history_reads": 0,
                         "option_engine_reads": 0, "option_engine_served": 0, "option_history_reads": 0}

    def base(self) -> str:
        if self._base:
            return self._base.rstrip("/")
        from orchestrator.loopback_url import require_loopback
        return require_loopback(os.getenv(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    def _back_off(self, seconds: float, why: str) -> None:
        self._down_until = self._clock() + seconds
        self.counters["engine_unavailable"] += 1
        _log.info("engine_bars_unavailable reason=%s retry_s=%.0f", why, seconds)

    async def minute_bars(self, client, token: int, since: datetime, leased: bool = False):
        """(1m candles from ``since``, covers_from, complete_through) or None when the engine cannot answer.
        ``leased`` (T-1552): also a leased option contract's series (``?leased=true``)."""
        now = self._clock()
        if client is None or now < self._down_until or self._unknown.get(token, 0.0) > now:
            return None
        self.counters["engine_reads"] += 1
        params = {"since": since.astimezone(UTC).isoformat()}
        if leased:
            params["leased"] = "true"
        try:
            response = await client.get(f"{self.base()}/bars/{int(token)}", params=params, timeout=ENGINE_TIMEOUT_S)
        except Exception as exc:   # noqa: BLE001 - any transport failure means "ask the history endpoint"
            self._back_off(ENDPOINT_BACKOFF_S, type(exc).__name__)
            return None
        status = getattr(response, "status_code", 0)
        body = None
        try:
            body = response.json()
        except Exception:   # noqa: BLE001 - an unreadable body is not an answer
            body = None
        if status == 404 and isinstance(body, dict) and body.get("error") == "UNKNOWN_TOKEN":
            self._unknown[token] = now + (LEASED_UNKNOWN_BACKOFF_S if leased else UNKNOWN_TOKEN_BACKOFF_S)
            return None
        if status != 200:
            self._back_off(ENDPOINT_BACKOFF_S, f"HTTP {status}")   # incl. a 404 for a route the engine lacks
            return None
        parsed = parse_engine_bars(body)
        if parsed is None:
            self._back_off(ENDPOINT_BACKOFF_S, "malformed")
            return None
        return parsed


_DEFAULT: list[EngineBars] = []


def default_engine() -> EngineBars | None:
    """The process-wide engine reader (shared back-off), or None when ORCHESTRATOR_ENGINE_BARS is off."""
    if os.getenv(ENABLED_ENV, "true").strip().lower() in ("0", "false", "no", "off"):
        return None
    if not _DEFAULT:
        _DEFAULT.append(EngineBars())
    return _DEFAULT[0]


# ----------------------------------------------------------------------------- the one read

async def _from_engine(engine: EngineBars, client, token: int, interval: str, start: datetime,
                       end: datetime, leased: bool = False) -> list[Candle] | None:
    minutes = RESAMPLE_MINUTES[interval]
    since = bucket_open(start, minutes)
    answer = await engine.minute_bars(client, token, since, leased=leased) if leased else \
        await engine.minute_bars(client, token, since)
    if answer is None:
        return None
    bars, covers_from, through = answer
    if covers_from is None or covers_from > since:
        return None                  # the engine's series does not reach back to the window: history answers
    if through < end - timedelta(minutes=minutes) - ENGINE_MAX_LAG:
        return None                  # the engine is behind (socket stalled, warm-up): history answers
    # T-1313: [start, end] selects bars by OPEN time, like the history API (a completed-window caller ends inside the
    # last closed bar); the engine's watermark alone decides which buckets are complete.
    out = [c for c in resample(bars, interval, through) if start <= c.open_time <= end]
    engine.counters["engine_served"] += 1
    return out


async def read_candles(token: int, interval: str, start: datetime, end: datetime, *, history: History,
                       engine: EngineBars | None = None, client=None, option_contract: bool = False,
                       option_source: str = KITE_HISTORY) -> list[Candle]:
    """Candles of ``token`` for [start, end]: engine 1m bars (resampled) when the engine can answer the whole window,
    else ``history`` (the insight_data endpoint; its typed failures propagate unchanged). Engine candles are always
    closed; history candles keep their ``is_closed`` flag (the trailing one can still be forming).
    T-1552: an ``option_contract`` reads the engine only with ``option_source`` = stream (its leased series);
    with kite_history (the default) it is the history endpoint alone, exactly the behaviour before stage 3."""
    if option_contract:
        if engine is not None and option_source == STREAM and interval in RESAMPLE_MINUTES:
            engine.counters["option_engine_reads"] += 1
            served = await _from_engine(engine, client, token, interval, start, end, leased=True)
            if served is not None:
                engine.counters["option_engine_served"] += 1
                return served
        if engine is not None:
            engine.counters["option_history_reads"] += 1
        return await history(token, interval, start, end)
    if engine is not None and interval in RESAMPLE_MINUTES:
        served = await _from_engine(engine, client, token, interval, start, end)
        if served is not None:
            return served
    if engine is not None:
        engine.counters["history_reads"] += 1
    return await history(token, interval, start, end)
