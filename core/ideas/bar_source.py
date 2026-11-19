"""The Orchestrator's ONE intraday bar path (T-1176, docs/ARCHITECTURE.md section 2 "one candle owner").

Switch (owner 24 Oct 2026: a big optimisation stays behind a default-off switch until proven on a live session):
``ORCHESTRATOR_UNDERLYING_BARS`` (settings registry ``data.underlying_bars_source``) decides where an underlying's
(index / equity, not an option contract) intraday bars come from:
``kite_history`` (the default): the market_data history endpoint only (step 2 below), the engine is never asked.
``measure``: exactly as ``kite_history`` for the caller, plus a shadow read of the engine's bars for the same window
(no Kite call) compared bar by bar with the history answer; ``BarMeter`` keeps per-caller history calls per IST hour,
how many of them the engine could have answered and the comparison (``EngineBars.report()``; one log line per caller
and hour: ``bar_source_hour``). ``engine``: steps 1 then 2.

Order with the switch on (``engine``), per (instrument token, interval, window):

1. The signal engine's completed 1-minute bars (``GET {SIGNAL_ENGINE_URL}/bars/{token}``), for a token the engine holds
   on its one Kite WebSocket, resampled here to 5m / 15m. Only when the engine's series is gap-free from the start of
   the window (``covers_from``) and is current (``complete_through`` no more than one bar + ENGINE_MAX_LAG behind the
   window end). No Kite call, no history-limiter slot.
2. Otherwise the market_data history endpoint (``ideas.candles.fetch_zerodha_candles``; market_data is the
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
``measure`` (T-2028, the shadow step before ``stream``): exactly ``kite_history`` for the caller, plus a shadow read of
the engine's bars of the LEASED contract for the same window, compared bar by bar with the history answer (open / high /
low / close within one option tick, volume counted apart) in ``EngineBars.option_meter``; changes no idea.
``stream``: the engine's bars of the LEASED contract (``GET /bars/{token}?leased=true``) for every bucket the engine
proves complete (from ``covers_from`` through ``complete_through``); T-2430: only the minutes it cannot prove (before
``covers_from``: lease just started, back-fill pending, a healed gap; after ``complete_through`` beyond the lag: the
engine is behind) come from ONE history read of just that span, and every returned bar is labelled
(``Candle.source``: ``stream`` / ``history_fallback``). The engine unable to answer at all (unknown token, gap open,
down) is one history read of the window, every bar ``history_fallback``. In ``measure`` the comparison covers the same
minutes stream mode would serve from the engine (a partly covered window too), and ``BarMeter.shares`` reports the
share of bars within one tick and the share missing on either side (the after-close report's rule,
backtest/tools/option_bar_shadow.py). The switch to ``stream`` is made only after that proof (owner rule).

T-3024 (live 6 Nov 09:30, ~19.5k requests a day on the shared 2.5/s Kite history budget, the owner's charts queueing
behind them): a window that reaches from a closed session into today no longer costs a Kite call when the engine proves
today from the first bucket: the closed sessions come from ONE history read that ends on the previous session's last bar
(market-data holds those days, so no Kite call; ``history_closed_days``, never ``history_reads``) and today's bars from
the engine (``engine_split``). Before this such a read asked market-data for today too, which is always a Kite call.
Time of day: shared.session only. The same bars: closed bars from the same source as before, today's as every incremental
read in engine mode. Today's bars of a token the engine does not hold can only come from Kite.
Live 6 Nov 09:45:13: ONE dropped keep-alive connection (RemoteProtocolError) sent every stock's and index's bars of the
next 300 s to Kite, on-stream or not (2 reads/s, 3 s queue waits for the owner's charts). A dropped connection is now asked
once more at once (a GET), and a transport failure backs off 5 s, rising to the old 300 s while it goes on.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime, timedelta

import httpx

import shared.session
from shared import collector_state
from ideas import candles as _candles
from ideas.candles import IST, NO_TRADED_VOLUME, UTC, Candle
from ideas import clock as clk
from ideas.data_integrity import OPTION_TICK
from ideas.ideas.index_targets import index_tokens
from shared.contracts import engine_bars
from shared.contracts.engine_bars import ENGINE_MAX_LAG, ONE_MINUTE, closed_days_end, parse_bars_body
from shared.contracts.kite_history import known_grid_open

_log = logging.getLogger(__name__)

ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
ENABLED_ENV = "ORCHESTRATOR_ENGINE_BARS"        # "false": no engine read at all (unit tests, sandbox, an engine incident)
MODE_ENV = "ORCHESTRATOR_UNDERLYING_BARS"       # T-1176 switch: kite_history (default) | measure | engine
ENGINE_TIMEOUT_S = 2.0
ENDPOINT_BACKOFF_S = 300.0      # engine route missing or unreadable: ask it again after this
# T-3024: engine unreachable: ask again after this, by failures in a row (ends at the old 300 s for an engine really down,
# e.g. the night rest), so one failure costs seconds of Kite reads, not 5 minutes. A load control, UNCALIBRATED.
TRANSPORT_BACKOFF_S = (5.0, 20.0, 80.0, 300.0)
UNKNOWN_TOKEN_BACKOFF_S = 900.0  # the engine does not hold this token: do not ask per pass
RESAMPLE_MINUTES = {"1m": 1, "5m": 5, "15m": 15}
LEASED_UNKNOWN_BACKOFF_S = 60.0  # a contract not (yet) leased: ask again soon (a lease starts within a pass)
SCANNER_BACKOFF_S = 60.0         # T-2686: the collector's /scanner unreadable: the shortlist asks again after a minute
KITE_HISTORY, STREAM = "kite_history", "stream"
MEASURE, ENGINE = "measure", "engine"
OPTION_BARS_SOURCES = (KITE_HISTORY, MEASURE, STREAM)
SOURCE_STREAM, SOURCE_FALLBACK = "stream", "history_fallback"   # T-2430: an option bar's label in stream mode
UNDERLYING_BARS_MODES = (KITE_HISTORY, MEASURE, ENGINE)
METER_HOURS_KEPT = 24          # IST hours of per-caller call counts kept in memory
METER_SAMPLES_KEPT = 20        # last differing bars kept for the report
_invalid_modes_logged: set[str] = set()


def underlying_bars_mode() -> str:
    """The T-1176 switch from ORCHESTRATOR_UNDERLYING_BARS; unset or unknown is the safe default (kite_history)."""
    value = (os.getenv(MODE_ENV) or KITE_HISTORY).strip().lower()
    if value in UNDERLYING_BARS_MODES:
        return value
    if value not in _invalid_modes_logged:
        _invalid_modes_logged.add(value)
        _log.warning("underlying_bars_mode_invalid value=%s using=%s", value[:40], KITE_HISTORY)
    return KITE_HISTORY


def option_bars_source(params: dict | None) -> str:
    """``ideas.option_bars_source`` from the ideas params; anything unknown is the safe default (kite_history)."""
    value = str((params or {}).get("option_bars_source") or KITE_HISTORY).strip().lower()
    if value not in OPTION_BARS_SOURCES:
        _log.warning("option_bars_source_invalid value=%s using=%s", value[:40], KITE_HISTORY)
        return KITE_HISTORY
    return value

def shadow_threshold() -> dict | None:
    """T-2527: config/ideas.yaml ``option_bar_shadow`` (the after-close option_bar_shadow report's thresholds); None
    when the block cannot be read (the live verdict then says so, never a guessed threshold)."""
    import yaml
    from config_cache import load_yaml
    from shared.contracts.ideas_params import DEFAULT_PATH
    try:
        block = (load_yaml(DEFAULT_PATH) or {}).get("option_bar_shadow")
    except (OSError, ValueError, yaml.YAMLError):
        return None
    need = ("min_within_share_pct", "max_missing_share_pct")
    return dict(block) if isinstance(block, dict) and all(isinstance(block.get(k), (int, float)) for k in need) else None


def shadow_verdict(within_pct: float | None, missing_pct: float | None, cfg: dict) -> str:
    """T-2527: the ONE option bar shadow rule (the after-close report and the live status): MATCH when at least
    ``min_within_share_pct`` % of the compared bars are within the tolerance and at most ``max_missing_share_pct`` % of
    the overlap minutes are missing on either side; NO_DATA when nothing was compared."""
    if within_pct is None:
        return "NO_DATA"
    return "MATCH" if within_pct >= cfg["min_within_share_pct"] and (missing_pct or 0.0) <= cfg["max_missing_share_pct"] \
        else "DIFFERENT"


History = Callable[[int, str, datetime, datetime], Awaitable[list[Candle]]]


def insight_history(client, *, strict: bool = True, before: Callable[[], Awaitable[None]] | None = None,
                    recheck: Callable[[bool], None] | None = None, caller: str | None = None,
                    close_reread: bool = False) -> History:
    """The Orchestrator's ONE client of the market_data history endpoint (T-1176): the only caller of
    ``ideas.candles.fetch_zerodha_candles`` outside tests (guard tests/ops/test_t1176_one_history_gateway.py).
    ``before`` runs ahead of every request (the ideas service's limiter slot and per-lane count). ``strict`` keeps the
    E-008 typed failures (KiteHistoryError); a rejected token always raises PermissionError. ``recheck`` (T-2638): the
    read is market_data's re-adjust check and the callable receives its ``readjusted`` flag (a plain read's call is
    unchanged). ``caller`` (T-3051): the caller tag, and so the Kite lane, when it is not the bulk candle refresh's.
    ``close_reread`` (T-3186): the read is market_data's settled read of the newest day candles."""
    extra: dict = {"recheck": recheck} if recheck is not None else {}
    if close_reread:
        extra["close_reread"] = True
    if caller is not None:
        extra["caller"] = caller

    async def history(token: int, interval: str, start: datetime, end: datetime) -> list[Candle]:
        if before is not None:
            await before()
        return await _candles.fetch_zerodha_candles(client=client, instrument_token=token, interval=interval,
                                                    from_dt=start, to_dt=end, strict=strict, **extra)
    return history


# ----------------------------------------------------------------------------- 5m/15m candles (T-2988: the arithmetic is
# shared.contracts.engine_bars.resample on the KNOWN_SESSION grid; this is the Candle shape and the unknown-day log)

class UnknownSessionGrid(ValueError):
    """T-3149: the day's times are not known (a pending special session, no era): it has no bucket."""


def bucket_open(ts: datetime, minutes: int, schedule=None) -> datetime:
    """Open (UTC) of the ``minutes`` bucket holding ``ts``, anchored on the day's real continuous open (T-3149:
    shared.session.grid_open through known_grid_open; was a 09:15 literal, wrong on Muhurat Sun 8 Nov 2026, 14:20).
    Raises UnknownSessionGrid on a day whose times are not known.

    Both regular continuous-session lengths in config/session_schedule.yaml (09:15-15:30 = 375 min before 3 Aug 2026,
    09:15-15:15 = 360 min since) are whole multiples of 5 and 15, so no bucket is clipped at the close. A special session
    may clip: Muhurat 14:20-15:15 has a last 15-minute bucket 15:05-15:20, which ``resample`` returns once ``through``
    passes its end."""
    opened = engine_bars.bucket_open(ts, minutes, engine_bars.KNOWN_SESSION, schedule)
    if opened is None:
        raise UnknownSessionGrid(f"the session times of {ts.astimezone(IST).date().isoformat()} are not known")
    return opened.astimezone(UTC)


def resample(bars_1m: list[Candle], interval: str, through: datetime) -> list[Candle]:
    """Closed 1m candles -> closed ``interval`` candles whose bucket ends at or before ``through``.

    Like Kite, a bucket is built from the minutes that traded (a minute without trades has no 1m bar); a bucket that
    can still receive a minute (its end is after ``through``) is never returned. T-3149: the minutes of a day whose
    session times are not known make no bucket (logged, fails closed)."""
    minutes = RESAMPLE_MINUTES[interval]
    ordered = sorted((b for b in bars_1m if b.is_closed), key=lambda b: b.open_time)
    if minutes == 1:
        return [b for b in ordered if b.close_time <= through]
    step = timedelta(minutes=minutes)
    schedule = shared.session.load()    # once per call: bucket_open runs per bar
    unknown = {d for d in {b.open_time.astimezone(IST).date() for b in ordered}
               if known_grid_open(d, schedule) is None}
    if unknown:
        _log.warning("bar_grid_unknown_day days=%s interval=%s: no bucket", sorted(map(str, unknown)), interval)
    return [Candle(open_time=b.at.astimezone(UTC), close_time=(b.at + step).astimezone(UTC), open=b.open, high=b.high,
                   low=b.low, close=b.close, volume=b.volume, is_closed=True, interval=interval)
            for b in engine_bars.resample(ordered, minutes, engine_bars.KNOWN_SESSION, through=through,
                                          schedule=schedule)]


# ----------------------------------------------------------------------------- the engine's 1m bars

def parse_engine_bars(payload) -> tuple[list[Candle], datetime | None, datetime] | None:
    """(closed 1m candles, covers_from, complete_through) from a /bars body; None when anything is malformed."""
    parsed = parse_bars_body(payload)
    if parsed is None:
        return None
    rows, covers, through = parsed
    return ([Candle(r.open_time, r.open_time + ONE_MINUTE, r.open, r.high, r.low, r.close, r.volume, True, "1m")
             for r in rows], covers, through)


# ----------------------------------------------------------------------------- measurement mode (old vs new)

def price_diff(a: Candle, b: Candle) -> float:
    """The largest absolute open/high/low/close difference of two bars (the one bar comparison, T-1176 / T-2204)."""
    return max(abs(a.open - b.open), abs(a.high - b.high), abs(a.low - b.low), abs(a.close - b.close))


class BarMeter:
    """T-1176 proof numbers: per caller and IST hour, the history (Kite) reads made and how many of those windows the
    engine could have answered; in ``measure`` mode also the engine's bars compared with the history bars of the same
    window (closed bars, matched by open time). Memory only; ``report()`` is the readable view and every finished
    caller-hour is logged once as ``bar_source_hour``."""

    def __init__(self, now: Callable[[], datetime] = clk.now, name: str = "underlying") -> None:
        self._now = now
        self.name = name
        self.hours: dict[str, dict[str, dict[str, int]]] = {}
        self.compare = {"windows": 0, "identical": 0, "bars_compared": 0, "price_mismatch": 0,
                        "volume_mismatch": 0, "engine_missing": 0, "engine_extra": 0, "max_price_diff": 0.0}
        self.samples: deque[dict] = deque(maxlen=METER_SAMPLES_KEPT)

    def count(self, caller: str, key: str) -> None:
        hour = self._now().astimezone(IST).strftime("%Y-%m-%dT%H")
        if hour not in self.hours:
            if self.hours:                       # the hour just finished: one line per caller
                done = max(self.hours)
                for name, row in self.hours[done].items():
                    _log.info("bar_source_hour caller=%s hour=%s history_reads=%d engine_could_serve=%d "
                              "engine_served=%d identical=%d", name, done, row.get("history_reads", 0),
                              row.get("engine_could_serve", 0), row.get("engine_served", 0), row.get("identical", 0))
                if self.compare["windows"]:   # T-2430: the comparison so far, once an hour (the live proof's log line)
                    shares = self.shares()
                    _log.info("bar_source_compare kind=%s hour=%s windows=%d identical=%d bars_compared=%d "
                              "price_mismatch=%d engine_missing=%d engine_extra=%d max_price_diff=%s "
                              "within_share_pct=%s missing_share_pct=%s", self.name, done, self.compare["windows"],
                              self.compare["identical"], self.compare["bars_compared"], self.compare["price_mismatch"],
                              self.compare["engine_missing"], self.compare["engine_extra"],
                              self.compare["max_price_diff"], shares["within_share_pct"], shares["missing_share_pct"])
            self.hours[hour] = {}
            for old in sorted(self.hours)[:-METER_HOURS_KEPT]:
                self.hours.pop(old)
        row = self.hours[hour].setdefault(caller, {})
        row[key] = row.get(key, 0) + 1

    def compare_window(self, caller: str, token: int, interval: str, engine: list[Candle],
                       history: list[Candle], tolerance: float = 0.0) -> bool:
        """Record one window; True when the engine's bars equal the history's closed bars up to the engine's last
        bar (prices to the paisa, or within ``tolerance``: one tick for option contracts, T-2028). Volume is counted
        apart: an index has no Kite volume, the engine counts futures."""
        last = max((c.open_time for c in engine), default=None)
        mine = {c.open_time: c for c in engine}
        theirs = {c.open_time: c for c in history if c.is_closed and last is not None and c.open_time <= last}
        common = sorted(set(mine) & set(theirs))
        stats = self.compare
        stats["windows"] += 1
        missing, extra = len(set(theirs) - set(mine)), len(set(mine) - set(theirs))
        prices = volumes = 0
        for at in common:
            diff = round(price_diff(mine[at], theirs[at]), 2)
            if diff > tolerance + 1e-9:
                prices += 1
                stats["max_price_diff"] = max(stats["max_price_diff"], diff)
                self.samples.append({"caller": caller, "token": int(token), "interval": interval,
                                     "open": at.isoformat(), "price_diff": diff})
            elif mine[at].volume != theirs[at].volume:
                volumes += 1
        stats["bars_compared"] += len(common)
        stats["price_mismatch"] += prices
        stats["volume_mismatch"] += volumes
        stats["engine_missing"] += missing
        stats["engine_extra"] += extra
        same = not (prices or missing or extra)
        if same:
            stats["identical"] += 1
            self.count(caller, "identical")
        return same

    def shares(self) -> dict:
        """T-2430: the after-close report's two verdict inputs (backtest/tools/option_bar_shadow.py) over the live
        comparison: % of compared bars within the tolerance, % of the overlap minutes missing on either side."""
        stats = self.compare
        compared, missing = stats["bars_compared"], stats["engine_missing"] + stats["engine_extra"]
        overlap = compared + missing
        return {"within_share_pct": round((compared - stats["price_mismatch"]) / compared * 100, 3) if compared else None,
                "missing_share_pct": round(missing / overlap * 100, 3) if overlap else None}

    def report(self) -> dict:
        out = {"hours": {h: {name: dict(row) for name, row in rows.items()} for h, rows in self.hours.items()},
               "compare": dict(self.compare), "shares": self.shares(), "samples": list(self.samples)}
        if self.name == "option":   # T-2527: the live MATCH / DIFFERENT verdict on the after-close report's thresholds
            cfg = shadow_threshold()
            shares = out["shares"]
            out["verdict"] = shadow_verdict(shares["within_share_pct"], shares["missing_share_pct"], cfg) if cfg \
                else "UNAVAILABLE"
            out["threshold"] = cfg if cfg else {"reason": "config/ideas.yaml option_bar_shadow not readable"}
        return out


class EngineBars:
    """Reads the signal engine's completed 1m bars. Holds only back-off state; the HTTP client is the caller's."""

    def __init__(self, base: str | None = None, clock: Callable[[], float] = clk.monotonic,
                 rest: Callable[[], bool] | None = None) -> None:
        self._base = base
        self._clock = clock
        # T-3475: the collector rests for the night (shared.collector_state): no request, no failure, no back-off rung
        self.resting = rest or (lambda: collector_state.resting(clk.now(), reader="ideas.engine_bars"))
        self._down_until = 0.0
        self._scanner_down_until = 0.0   # T-2686: GET /scanner's own back-off
        self._unknown: dict[int, float] = {}
        # T-3195: stocks on a lease for today (the morning scan's new names), whose series the engine serves on leased=true
        self.leased_stocks: set[int] = set()
        self.counters = {"engine_reads": 0, "engine_served": 0, "engine_unavailable": 0, "history_reads": 0,
                         "engine_shadow": 0, "option_engine_reads": 0, "option_engine_served": 0,
                         "option_history_reads": 0, "option_engine_shadow": 0,
                         # T-2430 (stream): windows the engine served in part, and the bars served by label
                         "option_engine_partial": 0, "option_stream_bars": 0, "option_fallback_bars": 0,
                         # T-2892: why a stream-mode option read went to history (they add up to its history reads)
                         "option_history_not_on_stream": 0, "option_history_engine_backoff": 0,
                         "option_history_stream_starting": 0,
                         "option_history_before_stream": 0, "option_history_behind": 0,
                         # T-3024: reads split into stored days + today's stream; the stored days' history reads (no
                         # Kite call while market-data holds them); option bars of closed days (not a fallback)
                         "engine_split": 0, "history_closed_days": 0, "option_stored_day_bars": 0,
                         "engine_retried": 0,    # T-3024: a dropped connection asked again at once
                         "engine_resting": 0,    # T-3475: reads not asked while the collector rests for the night
                         # T-4024: answers that lacked an ended bucket: asked once more / still short (history answered)
                         "engine_reread_short": 0, "engine_short": 0}
        self._transport_failures = 0          # T-3024: in a row
        self._announced: str | None = None    # T-4074: the reason of the outage already said in the log (one line per outage)
        self.meter = BarMeter()
        self.option_meter = BarMeter(name="option")   # T-2028: option contracts' comparison, apart from underlyings

    def report(self) -> dict:
        """Counters, the switch and the measurement (T-1176; option contracts under ``option_measure``, T-2028):
        what the live check reads."""
        return {**self.counters, "mode": underlying_bars_mode(), **self.meter.report(),
                "option_measure": self.option_meter.report()}

    def base(self) -> str:
        if self._base:
            return self._base.rstrip("/")
        from ideas.loopback_url import require_loopback
        return require_loopback(os.getenv(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    def _back_off(self, seconds: float, why: str) -> None:
        self._down_until = self._clock() + seconds
        self.counters["engine_unavailable"] += 1
        # T-4074 (17 Nov 2026: a line every 5 minutes all night when the collector's rest record was missing): said once
        # per outage and reason; the next answer from the engine ends the outage, so the next one says itself again
        if why != self._announced:
            self._announced = why
            _log.info("engine_bars_unavailable reason=%s retry_s=%.0f", why, seconds)

    def _transport_failure(self, why: str) -> None:
        """T-3024: the next rung of TRANSPORT_BACKOFF_S. Reads that were in flight when the first one failed are the same
        incident: they neither lengthen the back-off nor count again."""
        if self._clock() < self._down_until:
            return
        rung = min(self._transport_failures, len(TRANSPORT_BACKOFF_S) - 1)
        self._transport_failures += 1
        self._back_off(TRANSPORT_BACKOFF_S[rung], why)

    async def _get(self, client, url: str, **kwargs):
        """One GET; a connection dropped before any answer (the peer closing an idle keep-alive connection just as this
        read reused it) is asked once more at once on a new one: a read, so nothing can happen twice."""
        try:
            return await client.get(url, **kwargs)
        except httpx.RemoteProtocolError:
            self.counters["engine_retried"] += 1
            return await client.get(url, **kwargs)

    async def minute_bars(self, client, token: int, since: datetime, leased: bool = False):
        """(1m candles from ``since``, covers_from, complete_through) or None when the engine cannot answer.
        ``leased`` (T-1552): also a leased option contract's series (``?leased=true``)."""
        now = self._clock()
        if client is None or now < self._down_until or self._unknown.get(token, 0.0) > now:
            return None
        if self.resting():
            self.counters["engine_resting"] += 1
            return None
        self.counters["engine_reads"] += 1
        params = {"since": since.astimezone(UTC).isoformat()}
        if leased:
            params["leased"] = "true"
        try:
            response = await self._get(client, f"{self.base()}/bars/{int(token)}", params=params,
                                       timeout=ENGINE_TIMEOUT_S)
        except Exception as exc:   # noqa: BLE001 - any transport failure means "ask the history endpoint"
            self._transport_failure(type(exc).__name__)
            return None
        status = getattr(response, "status_code", 0)
        body = None
        try:
            body = response.json()
        except Exception:   # noqa: BLE001 - an unreadable body is not an answer
            body = None
        self._transport_failures = 0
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
        self._announced = None   # T-4074: the engine answered: its next outage is news again
        remember_first_bar(token, body, parsed[2])
        return parsed


# T-3594: the newest first_bar block of each stock's GET /bars answer (collector/first_bar.py read_view), by token and by
# symbol, with its IST day: what the decisions' opening-range text and the alert lifecycle's correction note read. Only
# what the engine already sent (no request of its own); a token the engine never answered for has none (nothing said).
_FIRST_BAR: dict[tuple[str, object], tuple[object, dict]] = {}


def remember_first_bar(token: int, body, through: datetime) -> None:
    block = engine_bars.first_bar_block(body)
    if block is None:
        return
    day = through.astimezone(IST).date()
    _FIRST_BAR[("token", int(token))] = (day, block)
    if isinstance(body.get("symbol"), str) and body["symbol"]:
        _FIRST_BAR[("symbol", body["symbol"].upper())] = (day, block)


def first_bar(*, day, token: int | None = None, symbol: str | None = None) -> dict | None:
    """The first_bar block the engine last sent for ``token`` (or ``symbol``) on ``day``; None: not known."""
    key = ("token", int(token)) if token is not None else ("symbol", str(symbol or "").upper())
    got = _FIRST_BAR.get(key)
    return got[1] if got is not None and got[0] == day else None


def first_bars(day) -> dict[str, dict]:
    """{symbol: first_bar block} of every stock the engine answered for on ``day``."""
    return {k[1]: v[1] for k, v in list(_FIRST_BAR.items()) if k[0] == "symbol" and v[0] == day}


_DEFAULT: list[EngineBars] = []


def default_engine() -> EngineBars | None:
    """The process-wide engine reader (shared back-off), or None when ORCHESTRATOR_ENGINE_BARS is off."""
    if os.getenv(ENABLED_ENV, "true").strip().lower() in ("0", "false", "no", "off"):
        return None
    if not _DEFAULT:
        _DEFAULT.append(EngineBars())
    return _DEFAULT[0]


# ----------------------------------------------------------------------------- the one read

def _bump(engine: EngineBars, key: str, n: int = 1) -> None:
    engine.counters[key] = engine.counters.get(key, 0) + n


async def _engine_part(engine: EngineBars, client, token: int, interval: str, start: datetime, end: datetime,
                       leased: bool = False) -> tuple[list[Candle], datetime, datetime] | None:
    """(bars, first, complete_through): the ``interval`` bars the engine proves complete inside [start, end], with
    ``first`` the open of the first whole bucket its gap-free series holds (a bucket the series starts inside is not
    the engine's). None when the engine cannot answer at all (down, unknown token, a gap open)."""
    minutes = RESAMPLE_MINUTES[interval]
    try:
        since = bucket_open(start, minutes)
    except UnknownSessionGrid:
        return None                 # T-3149: no bucket on a day of unknown times: history answers with what Kite sends
    answer = await engine.minute_bars(client, token, since, leased=leased) if leased else \
        await engine.minute_bars(client, token, since)
    if answer is None:
        return None
    bars, covers_from, through = answer
    if covers_from is None:
        return None
    try:
        first = max(since, bucket_open(covers_from, minutes))
        bucket_open(through, minutes)   # every caller grids the watermark next
    except UnknownSessionGrid:
        return None
    if first < covers_from:
        first += timedelta(minutes=minutes)
    # T-1313: [start, end] selects bars by OPEN time, like the history API (a completed-window caller ends inside the
    # last closed bar); the engine's watermark alone decides which buckets are complete.
    out = [c for c in resample(bars, interval, through) if first <= c.open_time and start <= c.open_time <= end]
    return out, first, through


def _behind(through: datetime, end: datetime, interval: str) -> bool:
    """The engine's watermark is more than one bar + ENGINE_MAX_LAG behind the window end (socket stalled, warm-up)."""
    return through < end - timedelta(minutes=RESAMPLE_MINUTES[interval]) - ENGINE_MAX_LAG


def _short(through: datetime, end: datetime, interval: str) -> bool:
    """T-4024 (collector review 17 Nov: through 10:04 read at 10:05:01 came back without the 10:00 five-minute bucket and
    still counted as engine_served, so the options lane saw that candle one close late): the engine's watermark is before
    the end of the newest ``interval`` bucket that has ended by ``end``, so ``resample`` would drop a bucket that is
    already closed. Not short while no bar can open (shared.session.no_bar_since: after the close every bucket has
    ended and the watermark stops with the market). A day whose grid is unknown counts as short (history answers)."""
    if shared.session.no_bar_since(end) is not None:
        return False
    try:
        due = bucket_open(end, RESAMPLE_MINUTES[interval])
    except UnknownSessionGrid:
        return True
    return through < due


async def _engine_whole(engine: EngineBars, client, token: int, interval: str, start: datetime,
                        end: datetime) -> list[Candle] | None:
    """measure mode: an underlying's engine answer for the WHOLE window, or None (counted as a shadow read)."""
    part = await _engine_part(engine, client, token, interval, start, end)
    if part is None:
        return None
    out, first, through = part
    if first > bucket_open(start, RESAMPLE_MINUTES[interval]) or _behind(through, end, interval):
        return None                  # the series does not reach back to the window, or is behind: history answers
    engine.counters["engine_shadow"] += 1
    return out


def _closed_days_split(start: datetime, end: datetime, minutes: int) -> tuple[datetime, datetime] | None:
    """T-3024: (the first ``minutes`` bucket of the session on ``end``'s day, the end of the previous session's last bar:
    strictly inside that bar, so market-data can serve it from its day pieces) when [start, end] reaches back before that
    bucket; None when it does not, or the calendar cannot say (not a verified session day: fail closed, one history read
    as before). Asking only up to that end is what keeps today's empty pre-open out of the read (T-2189)."""
    day = end.astimezone(IST).date()
    opens = [t for t in (shared.session.session_open_at(day, segment) for segment in ("CM_CAS", "FO"))
             if t is not None]
    if not opens:
        return None
    first = bucket_open(min(opens), minutes)
    closed_end = closed_days_end(day)
    if start >= first or closed_end is None:
        return None
    return first, closed_end


async def _underlying_stream(engine: EngineBars, client, token: int, interval: str, start: datetime, end: datetime,
                             history: History, caller: str) -> list[Candle] | None:
    """An underlying's engine answer: the whole window, or (T-3024) today's bars with the closed sessions from history;
    None when the engine cannot prove today from its first bucket (one history read of the window, as before)."""
    leased = token in engine.leased_stocks
    part = await _engine_part(engine, client, token, interval, start, end, leased=leased)
    if part is None:
        return None
    if _short(part[2], end, interval):
        # T-4024: the answer lacks a bucket that has already ended: asked once more at once (a stock's first tick of the
        # new minute may have just arrived); still short, history answers the window, never a set missing a closed bar
        _bump(engine, "engine_reread_short")
        part = await _engine_part(engine, client, token, interval, start, end, leased=leased)
        if part is None or _short(part[2], end, interval):
            _bump(engine, "engine_short")
            engine.meter.count(caller, "engine_short")
            return None
    bars, first, through = part
    minutes = RESAMPLE_MINUTES[interval]
    if _behind(through, end, interval):
        return None
    if first <= bucket_open(start, minutes):
        _bump(engine, "engine_served")
        engine.meter.count(caller, "engine_served")
        return bars
    split = _closed_days_split(start, end, minutes)
    if split is None or first > split[0]:
        return None
    today, closed_end = split
    closed: list[Candle] = []
    if closed_end >= start:
        _bump(engine, "history_closed_days")
        engine.meter.count(caller, "history_closed_days")
        closed = [c for c in await history(token, interval, start, closed_end) if c.open_time < today]
    _bump(engine, "engine_split")
    engine.meter.count(caller, "engine_split")
    return closed + [c for c in bars if c.open_time >= today]


def _labelled(candles: list[Candle], source: str) -> list[Candle]:
    return [replace(c, source=source) for c in candles]


def _bump_fallback(engine: EngineBars, candles: list[Candle], start: datetime, end: datetime, minutes: int) -> None:
    """T-2430 / T-3024: ``option_fallback_bars`` = today's bars history had to give; a closed session's bars of the same
    read are ``option_stored_day_bars`` (live 6 Nov: 59,137 "fallback" bars were almost all earlier days of 7-day reads)."""
    split = _closed_days_split(start, end, minutes)
    stored = sum(1 for c in candles if c.open_time < split[0]) if split is not None else 0
    _bump(engine, "option_stored_day_bars", stored)
    _bump(engine, "option_fallback_bars", len(candles) - stored)


async def _option_stream(engine: EngineBars, client, token: int, interval: str, start: datetime, end: datetime,
                         history: History) -> list[Candle]:
    """T-2430 (``stream``): the leased contract's engine bars for every bucket the engine proves complete, and ONE
    history read for only the minutes it cannot prove (before its first whole bucket and / or after its watermark when
    it is behind). Every bar is labelled ``stream`` or ``history_fallback``."""
    _bump(engine, "option_engine_reads")
    part = await _engine_part(engine, client, token, interval, start, end, leased=True)
    if part is None:
        # T-2892: why the stream missed it, so the live check can tell a contract never leased (or the engine down)
        # from one whose lease has just started (no tick or back-fill yet)
        # T-3172: and from an engine in back-off, which says nothing about the contract
        now = engine._clock()
        _bump(engine, "option_history_engine_backoff" if now < engine._down_until
              else "option_history_not_on_stream" if engine._unknown.get(token, 0.0) > now
              else "option_history_stream_starting")
        _bump(engine, "option_history_reads")
        fetched = _labelled(await history(token, interval, start, end), SOURCE_FALLBACK)
        _bump_fallback(engine, fetched, start, end, RESAMPLE_MINUTES[interval])
        return fetched
    bars, first, through = part
    minutes = RESAMPLE_MINUTES[interval]
    step = timedelta(minutes=minutes)
    last = bucket_open(through, minutes) - step          # open of the engine's last closed bucket
    head, tail = first > bucket_open(start, minutes), _behind(through, end, interval)
    served = _labelled(bars, SOURCE_STREAM)
    _bump(engine, "option_stream_bars", len(served))
    if not (head or tail):
        _bump(engine, "option_engine_served")
        return served
    if served:
        _bump(engine, "option_engine_partial")
    _bump(engine, "option_history_before_stream" if head else "option_history_behind")   # T-2892
    _bump(engine, "option_history_reads")
    lo = start if head else max(start, last + step)
    hi = end if tail else min(end, first - timedelta(minutes=1))
    split = _closed_days_split(start, end, minutes) if head and not tail else None
    if split is not None and first <= split[0] and split[1] >= start:
        hi = split[1]             # T-3024: the stream proves today from its first bar: stored days only, no Kite call
    filled = _labelled([c for c in await history(token, interval, lo, hi)
                        if c.open_time < first or c.open_time > last], SOURCE_FALLBACK)
    _bump_fallback(engine, filled, start, end, minutes)
    return sorted(served + filled, key=lambda c: c.open_time)


async def _shadow(engine: EngineBars, client, token: int, interval: str, start: datetime, end: datetime,
                  leased: bool) -> tuple[list[Candle], datetime | None, bool] | None:
    """measure mode's engine side: (bars, first, whole). An underlying is compared only on a window the engine could
    serve whole (T-1176); an option contract (T-2430) on every bucket the engine proves complete, exactly the bars
    ``stream`` would serve from the engine (history is compared from ``first`` on)."""
    if not leased:
        bars = await _engine_whole(engine, client, token, interval, start, end)
        return None if bars is None else (bars, None, True)
    part = await _engine_part(engine, client, token, interval, start, end, leased=True)
    if part is None:
        return None
    bars, first, through = part
    _bump(engine, "option_engine_shadow")
    whole = first <= bucket_open(start, RESAMPLE_MINUTES[interval]) and not _behind(through, end, interval)
    return bars, first, whole


async def _measured(engine: EngineBars, meter: BarMeter, client, token: int, interval: str, start: datetime,
                    end: datetime, history: History, caller: str, leased: bool = False,
                    tolerance: float = 0.0) -> list[Candle]:
    """The one shadow read (measure mode: underlyings T-1176, option contracts T-2028): ``history``'s answer is
    returned unchanged; the engine's bars of the same minutes are read alongside and compared in ``meter``."""
    shadow = asyncio.ensure_future(_shadow(engine, client, token, interval, start, end, leased))
    try:
        fetched = await history(token, interval, start, end)
    except BaseException:
        shadow.cancel()
        raise
    try:
        seen = await shadow
    except Exception as exc:   # noqa: BLE001 - the measurement never changes or fails the caller's answer
        _log.warning("bar_source_shadow_failed caller=%s token=%s error=%s", caller, token, type(exc).__name__)
        seen = None
    if seen is not None:
        bars, first, whole = seen
        meter.count(caller, "engine_could_serve" if whole else "engine_could_serve_part")
        if whole or bars:    # a part without one engine bar has nothing to compare
            meter.compare_window(caller, token, interval, bars,
                                 fetched if first is None else [c for c in fetched if c.open_time >= first],
                                 tolerance=tolerance)
    return fetched


def without_index_volume(token: int, candles: list[Candle]) -> list[Candle]:
    """T-3141, THE rule: an index trades no volume, so ideas read an index's bars with volume 0, labelled
    ``volume_source`` = NO_TRADED_VOLUME, from every source. Owner reminder 6 Nov: the collector serves its nearest
    future's volume on an index for its own rules (T-3002, ``INDEX_FUTURE``), Kite's index candles say 0, so one index read
    "VWAP" on engine bars and "session average" on Kite bars, flipping with the source inside a day. The future's volume
    stays the collector's own; the chart (broker is_index) and the backtest (Kite bars) already read none."""
    if int(token) not in index_tokens():
        return candles
    return [replace(c, volume=0, volume_source=NO_TRADED_VOLUME) for c in candles]


async def read_candles(token: int, interval: str, start: datetime, end: datetime, **options) -> list[Candle]:
    """The one read of ideas' bars: ``_read_candles``' source order under the one index-volume rule."""
    return without_index_volume(token, await _read_candles(token, interval, start, end, **options))


async def _read_candles(token: int, interval: str, start: datetime, end: datetime, *, history: History,
                        engine: EngineBars | None = None, client=None, option_contract: bool = False,
                        option_source: str = KITE_HISTORY, mode: str | None = None,
                        caller: str = "other", lease: Callable[[int], Awaitable[bool]] | None = None) -> list[Candle]:
    """Candles of ``token`` for [start, end]. An underlying follows the T-1176 switch ``mode`` (None = read
    ORCHESTRATOR_UNDERLYING_BARS): kite_history = ``history`` alone (the market_data endpoint; its typed failures
    propagate unchanged); measure = ``history``'s answer, with the engine's bars of the window read alongside and
    compared, never returned; engine = engine 1m bars (resampled) when the engine can answer the whole window (T-3024:
    or today's part, with the closed sessions from one ``history`` read that asks Kite nothing), else ``history``. Engine candles are always closed; history candles keep their ``is_closed`` flag (the trailing one
    can still be forming). ``caller`` names the reader in the measurement (ideas, nifty_pipeline, ...).
    T-1552: an ``option_contract`` reads the engine only with ``option_source`` = stream (its leased series, T-2430:
    history only for the minutes the engine cannot prove, every bar labelled); with kite_history (the default) it is
    the history endpoint alone, exactly the behaviour before stage 3; with measure (T-2028) it is the history answer,
    with the leased series compared alongside (within one tick) on the minutes the engine proves complete.
    T-2892 ``lease``: the reader's lease (token -> True when leased just now), taken before an option contract's stream or
    measure read, so a contract no pass target holds goes on the stream instead of reading Kite history every time."""
    if option_contract:
        if lease is not None and engine is not None and option_source in (STREAM, MEASURE)                 and interval in RESAMPLE_MINUTES and await lease(token):
            engine._unknown.pop(token, None)   # T-2892: leased just now: ask the engine, not the unknown-token back-off
        if engine is not None and option_source == STREAM and interval in RESAMPLE_MINUTES:
            return await _option_stream(engine, client, token, interval, start, end, history)
        if engine is None:
            return await history(token, interval, start, end)
        engine.counters["option_history_reads"] += 1
        if not (option_source == MEASURE and interval in RESAMPLE_MINUTES):
            return await history(token, interval, start, end)
        engine.option_meter.count(caller, "history_reads")
        return await _measured(engine, engine.option_meter, client, token, interval, start, end, history, caller,
                               leased=True, tolerance=OPTION_TICK)
    if engine is None:
        return await history(token, interval, start, end)
    mode = underlying_bars_mode() if mode is None else mode
    asks_engine = interval in RESAMPLE_MINUTES
    if asks_engine and mode == ENGINE:
        served = await _underlying_stream(engine, client, token, interval, start, end, history, caller)
        if served is not None:
            return served
    engine.counters["history_reads"] += 1
    engine.meter.count(caller, "history_reads")
    if not (asks_engine and mode == MEASURE):
        return await history(token, interval, start, end)
    return await _measured(engine, engine.meter, client, token, interval, start, end, history, caller)
