"""Builds Insight-shaped market data (session, indices, option chain, OI analytics) from Kite (T-143)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import date, datetime, time as dtime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

import index_constituents
import shared.session
import stream_quote
from single_flight import Flight, SingleFlight
from market_data.kite import QUOTE_CACHE_TTL, KiteClient, KiteError
from market_data.options import IST, IV_BASIS, _num, analytics, option_side, parity_spot, years_to_expiry
from market_data.domain.chain_view import (ATM_BAND_STEPS, ENGINE_TICK_MAX_AGE, FEED_REST, FEED_WS,
                                            active_strikes_from_chain, build_is_final, completed_days, equity_quote,
                                            kite_time, last_session_boundary, last_session_move,
                                            oi_analytics_from_chain, quiet_rows, serve_window, tick_quote)
from shared.contracts.kite_names import (BSE_INDEX_ROOTS, INDEX_EXCHANGE, INDEX_SPOT_NAMES, chain_exchange, chain_root,
                                         is_index)
from shared.contracts.strikes import atm_strike
from shared.atomic_file import write_text_atomic   # T-3807: one writer-safe save
from shared.observability.service_token import service_headers   # T-2528
from quote_tape import QuoteTape

log = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
STRIKES_EACH_SIDE = 20
VIX = "NSE:INDIA VIX"
MAX_OPTION_QUOTES = 100   # T-526: contracts per option-quotes call (one Kite /quote call)


def _quote_exchange(inst: dict) -> str:
    """T-3685: the Kite exchange of an option instrument row: BFO for a BFO-OPT row (BSE index options), else NFO."""
    return "BFO" if str(inst.get("segment") or "").startswith("BFO") else "NFO"


# T-1289 (live 22 Oct: WIPRO26NOV192.5CE, a listed half-rupee strike, was refused as "not an option contract in the
# Kite NFO instrument list"): a Kite tradingsymbol carries the strike as written, so a fractional strike has a '.'.
_TRADINGSYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_.-]{1,39}$")
OPTION_QUOTE_WAIT = 2.0   # T-526: longest a request waits for the Kite fetch (below the orchestrator's 3 s timeout)
OPTION_QUOTE_TTL = 10.0   # T-526: option quote cache (incl. missing contracts): outlives one orchestrator read cycle
OPTION_QUOTE_SERVE_STALE = 60.0   # T-792: an expired quote is still served (its own timestamp) while the refetch runs
# T-2194 (live 29 Oct: /quotes p95 2.0 s; decisions' quote screen reads its stocks in batches of 50 about once a minute,
# so the REST bodies of the names the stream does not hold had just passed OPTION_QUOTE_SERVE_STALE and every batch
# waited the full OPTION_QUOTE_WAIT for the refresh, its stream-answered names included): a REST body older than that
# but younger than REST_SERVE_STALE_MAX is answered at once LABELLED ("stale": true, its own Kite timestamp,
# cache_age_seconds) while the refresh runs. Technical bound, no trading value: one 5-minute bar.
REST_SERVE_STALE_MAX = 300.0
# T-1295: one started fetch refreshes every contract asked for in the last OPTION_QUOTE_SERVE_STALE seconds that is not
# fresh (all callers' misses and the expired, served-stale entries), up to this many. Kite /quote takes "up to 500
# instruments in one go" (https://kite.trade/docs/connect/v3/market-quotes/, retrieved 22 Oct 2026); 200 stays well
# inside it and inside kite.QUOTE_BATCH (400), so a fetch is always exactly ONE Kite /quote call.
OPTION_QUOTE_FETCH_MAX = 200
# 5 Nov 2026: past this many held option-quote bodies, the ones no read can be answered with any more are dropped
# (_drop_unservable_quotes). Technical bound, no trading value: a few reads' worth of contracts.
OPTION_QUOTE_HELD_MAX = 1_000
# T-4076: at most this many option-quote bodies are held whatever their age (after the close every body is held for the
# quiet spell, so the drop above removed nothing then); past it the least recently fetched leave first and are asked of
# Kite again when read. UNCALIBRATED technical bound, no trading value (memory_budget has the measured weight).
OPTION_QUOTE_HARD_MAX = 4_000
# T-4076 (18 Nov 2026: one chain build was held per (symbol, expiry) ever asked, with its lock, task, read and record
# marks, for the life of the process): at most this many option chains are held, least recently used first (built, read
# or recorded); a chain being built or rebuilt is never dropped. A dropped chain is built again from Kite when read.
# UNCALIBRATED technical bound, no trading value: the Recorder's chains (8 indices) and the stock chains read in a
# session fit with room (memory_budget has the measured weight).
MAX_HELD_CHAINS = 64
# At most this many /quotes REST bodies are held (the newest stay). T-4076: named for the memory budget.
# UNCALIBRATED technical bound, no trading value.
REST_BODIES_MAX = 2_000
# T-1314 (T-1305 live profile 22 Oct: option-quotes waited its full 2.0 s on Kite REST, the quote budget at ~80%): a
# contract is answered first from the signal engine's live Kite WebSocket ticks (POST /ticks/latest, tier C: the read
# also keeps the contract subscribed); Kite REST (/quote) is only the fallback for contracts with no fresh, two-sided
# tick. Technical bounds, no trading value: a tick older than ENGINE_TICK_MAX_AGE is not used (the same 10 s as the
# Desk's IDEAS_WS_QUOTE_MAX_AGE_SECONDS default), the engine read is given ENGINE_TICK_TIMEOUT, and an engine that did
# not answer is not asked again for ENGINE_RETRY seconds (REST answers meanwhile).
ENGINE_URL_ENV, ENGINE_URL_DEFAULT = "SIGNAL_ENGINE_URL", "http://127.0.0.1:8005"
ENGINE_HOSTS = {"127.0.0.1", "localhost", "::1", "collector"}   # loopback, or the compose service (T-1201 names)
ENGINE_TICK_TIMEOUT = 0.3
ENGINE_RETRY = 30.0
# T-3067 (live 16 Nov 09:15-09:31: the index list's 60 names went to one Kite REST quote in three ~30 s bursts while
# every other read was answered by the stream): one /ticks/latest slower than ENGINE_TICK_TIMEOUT at a busy moment
# skipped the engine for ENGINE_RETRY. A slow answer says nothing about the next seconds: it is skipped this long only.
ENGINE_SLOW_RETRY = 5.0
ENGINE_TICKS_MAX = 200   # the engine's /ticks/latest limit per request (collector/service.py _tokens)
RECORD_EVERY = 60.0   # T-1954: the minute Recorder's cadence (snapshots.Recorder.run): one chain build a minute
CHAIN_SERVE_STALE = RECORD_EVERY / 2   # T-951 (30 s): an expired chain build is served this long while it is rebuilt
# T-1954 (live 29 Oct: option chain and OI analytics p95 3.8 s, p50 10 ms): a reader that came 30-60 s after the
# Recorder's minute build (the Desk's market-context card reads each symbol every ~60-70 s) found the build past
# CHAIN_SERVE_STALE and waited for a full inline Kite build. Now a chain read within CHAIN_IN_USE seconds is rebuilt by
# the Recorder at the half-minute too, so in session a read chain is rebuilt every CHAIN_SERVE_STALE s on that schedule
# (never by its readers): the served build stays inside the unchanged 30 s window and a read does not wait. Technical
# bound (no trading value): the warm loop's 60 s interval plus its pass time.
CHAIN_IN_USE = RECORD_EVERY + 15.0
# (readers still judge freshness from the chain's Kite quote timestamp: the orchestrator rejects one over 60 s old)
LIVE_MAX_AGE_SECONDS = 120   # a Kite quote older than this is not live (the limit _source has always used)
SOURCE_LIVE, SOURCE_CLOSED, SOURCE_STALE = "KITE_LIVE", "KITE_CLOSED", "KITE_STALE"
LAST_SESSION_HELD_SOURCE = "KITE_DAILY_CANDLES_HELD"   # the same closes read from this service's candle cache (no Kite)
SOURCE_LAST_SESSION = "KITE_LAST_SESSION"   # T-1086: an off-market answer built from the last completed session, not live
LAST_SESSION_LOOKBACK_DAYS = 14   # calendar days of daily candles read: covers the longest NSE holiday run
# T-3510: the previous-session OI is held for this many session days (the newest ones asked); older days are dropped,
# so a long-running process does not keep every past day's contracts. Technical bound, no trading value.
PREV_OI_DAYS_HELD = 2
LAST_SESSION_WAIT = 2.0   # longest an index request waits for the once-a-day load (technical bound, no trading value)
LAST_SESSION_RETRY = 300.0   # a failed symbol is retried after this many seconds, never on every request
# KITE_STALE (T-1175): the market is open but the rows that matter are older than LIVE_MAX_AGE_SECONDS, or the chain
# is served while its rebuild failed. Every consumer accepts only an explicit *_LIVE allowlist, so it fails closed.


def _instrument_config() -> tuple[dict[str, dict], list[str]]:
    data = yaml.safe_load((CONFIG_DIR / "instruments.yaml").read_text(encoding="utf-8")) or {}
    # T-3662 (owner 16 Nov 2026: every index's option data, no index restricted): a chain for EVERY index row naming its
    # F&O root (kite_names.chain_root: option_root or kite_option_name), on its own exchange (NFO, or BFO for BSE). In
    # this module ``option_root`` is the chain's root and ``option_exchange`` its Kite F&O exchange.
    symbols = {i["instrument_id"]: {**i, "option_root": chain_root(i), "option_exchange": chain_exchange(i)}
               for i in data.get("instruments", []) if chain_root(i)}
    official = index_constituents.load_nifty50()      # T-377: dated official list wins over the legacy yaml key
    return symbols, (official.quoted_symbols if official.rows else list(data.get("nifty50_constituents") or []))


def chain_symbols() -> tuple[str, ...]:
    """T-3662: every index whose chain this service builds (the _instrument_config rule), in instruments.yaml order: the
    minute recorder's default list (snapshots.SYMBOLS)."""
    data = yaml.safe_load((CONFIG_DIR / "instruments.yaml").read_text(encoding="utf-8")) or {}
    return tuple(str(i["instrument_id"]).upper() for i in data.get("instruments", []) if chain_root(i))


def market_session(now: datetime | None = None) -> dict:
    """Session of the option chain (F&O segment) from config/session_schedule.yaml (T-360): OPEN = F&O continuous
    trading (09:15-15:40 since 3 Aug 2026, 09:15-15:30 before). ``index_frozen`` is true while the published index is
    frozen by the closing auction (15:15-15:35): spot-derived values are stale then. A day the schedule cannot verify
    (no era, no holiday list for the year, pending special session) is UNVERIFIED and never OPEN (fail closed)."""
    now = (now or datetime.now(IST)).astimezone(IST)
    t, day = now.time().replace(tzinfo=None), now.date()
    sched = shared.session.load()
    status = sched.status(day)
    fo = sched.window(day, "FO")
    pre = sched.window(day, "CM_CAS", "preopen")
    frozen = sched.window(day, "INDEX", "frozen")
    day_state = sched.day_state(day)       # T-1641: the one trading-day answer (Muhurat Sun 8 Nov 2026 is OPEN)
    if day_state == shared.session.WEEKEND:
        state = "WEEKEND CLOSED"
    elif day_state == shared.session.HOLIDAY:
        state = "HOLIDAY CLOSED"
    elif status.state == shared.session.UNVERIFIED or fo is None:
        state = "UNVERIFIED"
    elif pre and pre[0] <= t < pre[1]:
        state = "PRE-OPEN"
    elif fo[0] <= t < fo[1]:
        state = "OPEN"
    elif t >= fo[1]:
        state = "POST-CLOSE"
    else:
        state = "CLOSED"
    return {"session_state": state, "is_market_open": state == "OPEN",
            "index_frozen": bool(state == "OPEN" and frozen and frozen[0] <= t < frozen[1]),
            "schedule_era": status.era_id, "schedule_reasons": list(status.reasons),
            "current_time_ist": now.strftime("%H:%M:%S"), "current_date_ist": day.isoformat(),
            "timestamp_iso": now.isoformat(), "weekday": now.strftime("%A"), "provider": "KITE"}


REST_QUOTES_FILE = "rest_quotes_quiet.json"   # T-1928: /quotes REST bodies of the current quiet spell (insight cache dir)


def engine_base() -> str | None:
    """The signal engine URL from SIGNAL_ENGINE_URL when it is loopback or the live-signals service, else None (the
    engine path is then off and REST answers): an environment value can never point this read anywhere else."""
    raw = (os.getenv(ENGINE_URL_ENV) or ENGINE_URL_DEFAULT).strip().rstrip("/")
    try:
        url = urlparse(raw)
        url.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError:
        return None
    if url.scheme != "http" or url.username or url.password or (url.hostname or "").lower() not in ENGINE_HOSTS:
        return None
    return raw


def _age(stamp, now: datetime) -> float | None:
    ts = kite_time(stamp)
    return round((now - ts).total_seconds(), 1) if ts else None


def option_candle_window(stamp: str | None, now: datetime) -> tuple[datetime, datetime]:
    """The (start, end) Kite historical bounds (naive IST) of an option contract's candles: the chain's session.
    16 Nov 2026 (06:44 and 07:15 IST, /option-candles 500 ``fromisoformat: argument must be str``): a chain built
    before the pre-open carries ``timestamp`` None (no quote had a Kite stamp), so the window comes from the clock and
    the one session owner instead: before the day's open, or on a day with no session, the previous session."""
    window = option_candle_session(stamp, now)
    return window["start"], window["end"]


def _session_of(as_of: datetime) -> tuple[date, datetime]:
    """(the session ``as_of`` falls in or follows, the open of that session): before the day's open, or on a day with no session, the previous one."""
    day = shared.session.previous_session(as_of.date(), inclusive=True)
    start = shared.session.fetch_start(day)   # T-492: open from the schedule
    if day == as_of.date() and as_of < start:
        day = shared.session.previous_session(day)
        start = shared.session.fetch_start(day)
    return day, start


def option_candle_session(stamp: str | None, now: datetime) -> dict:
    """The option chart's window AND which session it shows: {start, end (naive IST), session (ISO date), session_words, chain_session,
    stale_chain}. Owner 19 Nov 2026 (overnight check): a chain served stale (its stamp two sessions old: the quote refresh failed or the
    service restarted) must not present its older day as the session. The window is the chain's own session when that is the latest session
    by the clock; when the chain's stamp is from an EARLIER session than the clock's latest, the contract's candles are read for the latest
    session (they are exchange data of the contract, independent of the chain's quotes) and ``stale_chain`` says the chain is older. The
    answer always names its session; an older day is never worded as today."""
    now_day, now_start = _session_of(now)
    as_of = datetime.fromisoformat(stamp) if stamp else now
    day, start = _session_of(as_of)
    stale = day < now_day
    if stale:
        day, start, as_of = now_day, now_start, now
    end = as_of if day == as_of.date() else shared.session.fetch_end(day)
    if day == now.date():
        words = "today's session"
    else:
        words = f"the session of {day.strftime('%a')} {day.day} {day.strftime('%b %Y')}"
    return {"start": start.replace(tzinfo=None), "end": end.replace(tzinfo=None), "session": day.isoformat(), "session_words": words,
            "chain_session": _session_of(datetime.fromisoformat(stamp))[0].isoformat() if stamp else None, "stale_chain": stale}


def label_chain(chain: dict, now: datetime, refresh_error: str | None = None) -> dict:
    """T-1175: the chain with each leg's and row's own quote age and a source judged from the ATM band only.
    Before: KITE_LIVE when ANY one quote in the 41-strike window was <= 120 s old, so one fresh far-OTM quote made a
    chain with stale ATM quotes look live. Now: KITE_LIVE only when the market is open, no rebuild has failed and
    every CE and PE leg of ATM +-ATM_BAND_STEPS is <= LIVE_MAX_AGE_SECONDS old; KITE_STALE otherwise (in session);
    KITE_CLOSED out of session. A leg without a Kite timestamp counts as stale (fail closed)."""
    step, atm = chain.get("strike_step"), chain.get("atm_strike")
    rows, band_ages, band_rows = [], [], 0
    for row in chain.get("strikes") or []:
        legs = {side: {**row[side], "age_seconds": _age(row[side].get("timestamp"), now)} for side in ("CE", "PE")}
        ages = [legs[s]["age_seconds"] for s in ("CE", "PE")]
        row_age = None if None in ages else max(ages)
        rows.append({**row, **legs, "age_seconds": row_age})
        if step and atm is not None and abs(round((row["strikePrice"] - atm) / step)) <= ATM_BAND_STEPS:
            band_rows += 1
            band_ages.append(row_age)
    band_age = max(band_ages) if band_ages and None not in band_ages else None
    if not market_session(now)["is_market_open"]:
        source, reason = SOURCE_CLOSED, "market closed"
    elif refresh_error:
        source, reason = SOURCE_STALE, f"served while its rebuild failed: {refresh_error}"
    elif not band_rows or band_age is None:
        source, reason = SOURCE_STALE, f"an ATM +-{ATM_BAND_STEPS} leg has no Kite quote timestamp"
    elif band_age > LIVE_MAX_AGE_SECONDS:
        source, reason = SOURCE_STALE, f"oldest ATM +-{ATM_BAND_STEPS} quote is {band_age:.0f} s old (limit {LIVE_MAX_AGE_SECONDS} s)"
    else:
        source, reason = SOURCE_LIVE, None
    return {**chain, "strikes": rows, "source": source,
            "freshness": {"band_steps": ATM_BAND_STEPS, "band_rows": band_rows, "band_age_seconds": band_age,
                          "max_age_seconds": LIVE_MAX_AGE_SECONDS, "judged_at": now.isoformat(), "reason": reason}}


def index_row(sym: str, display: str, q: dict) -> dict:
    """One index row of the index list from its Kite quote (``q`` empty: no price, every figure None)."""
    last, prev = q.get("last_price"), (q.get("ohlc") or {}).get("close")
    ts = kite_time(q.get("timestamp") or q.get("last_trade_time"))
    change = round(last - prev, 2) if last is not None and prev else None
    return {"symbol": sym, "name": display, "last": last, "change": change,
            "percent_change": round(change / prev * 100, 2) if change is not None else None,
            "open": (q.get("ohlc") or {}).get("open"), "high": (q.get("ohlc") or {}).get("high"),
            "low": (q.get("ohlc") or {}).get("low"), "previous_close": prev, "timestamp": ts.isoformat() if ts else ""}


def other_index_names(symbols: dict, names: dict) -> dict[str, tuple[str, str]]:
    """T-3660 (owner 16 Nov 2026: "FINNIFTY, MIDCPNIFTY, SENSEX and the other recorded indices are nowhere visible"):
    {Kite quote name: (F&O root, spot name)} of every recorded index (shared.contracts.kite_names, the one home) that
    is not one of the option indices this service serves a chain for (``symbols``), in kite_names order."""
    return {f"{INDEX_EXCHANGE.get(root, 'NSE')}:{spot}": (root, spot) for root, spot in INDEX_SPOT_NAMES.items()
            if root not in symbols and f"{INDEX_EXCHANGE.get(root, 'NSE')}:{spot}" not in names}


def label_indices(payload: dict, now: datetime, refresh_error: str | None = None) -> dict:
    """T-1175 / T-1267: each index row's age and label judged NOW from its own Kite timestamp (a row served from the
    cache ages honestly), the payload KITE_LIVE only when every row is live and no rebuild has failed, and ``as_of`` =
    the newest row's Kite timestamp. Out of session every label is KITE_CLOSED."""
    live = market_session(now)["is_market_open"]

    def judged(row: dict) -> dict:
        age = _age(row.get("timestamp"), now)
        source = (SOURCE_CLOSED if not live else
                  SOURCE_LIVE if age is not None and age <= LIVE_MAX_AGE_SECONDS else SOURCE_STALE)
        return {**row, "age_seconds": age, "source": source}

    rows = [judged(row) for row in payload.get("indices") or []]
    # T-3660: the other recorded indices (no option chain served) are labelled row by row the same way, but never decide
    # the payload's label: the engines and gates read only the option indices (``indices``)
    others = [judged(row) for row in payload.get("other_indices") or []]
    stamps = [s for s in (kite_time(r.get("timestamp")) for r in rows) if s]
    if not live:
        source = SOURCE_CLOSED
    elif refresh_error or not rows or any(r["source"] != SOURCE_LIVE for r in rows):
        source = SOURCE_STALE
    else:
        source = SOURCE_LIVE
    return {**payload, "source": source, "indices": rows, "other_indices": others,
            "as_of": max(stamps).isoformat() if stamps else None, "judged_at": now.isoformat()}


class InsightData:
    def __init__(self, kite: KiteClient, ttl: float = 3.0):
        self.kite = kite
        self.ttl = ttl
        self.symbols, self.constituents = _instrument_config()
        self._cache: dict[str, tuple[float, object]] = {}
        self._built_wall: dict[str, datetime] = {}           # T-1690: IST wall time each cached build was made
        self._locks: dict[str, asyncio.Lock] = {}
        self._refresh_tasks: dict[str, asyncio.Future] = {}               # T-951: background chain rebuilds
        self._refresh_errors: dict[str, tuple[float, str]] = {}
        self._recorded: dict[str, tuple[float, object]] = {}   # T-1954: chain key -> (monotonic, build) of the Recorder
        self._read_at: dict[str, float] = {}                    # T-1954: chain key -> monotonic time of its last read
        self._prev_oi: dict[tuple[str, str], int | None] = {}   # (session_date, token) -> previous session's closing OI
        self._prev_oi_tasks: dict[str, asyncio.Task] = {}
        self._engine_client: httpx.AsyncClient | None = None   # T-3510: ONE engine client, closed by aclose()
        # T-526 / T-1967: the Kite option-quote fetches in flight (single_flight: a reader joins the ones covering its
        # misses and starts ONE for the rest; a fetch takes later readers' misses until it picks its batch)
        self._optquote_flights = SingleFlight(OPTION_QUOTE_FETCH_MAX)
        self._optquote_failed: tuple[float, KiteError] | None = None
        self._optquote_wanted: dict[str, tuple[float, dict]] = {}   # T-1295: symbol -> (last asked, instrument row)
        self._optquote_wall: dict[str, datetime] = {}   # G3 #4: IST wall time each cached option-quote body was fetched
        self._engine_down_until = 0.0                          # T-1314: monotonic time before which the engine is skipped
        self._engine_backoff_s = 0.0                           # T-3864: the wait the current skip was logged with
        # T-1314: tokens -> {token: tick} from the signal engine; None (REST only) when no acceptable engine URL is set
        self.engine_ticks = self._engine_ticks if engine_base() else None
        self.tape = QuoteTape.from_env()   # T-827: live option quotes recorded for the off-hours replay (off by default)
        # T-1148: /quotes for instruments the stream does not answer: the last Kite REST body per name (served, with its
        # own timestamp, while ONE background refresh runs) and the refreshes in flight
        self._rest_bodies: dict[str, tuple[float, dict]] = {}
        self._rest_wall: dict[str, datetime] = {}   # T-1716: IST wall time each held REST body was fetched
        self._rest_flights = SingleFlight()   # T-1967: the same single-flight rule as the option quotes
        self._rest_missing: dict[str, float] = {}   # T-2194: name -> monotonic time Kite last answered nothing for it
        # T-1928 (live 25 Oct: the first Dashboard /quotes after each restart waited 1.3-1.4 s on Kite off-market): the
        # bodies fetched after the close that began the current quiet spell are kept on disk and reloaded on the first
        # read, so a restart off-market answers from them; in session nothing is written or reloaded
        cache_dir = getattr(kite, "cache_dir", None)
        self._rest_file = Path(cache_dir) / REST_QUOTES_FILE if cache_dir else None
        self._rest_loaded = self._rest_file is None
        self._nse_index_src: object = None
        self._nse_index: dict[str, int] = {}
        self.quote_counts = {"stream_live": 0, "stream_quiet": 0, "rest": 0, "pending": 0,   # /health: who answered
                             "engine_slow": 0, "engine_failed": 0}   # T-3067: engine reads that skipped the stream
        self._last_session_day: str | None = None            # T-1086: IST day the cache below belongs to
        self._last_session_rows: dict[str, dict] = {}        # symbol -> last completed session's move (that day)
        self._last_session_failed: dict[str, tuple[float, str]] = {}   # symbol -> (monotonic, reason)
        self._last_session_task: asyncio.Future | None = None
        self._last_session_loaded = False                    # T-2343: a load finished once (readers stop waiting)
        self._evict_logged: dict[str, date] = {}             # T-4076: cache -> IST day its first eviction was logged

    async def _cached(self, key: str, build, serve_stale: float = 0.0, refresh_on_read: bool = True):
        """``build()`` cached for the TTL, one build at a time per key. With ``serve_stale`` (T-951), an expired value
        younger than that many seconds is returned at once and ONE background rebuild is started, so a reader never
        waits for Kite; older (or nothing cached) waits for the build as before. T-1748: a value built once the bars
        of the quiet spell were final (``build_is_final``) is served with no rebuild at all. T-1954: with
        ``refresh_on_read`` False (a chain the Recorder rebuilds on its schedule) the served read starts no rebuild."""
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        if hit and serve_stale > 0 and time.monotonic() - hit[0] < serve_stale:
            if refresh_on_read and not build_is_final(self._built_wall.get(key), shared.session.settled_since(datetime.now(IST))):
                self._refresh_in_background(key, build)
            return hit[1]
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < self.ttl:
                return hit[1]
            value = await build()
            self._store(key, value)
            return value

    def _refresh_in_background(self, key: str, build) -> None:
        """At most one rebuild per key in flight; a failed rebuild is retried after the TTL (one Kite try per TTL),
        and its error is reported on what is served (refresh_error) until a build succeeds."""
        task = self._refresh_tasks.get(key)
        if task is not None and not task.done() and task.get_loop() is asyncio.get_running_loop():
            return
        failed = self._refresh_errors.get(key)
        if failed and time.monotonic() - failed[0] < self.ttl:
            return

        async def run():
            async with self._locks.setdefault(key, asyncio.Lock()):
                hit = self._cache.get(key)
                if hit and time.monotonic() - hit[0] < self.ttl:
                    return                                # a blocking reader rebuilt it meanwhile
                try:
                    value = await build()
                except Exception as exc:  # noqa: BLE001 — reported on the served value, never raised into a reader
                    self._refresh_errors[key] = (time.monotonic(), f"{type(exc).__name__}: {exc}"[:200])
                    return
                self._store(key, value)

        self._refresh_tasks[key] = asyncio.ensure_future(run())

    def _store(self, key: str, value) -> None:
        self._cache[key] = (time.monotonic(), value)
        self._built_wall[key] = datetime.now(IST)
        self._refresh_errors.pop(key, None)
        if key.startswith("chain:"):
            self._bound_chains(key)

    def _bound_chains(self, keep: str) -> None:
        """T-4076: at most MAX_HELD_CHAINS chain keys across the build cache and its marks (_cache, _built_wall,
        _refresh_errors, _recorded, _read_at, _locks, _refresh_tasks), least recently used first (the newest of its
        build, read and record times). ``keep`` (the chain being stored or read) and a chain whose lock is held or whose
        rebuild is running are never dropped; a dropped chain is built from Kite again when read."""
        marks = (self._cache, self._built_wall, self._refresh_errors, self._recorded, self._read_at, self._locks,
                 self._refresh_tasks)
        keys = {k for held in marks for k in held if k.startswith("chain:")}
        if len(keys) <= MAX_HELD_CHAINS:
            return

        def used(k: str) -> float:
            return max((self._cache.get(k) or (0.0,))[0], self._read_at.get(k, 0.0), (self._recorded.get(k) or (0.0,))[0])

        def busy(k: str) -> bool:
            lock, task = self._locks.get(k), self._refresh_tasks.get(k)
            return k == keep or (lock is not None and lock.locked()) or (task is not None and not task.done())
        dropped = 0
        for k in sorted(keys, key=used):
            if len(keys) - dropped <= MAX_HELD_CHAINS:
                break
            if busy(k):
                continue
            for held in marks:
                held.pop(k, None)
            dropped += 1
        if dropped:
            self._evicted("chains", "Held option chains reached their bound (%d): the least recently used leave memory "
                          "and are built from Kite again when read", MAX_HELD_CHAINS)

    def _evicted(self, cache: str, message: str, *args) -> None:
        from market_data.memory_budget import note_eviction
        note_eviction(self._evict_logged, cache, datetime.now(IST).date(), message, *args)

    def memory_entries(self) -> dict[str, int]:
        """T-4076: the held chains, option-quote bodies and /quotes REST bodies, in the units of memory_budget."""
        return {"chains": sum(1 for k in self._cache if k.startswith("chain:")),
                "option_quotes": len(self._optquote_wall), "rest_quotes": len(self._rest_bodies)}

    def _serve_window(self, key: str, in_session: float, *, options: bool = False) -> float:
        """How old an expired build may be and still answer a reader at once (one background rebuild replaces it).
        T-1690 / T-1701 (live Sat 24 Oct: OI analytics NIFTY 2.6 s and the index list ~1 s on every Options or Dashboard
        open): off-market nothing rebuilds the cache every minute (the recorder runs in session only), so each read past
        the in-session window waited for a full Kite rebuild of values that cannot change until the next pre-open. A
        build made after the close that began the current quiet spell is served whatever its age; its labels and ages
        are still judged on every read from its own Kite timestamps, and the background rebuild is the same one read
        as before (no extra Kite call). In session, pre-open, or on an unverified day: ``in_session`` seconds.
        T-3263 (live 11 Nov ~09:00: option-context 2.4 s): an option chain (``options``) reads the options' quiet rule
        (shared.session.options_quiet_since): options have no pre-open, so yesterday's chain is held, labelled
        KITE_CLOSED, until the F&O open instead of each read waiting for a Kite build from the 09:00 pre-open."""
        rule = shared.session.options_quiet_since if options else shared.session.quiet_since
        return serve_window(self._built_wall.get(key), in_session, rule(datetime.now(IST)))

    def config(self, symbol: str) -> dict:
        cfg = self.symbols.get(symbol.upper())
        if not cfg:
            raise KiteError(f"Unknown symbol {symbol}", "INVALID")
        return cfg

    # ── indices ────────────────────────────────────────────────────────────
    async def indices(self) -> dict:
        """An index list no older than the TTL (waits for the Kite build): the minute recorder's read."""
        return await self._cached("indices", self._build_indices)

    async def indices_served(self) -> dict:
        """The HTTP readers' index list (T-1267). 21 Oct session: every request past the 3 s TTL rebuilt the list inline
        and queued for the shared quote budget (p50 1.7 s, p95 5.2 s). Now an expired list is answered at once while ONE
        background rebuild runs (the chain's T-951 pattern). T-2752 (perf probe 5 Nov: /api/market/indices over its 500 ms
        budget): the window was 30 s while the minute Recorder builds the list every 60 s, so a read 30-60 s after its
        build (or after a late pass) waited for an inline Kite build (indices + VIX + 50 constituents, one /quote call
        behind the shared budget); option-context waited on it too. The window is now the chain's: LIVE_MAX_AGE_SECONDS. Each row's age and label
        are judged now from its own Kite timestamp (label_indices), ``as_of`` is the newest row's Kite timestamp and
        ``cache_age_seconds`` / ``served_stale`` / ``refresh_error`` say how old the build is, so stale is never live."""
        payload = await self._cached("indices", self._build_indices,
                                     serve_stale=self._serve_window("indices", LIVE_MAX_AGE_SECONDS))
        hit = self._cache.get("indices")
        age = round(time.monotonic() - hit[0], 1) if hit and hit[1] is payload else None
        failed = self._refresh_errors.get("indices")
        labelled = label_indices(payload, datetime.now(IST), failed[1] if failed else None)
        return {**labelled, "cache_age_seconds": age, "refresh_error": failed[1] if failed else None,
                "served_stale": age is not None and age >= self.ttl}

    async def _build_indices(self) -> dict:
        names = {cfg["zerodha_symbol"]: (sym, cfg.get("display_name", sym)) for sym, cfg in self.symbols.items()}
        other = other_index_names(self.symbols, names)
        # T-3067 (6 Nov: NSE:NIFTY 50 + 54 names went through a Kite REST quote every 11-15 s): stream first, the /quotes
        # way (T-1148); only the names the stream does not answer go to the one Kite REST read, fresh as before
        # T-3660: the other recorded indices ride on the same one read (no extra Kite call); a name Kite does not answer
        # leaves its row without a price (the screen says "not recorded") and never decides the payload's label
        wanted = list(names) + [VIX] + self.constituents + list(other)
        streaming = self.engine_ticks is not None and time.monotonic() >= self._engine_down_until
        quotes = await self._stream_quotes(wanted) if streaming else {}   # no engine: not even the NSE dump is read
        rest = [n for n in wanted if n not in quotes]
        if rest:
            quotes.update(await self.kite.quote(rest))
        now = datetime.now(IST)
        # T-1175: each index row carries its own age and label (the Orchestrator's Insight adapter reads the NIFTY row's
        # own `source` first); before, every row took the label of the freshest one. label_indices sets age_seconds and
        # source (also again on every served read, T-1267).
        rows = [index_row(sym, display, quotes.get(inst) or {}) for inst, (sym, display) in names.items()]
        other_rows = [index_row(sym, display, quotes.get(inst) or {}) for inst, (sym, display) in other.items()]
        v = quotes.get(VIX) or {}
        v_last, v_prev = v.get("last_price"), (v.get("ohlc") or {}).get("close")
        v_chg = round(v_last - v_prev, 2) if v_last is not None and v_prev else None
        adv = dec = 0
        for inst in self.constituents:
            q = quotes.get(inst) or {}
            last, prev = q.get("last_price"), (q.get("ohlc") or {}).get("close")
            if last is not None and prev:
                adv += last > prev
                dec += last < prev
        # T-1175: the payload is KITE_LIVE only when EVERY index row is live (before: when any one was): label_indices.
        return label_indices({"source": None, "provider": "KITE", "indices": rows, "other_indices": other_rows,
                              "vix": {"current": v_last, "change": v_chg,
                                      "percent_change": round(v_chg / v_prev * 100, 2) if v_chg is not None else None},
                              "breadth": {"advances": adv, "declines": dec, "ratio": round(adv / dec, 2) if dec else None,
                                          "constituents_quoted": sum(1 for i in self.constituents if i in quotes)},
                              "built_at": now.isoformat()}, now)

    async def last_sessions(self, now: datetime | None = None, wait: float = LAST_SESSION_WAIT) -> dict[str, dict]:
        """T-1086: per index symbol {"last_session": {...} | None, "last_session_reason": str | None}: the move of the
        latest COMPLETED session (before last_session_boundary) from the two most recent Kite daily candle closes.
        Before the open Kite's quote has last_price == ohlc.close, so the live change reads 0.00; this carries the
        previous move.
        Load bound: one daily-candle call per index per IST day (through the shared Kite client and its T-1173 candle
        cache), run as ONE background task; a request waits at most ``wait`` seconds for it, never queues on Kite. A
        failed symbol is retried after LAST_SESSION_RETRY seconds, not on every request. Unknown = None with a reason."""
        today = last_session_boundary((now or datetime.now(IST)).astimezone(IST))
        day = today.isoformat()
        if self._last_session_day != day:
            self._last_session_day, self._last_session_rows, self._last_session_failed = day, {}, {}
        wanted = [s for s in self.symbols if s not in self._last_session_rows]
        retry_due = [s for s in wanted if time.monotonic() - self._last_session_failed.get(s, (-1e9, ""))[0]
                     >= LAST_SESSION_RETRY]
        task = self._last_session_task
        running = task is not None and not task.done() and task.get_loop() is asyncio.get_running_loop()
        if retry_due and not running:
            task = self._last_session_task = asyncio.ensure_future(self._load_last_sessions(day, today, retry_due))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never an unretrieved exception
            running = True
        # T-2343 (live 29 Oct 23:33: /api/market/indices 2.2 s for 15 min): a retry of a failed symbol, or the load after
        # the close moved the boundary, queued behind the busy Kite history budget (after-close jobs), and every index
        # read waited the full ``wait`` for it. Only this process's very first load is waited for now; later loads answer
        # at once with each row's reason ("being loaded" / the failure) until they land.
        if running and wait > 0 and not self._last_session_loaded:
            await asyncio.wait({task}, timeout=wait)
        out = {}
        for symbol in self.symbols:
            if symbol in self._last_session_rows:
                out[symbol] = {"last_session": self._last_session_rows[symbol], "last_session_reason": None}
            elif symbol in self._last_session_failed:
                out[symbol] = {"last_session": None, "last_session_reason": self._last_session_failed[symbol][1]}
            else:
                out[symbol] = {"last_session": None,
                               "last_session_reason": "previous session is being loaded from Kite daily candles"}
        return out

    async def keep_last_sessions_held(self, period: float = LAST_SESSION_RETRY, clock=None) -> None:
        """T-1086 root cause (live Sat 24 Oct 07:45): the off-market fallback reads daily candles this service holds,
        but nothing put them there. The day's one daily-candle read ran only when a reader asked for the index list,
        and a session's day candle counts as complete (storable) only after IST midnight, so Friday's candle could
        reach the disk cache only between midnight and Kite's morning token expiry, and only if a reader happened to
        ask then. This background loop makes that read on its own: once per IST day (the ``last_sessions`` bound, one
        call per index; a refused login is retried every ``period`` seconds without a Kite call while the rejected
        token is skipped), so the completed sessions are on disk (``history_days.sqlite3``) before the token expires
        and survive a restart. A failure is recorded per symbol by ``last_sessions`` itself, never raised here."""
        while True:
            await self.last_sessions(clock() if clock else None, wait=0)   # ``clock``: a test's fixed time
            task = self._last_session_task
            if task is not None and not task.done():
                await asyncio.wait({task})
            await asyncio.sleep(period)

    async def last_session_indices(self, live_error: str, now: datetime | None = None) -> dict | None:
        """T-1086: the index list when the live Kite read fails OUT OF SESSION: each row is the last completed
        session's close and move (``last_session``), stamped at that session's close and labelled KITE_LAST_SESSION,
        never live. None in session (the live failure stands) or when no index has a last session."""
        now = (now or datetime.now(IST)).astimezone(IST)
        if market_session(now)["is_market_open"]:
            return None
        moves = await self.last_sessions(now)
        sched = shared.session.load()
        rows = []
        for symbol, cfg in self.symbols.items():
            move = (moves.get(symbol) or {}).get("last_session")
            if not move:
                continue
            day = date.fromisoformat(move["date"])
            close = sched.close_time(day, "CM_CAS") or dtime(0, 0)
            rows.append({"symbol": symbol, "name": cfg.get("display_name", symbol), "last": move["close"],
                         "change": move["change"], "percent_change": move["change_pct"],
                         "previous_close": move["previous_close"], "open": None, "high": None, "low": None,
                         "timestamp": datetime.combine(day, close, tzinfo=IST).isoformat(), "source": SOURCE_LAST_SESSION,
                         "last_session": move, "last_session_reason": None})
        if not rows:
            return None
        return {"source": SOURCE_LAST_SESSION, "provider": "KITE", "indices": rows,
                "as_of": max(r["timestamp"] for r in rows), "judged_at": now.isoformat(), "live_error": live_error[:200],
                "basis": "last completed session's close from Kite daily candles (market closed, no live Kite read)"}

    async def _load_last_sessions(self, day: str, today: date, symbols: list[str]) -> None:
        start, end = completed_days(today, LAST_SESSION_LOOKBACK_DAYS)   # completed days only: a stable cache key
        for symbol in symbols:
            token = self.symbols[symbol].get("zerodha_token")
            try:
                if not token:
                    raise KiteError(f"no Kite instrument token configured for {symbol}", "MISSING")
                candles = await self.kite.historical(token, "day", start, end, oi=False)
                move, reason = last_session_move(candles, today)
                # Live Thu 5 Nov 01:37 (app 71f034586): Kite's daily candles answered without the 4 Nov candle, so the
                # day's one read kept 3 Nov as the "last session" until the next boundary, and the GIFT NIFTY basis
                # (needs the previous session) said NO_BASIS. Only the exchange's previous session is the last
                # session: a shorter answer is a failure, asked again after LAST_SESSION_RETRY (the existing bound).
                expected = shared.session.previous_session(today).isoformat()
                if move and move["date"] < expected:
                    move, reason = None, (f"Kite daily candles hold sessions through {move['date']} only, not the last "
                                          f"session {expected}; asked again in {int(LAST_SESSION_RETRY)} s")
            except Exception as exc:  # noqa: BLE001 — reported as the row's reason, never raised into a reader
                move, reason = None, f"Kite daily candles unavailable: {exc}"[:200]
                # T-1086 (live Sat 24 Oct: Kite login expired, the cards said 'Not available' while /charts showed
                # Friday from cached candles): the completed daily candles this service already holds still answer
                cache = getattr(self.kite, "candle_cache", None)
                if token and cache is not None:
                    try:
                        held_move, _ = last_session_move(await cache.held(token, "day", start, end, False), today)
                    except Exception as held_exc:  # noqa: BLE001 — the cache is a fallback; the reason says why
                        held_move, reason = None, f"{reason}; candle cache unreadable: {held_exc}"[:200]
                    # Live Sat 24 Oct (second check): only the exchange's previous session is the last session. A
                    # cache holding days only through an earlier session would present Wed as 'last session' on Sat.
                    expected = shared.session.previous_session(today).isoformat()
                    if held_move and held_move["date"] == expected:
                        move = {**held_move, "source": LAST_SESSION_HELD_SOURCE}
                    elif held_move:
                        reason = (f"{reason}; the candle cache holds sessions through {held_move['date']} only, "
                                  f"not the last session {expected}")[:200]
                    elif "candle cache" not in reason:
                        reason = f"{reason}; the {expected} daily candle is not in the candle cache"[:200]
            if self._last_session_day != day:
                return                                    # the IST day rolled while loading; the next read reloads
            if move:
                self._last_session_rows[symbol] = move
                self._last_session_failed.pop(symbol, None)
            else:
                self._last_session_failed[symbol] = (time.monotonic(), reason)
        self._last_session_loaded = True

    def _source(self, stamps) -> str:
        return self._judged(stamps)[0]

    def _judged(self, stamps, now: datetime | None = None) -> tuple[str, dict]:
        """(label, freshness block) of option quotes from the newest Kite stamp among ``stamps``, judged now.
        T-4011 (live 17 Nov 2026, found with T-4006: index option signals dropped as 'not a live feed (KITE_CLOSED)'
        in the middle of the session): every quote that was not live was labelled KITE_CLOSED, so in session a quote
        over LIVE_MAX_AGE_SECONDS old (a thin contract that has not traded for two minutes) said the market was shut.
        Now, as the chain and the index list already do (label_chain, label_indices): KITE_CLOSED only out of the F&O
        session (market_session, the one session owner shared.session); in session an old quote, or one with no Kite
        stamp, is KITE_STALE with its age and the reason. Consumers accept only *_LIVE, so both still fail closed."""
        now = now or datetime.now(IST)
        fresh = [s for s in stamps if s]
        age = round((now - max(fresh)).total_seconds(), 1) if fresh else None
        if not market_session(now)["is_market_open"]:
            source, reason = SOURCE_CLOSED, "market closed"
        elif age is None:
            source, reason = SOURCE_STALE, "no Kite quote timestamp"
        elif age > LIVE_MAX_AGE_SECONDS:
            source, reason = SOURCE_STALE, f"quote is {age:.0f} s old (limit {LIVE_MAX_AGE_SECONDS} s)"
        else:
            source, reason = SOURCE_LIVE, None
        return source, {"age_seconds": age, "max_age_seconds": LIVE_MAX_AGE_SECONDS, "judged_at": now.isoformat(),
                        "reason": reason}

    # ── option chain ───────────────────────────────────────────────────────
    async def contracts(self, symbol: str) -> tuple[list[date], list[dict]]:
        cfg = self.config(symbol)
        return await self._root_contracts(cfg["option_root"], cfg.get("option_exchange") or "NFO")

    async def _root_contracts(self, root: str, exchange: str = "NFO") -> tuple[list[date], list[dict]]:
        """(unexpired expiries, every NFO-OPT CE/PE row) of one option root. 5 Nov (live): every chain build, and from
        now every chain read (chain_key), scanned the whole ~90 000-row NFO list on the event loop for one root; the list
        is now grouped by root once per loaded list (the _option_index rule: rebuilt only when the cached list
        changes). Same rows, same order, same expiries. T-3662: a BSE root's rows come from the Kite BFO list
        (segment BFO-OPT, _exchange_roots), grouped the same way."""
        if exchange == "NFO":
            await self._nfo_options()
            roots = self._roots
        else:
            roots = await self._exchange_roots(exchange)
        expiries, group = roots.get(root, ([], []))
        today = datetime.now(IST).date()
        return [e for e in expiries if e >= today], group

    async def _nfo_options(self) -> None:
        """THE one scan of the NFO instrument list (T-2995: _root_contracts and _option_index each scanned the ~90 000
        rows with the same CE/PE NFO-OPT filter): the option rows grouped by root (``_roots``) and by tradingsymbol
        (``_opt_index``), rebuilt together only when the cached list changes."""
        rows = await self.kite.instruments("NFO")
        if getattr(self, "_roots_src", None) is rows:
            return
        grouped: dict[str, list[dict]] = {}
        by_symbol: dict[str, dict] = {}
        for r in rows:
            if r.get("instrument_type") in ("CE", "PE") and r.get("segment") == "NFO-OPT":
                grouped.setdefault(r.get("name"), []).append(r)
                if r.get("tradingsymbol"):
                    by_symbol[r["tradingsymbol"]] = r
        self._roots = {name: (sorted({date.fromisoformat(r["expiry"]) for r in group if r.get("expiry")}), group)
                       for name, group in grouped.items()}
        self._opt_index, self._roots_src = by_symbol, rows

    async def _exchange_roots(self, exchange: str) -> dict[str, tuple[list[date], list[dict]]]:
        """T-3662: the option rows of another F&O exchange's list (BFO: SENSEX, BANKEX, SENSEX50) grouped by root, rebuilt
        only when the cached list changes (the _nfo_options rule). Kite list https://api.kite.trade/instruments/BFO
        (read 22 Oct 2026, kite_names.option_exchange): BSE index options are exchange BFO, segment BFO-OPT."""
        rows = await self.kite.instruments(exchange)
        held = getattr(self, "_xroots", {}).get(exchange)
        if held is not None and held[0] is rows:
            return held[1]
        grouped: dict[str, list[dict]] = {}
        for r in rows:
            if r.get("instrument_type") in ("CE", "PE") and r.get("segment") == f"{exchange}-OPT":
                grouped.setdefault(r.get("name"), []).append(r)
        roots = {name: (sorted({date.fromisoformat(r["expiry"]) for r in group if r.get("expiry")}), group)
                 for name, group in grouped.items()}
        self._xroots = {**getattr(self, "_xroots", {}), exchange: (rows, roots)}
        return roots

    async def chain_key(self, symbol: str, expiry: str | None) -> tuple[str, str | None]:
        """(cache key, expiry to build with) of one chain read. 5 Nov 2026 12:30 (live, incident "Market data: Option
        chain" 1.3 s, orchestrator-liquidity p95 2.9 s): decisions' liquidity check asks ``?expiry=<the front expiry>``,
        which was its own key ``chain:NIFTY:2026-11-09`` beside the Recorder's ``chain:NIFTY:`` (expiry None) for the
        SAME chain. That key was never on the Recorder's schedule (served only 30 s, rebuilt by its readers), so a read
        every few minutes waited for an inline Kite build (index + 82 option quotes: two Kite /quote calls, each behind
        ~1.2 s of the shared 0.8/s budget) and every read past the 3 s TTL cost a duplicate build. The front expiry (and
        any non-date expiry, which _build_chain also reads as the front) now maps to the front key: _build_chain picks
        the same expiry either way, so the chain is identical. The mapping is used only while the held front chain (if
        any) is of that expiry, so a held chain of an earlier front is never answered for a later one."""
        sym = symbol.upper()
        if expiry and expiry[:1].isdigit():
            try:
                expiries, _ = await self.contracts(sym)
            except KiteError:
                return f"chain:{sym}:{expiry}", expiry       # the build answers the error as before
            if not expiries or expiry != expiries[0].isoformat():
                return f"chain:{sym}:{expiry}", expiry
            held = self._cache.get(f"chain:{sym}:")
            if held is not None and (held[1] or {}).get("expiry") != expiry:
                return f"chain:{sym}:{expiry}", expiry
        return f"chain:{sym}:", None

    async def instrument_facts(self, symbol: str) -> dict:
        """Contract facts for one underlying straight from Kite's instrument list (R-068: Kite is the source
        of truth; config/instruments.yaml is only a fallback): lot size, strike step, tick size, expiries."""
        symbol = symbol.strip().upper()
        cfg = self.symbols.get(symbol)
        # Indices map to their configured option root; any other name (F&O stocks, T-191) is looked up as an
        # option root in the cached Kite NFO dump itself. Nothing is invented for names Kite does not list.
        exchange = (cfg or {}).get("option_exchange") or "NFO"
        expiries, rows = await self._root_contracts(cfg["option_root"] if cfg else symbol, exchange)
        if not rows and not cfg:
            raise KiteError(f"{symbol} has no option contracts in the Kite NFO instrument list "
                            "(not an F&O underlying, or misspelt)", "MISSING")
        cfg = cfg or {}
        if not expiries:
            raise KiteError(f"No unexpired {symbol} option contracts in the Kite instrument list", "MISSING")
        near = [r for r in rows if r["expiry"] == expiries[0].isoformat()]
        strikes = sorted({float(r["strike"]) for r in near})
        gaps = [round(b - a, 2) for a, b in zip(strikes, strikes[1:]) if b > a]
        step = max(set(gaps), key=gaps.count) if gaps else None    # most common gap = listed strike step
        lots = {int(r["lot_size"]) for r in near if r.get("lot_size")}
        ticks = {float(r["tick_size"]) for r in near if r.get("tick_size")}
        weekdays = sorted({e.strftime("%A") for e in expiries[:6]})
        mismatch = {k: {"kite": v, "config": cfg.get(k)} for k, v in (("lot_size", min(lots) if lots else None),
                                                                        ("strike_step", step))
                    if v is not None and cfg.get(k) is not None and float(cfg.get(k)) != float(v)}
        listed = (getattr(self.kite, "instruments_list", None) or {}).get(exchange) or {}
        return {"symbol": symbol.upper(), "source": "KITE", "fetched_at": (getattr(self.kite, "instruments_fetched_at", None) or {}).get(exchange),
                # G3 #6: the session day of the Kite list these facts come from, and why an older day's list is served
                "list_day": listed.get("day"), "list_fallback_reason": listed.get("fallback_reason"),
                "lot_size": min(lots) if len(lots) == 1 else (sorted(lots) if lots else None),
                "strike_step": step, "tick_size": min(ticks) if ticks else None,
                "expiries": [e.isoformat() for e in expiries[:8]], "nearest_expiry": expiries[0].isoformat(),
                "expiry_weekdays": weekdays, "contracts": len(rows), "config_mismatch": mismatch,
                "configured": bool(cfg)}

    async def option_chain(self, symbol: str, expiry: str | None = None, recorded: bool = False) -> dict:
        """A chain no older than the TTL (waits for the Kite build): the minute recorder's read (``recorded``: T-1954,
        the Recorder then also refreshes this chain at the half-minute while it is read, refresh_read_chains)."""
        key, expiry = await self.chain_key(symbol, expiry)
        build = lambda: self._build_chain(symbol.upper(), expiry)   # noqa: E731 - the one build of this key
        if recorded:
            new = key not in self._recorded
            self._recorded[key] = (time.monotonic(), build)
            if new:
                self._bound_chains(key)
        return await self._cached(key, build)

    def _on_record_schedule(self, key: str) -> bool:
        """T-1954: the Recorder built this chain within the last minute (plus the serve window), so it, not a reader,
        rebuilds it (refresh_read_chains). False when the Recorder is off, stopped or out of session (it records only
        while the market is open): the readers' T-951 background rebuild then applies as before."""
        at = self._recorded.get(key)
        return at is not None and time.monotonic() - at[0] <= RECORD_EVERY + CHAIN_SERVE_STALE

    async def refresh_read_chains(self) -> list[str]:
        """T-1954: the Recorder's half-minute pass. Every chain on its schedule that a reader asked for within
        CHAIN_IN_USE seconds is rebuilt now (all together, as the minute pass builds them, so each lands ~30 s after
        its minute build), through the readers' one background rebuild: a reader joins it, a failure is reported on
        what is served (refresh_error, KITE_STALE) and is retried after the TTL, never raised here. An unread chain
        costs nothing: the Recorder's minute build stays its only build. Returns the keys refreshed."""
        now, done, running = time.monotonic(), [], []
        for key, (_, build) in list(self._recorded.items()):
            read = self._read_at.get(key)
            if read is None or now - read > CHAIN_IN_USE or not self._on_record_schedule(key):
                continue
            self._refresh_in_background(key, build)
            task = self._refresh_tasks.get(key)
            if task is not None and not task.done():
                running.append(task)
            done.append(key)
        # T-2600: the rebuilds run together so their quote reads share the T-1716 batches (one after another, each
        # was its own Kite /quote calls); a rebuild never raises (its error is reported on what is served)
        if running:
            await asyncio.gather(*running)
        return done

    async def option_chain_served(self, symbol: str, expiry: str | None = None) -> dict:
        """The HTTP readers' chain (T-951). 15-16 Oct: every request past the 3 s TTL rebuilt the chain inline (two
        Kite /quote calls through the shared 0.8/s quote budget), so the orchestrator's 5 s read timed out on 56 %
        of requests (p50 5.6 s). Now an expired chain up to CHAIN_SERVE_STALE s old is answered at once while ONE
        background rebuild runs. Freshness stays the reader's judgement from the chain's own Kite quote ``timestamp``
        (unchanged); ``built_at`` / ``cache_age_seconds`` / ``refresh_error`` say how old the build is."""
        key, expiry = await self.chain_key(symbol, expiry)   # 5 Nov: the front expiry asked by date = the front key
        new = key not in self._read_at
        self._read_at[key] = time.monotonic()   # T-1954: a read chain gets the Recorder's half-minute refresh
        if new:
            self._bound_chains(key)   # T-4076: a key read for the first time (its build may fail and never be stored)
        # T-1955 / T-2392 / T-2397 (live 30 Oct: OI analytics FINNIFTY / MIDCPNIFTY 1.4 s in session, every probe): the
        # Recorder's minute pass builds 8 chains through the shared quote budget, so it often ends after the half-minute
        # and skips the refresh; a read 30-90 s after the build then waited for a full inline Kite build. A chain on the
        # Recorder's schedule is now served at once for the schedule's whole window (RECORD_EVERY + CHAIN_SERVE_STALE,
        # the _on_record_schedule bound); past CHAIN_SERVE_STALE the read also starts the ONE background rebuild that
        # replaces the missed refresh. Freshness is still judged on every read from the chain's own Kite quote stamps
        # (label_chain: KITE_STALE past LIVE_MAX_AGE_SECONDS; consumers accept only *_LIVE, so it fails closed).
        on_schedule = self._on_record_schedule(key)
        held = self._cache.get(key)
        missed = held is not None and time.monotonic() - held[0] >= CHAIN_SERVE_STALE
        # 5 Nov 2026 (live: the Desk watch read 3.5 s, decisions' chain reads p95 2.9 s against their 3 s timeout): a
        # chain of a named expiry the Recorder does not build (a later series) is read about once a minute, so its build
        # was always past the 30 s window and every read waited for an inline Kite build. Such a chain is now answered
        # from its last build up to LIVE_MAX_AGE_SECONDS old while ONE background rebuild runs; past that no build could
        # still be live, so the read waits as before. The label is judged on every read from the chain's own Kite quote
        # stamps (KITE_STALE past LIVE_MAX_AGE_SECONDS; consumers accept only *_LIVE), so an old chain is never live.
        # T-2932 (live 5 Nov 09:50-10:03: option-chain reads p95 1.37 s): the front chain fell back to the 30 s window
        # whenever the Recorder's minute pass ran late (busy quote budget mid-morning), the moment it was off its
        # schedule window, so its readers piled inline Kite builds onto that busy budget. Every held chain is now served
        # up to LIVE_MAX_AGE_SECONDS old (the limit past which no build can still be live) while ONE background rebuild
        # runs; the label is still judged on every read from the chain's own Kite stamps.
        window = LIVE_MAX_AGE_SECONDS
        chain = await self._cached(key, lambda: self._build_chain(symbol.upper(), expiry),
                                   serve_stale=self._serve_window(key, window, options=True),
                                   refresh_on_read=not on_schedule or missed)
        hit = self._cache.get(key)
        age = round(time.monotonic() - hit[0], 1) if hit and hit[1] is chain else None
        failed = self._refresh_errors.get(key)
        # T-1175: ages and the label are judged NOW, not frozen at build time: a chain served from the cache whose ATM
        # quotes have aged past the limit, or whose rebuild failed, is KITE_STALE (it said KITE_LIVE before).
        labelled = label_chain(chain, datetime.now(IST), failed[1] if failed else None)
        return {**labelled, "cache_age_seconds": age, "refresh_error": failed[1] if failed else None,
                "served_stale": age is not None and age >= self.ttl}

    async def warm_chains(self) -> dict[str, str | None]:
        """T-1711 / T-1712 (live Sat 24 Oct, after the 15:19 IST deploy): off-market the recorder builds nothing, so the
        first option-chain / OI-analytics read of each symbol after a deploy or restart waited for the whole Kite build
        (NIFTY 1.0 s, BANKNIFTY 2.2 s, FINNIFTY 1.3 s, MIDCPNIFTY 2.5 s; one queued behind the other at the quote
        budget). Start-up builds the served symbols' chains once, concurrently, so their quote reads share the T-1716
        batches (fewer Kite calls than the readers' one-by-one first reads), through the same cache the readers use.
        Only in a quiet spell (shared.session.quiet_since): such a build is then served whatever its age (T-1690); in
        session the minute recorder builds them and a pre-open build would expire before any reader. Returns
        {symbol: None when warmed, else the error}; never raises a build's error."""
        if shared.session.quiet_since(datetime.now(IST)) is None:
            return {}
        symbols = sorted(self.symbols)
        results = await asyncio.gather(*(self.option_chain(s) for s in symbols), return_exceptions=True)
        for result in results:
            if isinstance(result, asyncio.CancelledError):
                raise result
        return {s: (f"{type(r).__name__}: {r}"[:200] if isinstance(r, BaseException) else None)
                for s, r in zip(symbols, results)}

    async def _build_chain(self, symbol: str, expiry: str | None) -> dict:
        cfg = self.config(symbol)
        expiries, rows = await self.contracts(symbol)
        if not expiries:
            raise KiteError(f"No unexpired {symbol} option contracts in the Kite instrument list", "MISSING")
        chosen = date.fromisoformat(expiry) if expiry and expiry[:1].isdigit() else expiries[0]
        if chosen not in expiries:
            raise KiteError(f"{symbol} has no contracts expiring {chosen}", "INVALID")
        contracts = [r for r in rows if r["expiry"] == chosen.isoformat()]
        strikes = sorted({float(r["strike"]) for r in contracts})
        gaps = [round(b - a, 2) for a, b in zip(strikes, strikes[1:]) if b > a]
        step = float(max(set(gaps), key=gaps.count) if gaps else (cfg.get("strike_step") or 50))  # Kite first (R-068)
        index_q = await self._chain_spot_quote(cfg["zerodha_symbol"])
        spot = index_q.get("last_price")
        if not spot:
            raise KiteError(f"No Kite price for {cfg['zerodha_symbol']}", "MISSING")
        atm = atm_strike(spot, step)
        nearest = min(strikes, key=lambda s: abs(s - atm))
        idx = strikes.index(nearest)
        window = strikes[max(0, idx - STRIKES_EACH_SIDE): idx + STRIKES_EACH_SIDE + 1]
        by_key = {(float(r["strike"]), r["instrument_type"]): r for r in contracts if float(r["strike"]) in window}
        exchange = cfg.get("option_exchange") or "NFO"     # T-3662: BFO for a BSE index's chain
        names = [f"{exchange}:{r['tradingsymbol']}" for r in by_key.values()]
        quotes = await self.kite.quote(names)
        # T-2995 (first hour 6 Nov: option-quotes 1,657 ms): the strikes this build just quoted are held as option-quote
        # bodies too, so a liquidity read of one of them is answered from this Kite call instead of waiting on a /quote
        # call of its own on the 1/s budget. Same Kite answer, same freshness rules (_held_quote), no extra Kite call.
        # T-3665 (T-3737 BSE slice): the store serves BSE index contracts too (_bse_option_index, _quote_exchange keys the
        # body by the contract's own exchange), so a SENSEX / BANKEX chain's strikes are held like an NSE chain's
        self._hold_option_bodies(quotes, {r["tradingsymbol"]: r for r in by_key.values()
                                          if quotes.get(f"{exchange}:{r['tradingsymbol']}")})
        stamps = [kite_time(q.get("timestamp") or q.get("last_trade_time")) for q in quotes.values()]
        stamps = [s for s in stamps if s]
        as_of = max(stamps) if stamps else None
        session_day = (as_of or datetime.now(IST)).date().isoformat()
        self._ensure_prev_oi(session_day, [r["instrument_token"] for r in by_key.values()], date.fromisoformat(session_day))
        prev_ready = all((session_day, r["instrument_token"]) in self._prev_oi for r in by_key.values())
        years = years_to_expiry(chosen, as_of, index=is_index(symbol)) if as_of is not None else None

        def _ltp(strike, side):
            inst = by_key.get((strike, side))
            return _num((quotes.get(f"{exchange}:{inst['tradingsymbol']}") or {}).get("last_price")) if inst else None
        # T-2956: one parity-implied spot for this expiry (the ATM call/put pairs), the IV basis of every strike
        iv_spot = parity_spot(((k, _ltp(k, "CE"), _ltp(k, "PE")) for k in window), years, spot) if years else None
        chain_rows = []
        for strike in window:
            row = {"strikePrice": strike, "expiryDate": chosen.isoformat()}
            for side in ("CE", "PE"):
                inst = by_key.get((strike, side))
                q = dict(quotes.get(f"{exchange}:{inst['tradingsymbol']}") or {}) if inst else {}
                if inst:
                    q["_tradingsymbol"] = inst["tradingsymbol"]
                    q["_instrument_token"] = inst["instrument_token"]
                prev = self._prev_oi.get((session_day, inst["instrument_token"])) if inst else None
                row[side] = option_side(q, strike=strike, expiry=chosen, spot=spot, now=as_of, call=side == "CE",
                                        index=is_index(symbol), prev_oi=prev, iv_spot=iv_spot)
            chain_rows.append(row)
        stats = analytics(chain_rows, spot, atm, step)
        lot = next((int(r["lot_size"]) for r in contracts if r.get("lot_size")), None)
        return label_chain({"symbol": symbol, "spot_price": spot, "iv_spot": iv_spot, "atm_strike": atm, "strike_step": step, "lot_size": lot,
                "expiry": chosen.isoformat(), "expiry_list": [e.isoformat() for e in expiries[:6]],
                "pcr": stats["pcr"], "pcr_atm_5": stats["pcr_atm_5"], "max_pain": stats["max_pain"],
                "total_ce_oi": stats["total_ce_oi"], "total_pe_oi": stats["total_pe_oi"],
                "strikes": chain_rows, "source": None, "provider": "KITE",   # source: label_chain (T-1175)
                "timestamp": as_of.isoformat() if as_of else None,
                "built_at": datetime.now(IST).isoformat(),   # T-951: when this chain was built (served from cache)
                "oi_change_status": "READY" if prev_ready else "LOADING (previous-session OI is being fetched)",
                "iv_basis": IV_BASIS if iv_spot is None else {**IV_BASIS, "label": "model IV (spot implied by the at-the-money call/put pairs)",
                                                              "model": "BLACK_SCHOLES_PARITY_SPOT", "iv_spot": iv_spot},
                "_analytics": stats}, datetime.now(IST))

    async def _chain_spot_quote(self, name: str) -> dict:
        """T-3336 / T-3328 (live 12 Nov: option-quotes 978 ms 10:30-10:56 IST, option-context 630 ms 09:23-09:48 IST; the
        Kite quote family's busiest minute 10:35 IST: 26 calls, 21 s waited, longest wait 2.26 s): every chain build asked
        Kite REST for the index spot and only then for the strike window, two /quote calls one after the other on the
        shared 1/s budget each build (Recorder minute pass, half-minute refresh, readers' rebuilds), and every option-quote
        first sight queued behind them. The index list already reads these same index names stream first (T-3067). The
        spot now comes from the engine stream when its tick is LIVE (fresh, at most ENGINE_TICK_MAX_AGE old: in session
        only, so a quiet or stale packet never prices a chain); otherwise Kite REST answers exactly as before."""
        if self.engine_ticks is not None and time.monotonic() >= self._engine_down_until:
            tokens = await self._nse_tokens([name])
            tok = tokens.get(name)
            view = await self._stream_view([tok], "V") if tok is not None else None
            now = datetime.now(IST)
            if view and stream_quote.state(view, tok, now, ENGINE_TICK_MAX_AGE)[0] == stream_quote.LIVE:
                quote = equity_quote(view["ticks"][str(tok)], stream_quote.LIVE, now)
                if quote.get("last_price"):
                    self.quote_counts["stream_live"] += 1
                    return quote
        return (await self.kite.quote([name])).get(name) or {}

    def _ensure_prev_oi(self, session_day: str, tokens: list[str], day: date) -> None:
        self._evict_prev_oi(session_day)
        missing = [t for t in tokens if (session_day, t) not in self._prev_oi]
        if not missing or (session_day in self._prev_oi_tasks and not self._prev_oi_tasks[session_day].done()):
            return
        task = asyncio.create_task(self._load_prev_oi(session_day, missing, day))
        task.add_done_callback(lambda done, d=session_day: self._prev_oi_done(d, done))
        self._prev_oi_tasks[session_day] = task

    def _evict_prev_oi(self, session_day: str) -> None:
        """T-3510: keep only the PREV_OI_DAYS_HELD newest session days (with ``session_day``); drop older days' OI and
        their finished loads (a load still running keeps its day until it ends)."""
        days = sorted({d for d, _ in self._prev_oi} | set(self._prev_oi_tasks) | {session_day}, reverse=True)
        old = set(days[PREV_OI_DAYS_HELD:]) - {session_day}
        if not old:
            return
        for key in [k for k in self._prev_oi if k[0] in old]:
            del self._prev_oi[key]
        for d in [d for d in old if d in self._prev_oi_tasks and self._prev_oi_tasks[d].done()]:
            del self._prev_oi_tasks[d]

    def _prev_oi_done(self, session_day: str, task: asyncio.Task) -> None:
        """T-3510: a previous-OI load that failed is logged (shared.observability's JSON log); the next chain read asks
        again. A cancelled load (shutdown) is not a failure."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            log.warning("insight prev_oi load failed for %s (%s)", session_day, type(exc).__name__,
                        extra={"log_event": "insight_prev_oi_failed",
                               "log_fields": {"session_day": session_day, "error": type(exc).__name__}})

    async def _load_prev_oi(self, session_day: str, tokens: list[str], day: date) -> None:
        """Previous session's closing OI per contract from Kite daily candles (one call per contract, cached).
        T-1711 / T-1713 (live Sat 24 Oct: 164 Kite historical calls in the 20 min after a restart, all from these reads,
        queued at the shared history budget ahead of the chart's reads): the window is whole completed days, so each
        contract's days are held as day pieces on disk and a restart reads them back instead of asking Kite again."""
        start, end = completed_days(day, LAST_SESSION_LOOKBACK_DAYS)   # the same lookback: the last session
        for token in tokens:
            try:
                candles = await self.kite.historical(token, "day", start, end, oi=True)
                self._prev_oi[(session_day, token)] = int(candles[-1][6]) if candles and len(candles[-1]) > 6 else None
            except KiteError:
                return  # retried on the next chain request

    # ── option quotes for single contracts (T-526) ─────────────────────────
    async def option_quote(self, tradingsymbol: str) -> dict:
        """One NFO option contract quoted from Kite, cached for the chain TTL (a batch of one: see option_quotes).
        Unknown or non-option symbols are INVALID (400); nothing is invented for a contract Kite does not list."""
        result = await self.option_quotes([tradingsymbol])
        if result["invalid"]:
            raise KiteError(result["invalid"][0]["reason"], "INVALID")
        if result["missing"]:
            raise KiteError(f"No Kite quote for NFO:{result['missing'][0]}", "MISSING")
        if result["pending"]:
            raise KiteError(f"Kite quote for NFO:{result['pending'][0]} is still being fetched; retry shortly", "PENDING")
        return next(iter(result["quotes"].values()))

    async def _option_index(self) -> dict[str, dict]:
        """tradingsymbol -> NFO-OPT CE/PE instrument row, rebuilt only when the cached instrument list changes."""
        await self._nfo_options()
        return self._opt_index

    async def _bse_option_index(self) -> dict[str, dict]:
        """T-3685 (live 16 Nov: SENSEX/BANKEX lane RETRYs "not an option contract in the Kite NFO instrument list"):
        tradingsymbol -> BFO-OPT CE/PE row of every BSE index root (kite_names.BSE_INDEX_ROOTS), from the Kite BFO list
        (_exchange_roots), rebuilt only when that list changes."""
        roots = await self._exchange_roots("BFO")
        held = getattr(self, "_bse_index", None)
        if held is not None and held[0] is roots:
            return held[1]
        index = {r["tradingsymbol"]: r for root in BSE_INDEX_ROOTS for r in roots.get(root, ([], []))[1]
                 if r.get("tradingsymbol")}
        self._bse_index = (roots, index)
        return index

    async def option_quotes(self, tradingsymbols: list[str], wait: float | None = None) -> dict:
        """Up to MAX_OPTION_QUOTES NFO option contracts with ONE Kite /quote call for every symbol not already cached
        (T-526 batching: the shared quote budget is 1/s). Each symbol is validated against the Kite NFO instrument
        list; an unknown, non-option or expired symbol is listed in `invalid` and never sent to Kite. Every body is
        cached per symbol for OPTION_QUOTE_TTL, and so is a contract Kite returned nothing for (listed in `missing`),
        so neither is re-requested on every read. The leg uses the SAME field names as an option-chain leg.

        Load bound (T-526 re-land, T-1967): every contract is in at most one Kite fetch in flight (single_flight: a call
        joins the fetches covering its misses and starts ONE for the rest; kite.quote batches concurrent fetches into
        one /quote call). A call never queues behind them: it waits at most ``wait`` seconds (OPTION_QUOTE_WAIT) and then answers with what is cached, listing
        the rest in `pending`; the fetch still completes and fills the cache for the next read. A failed fetch is
        remembered for the TTL, so a broken Kite costs one call per TTL, not one per request.
        T-1295 (live 22 Oct: ~50 pending cards, served-stale bodies aging past the 60 s gate): a fetch used to carry only
        the misses of the call that started it, so N callers meant N serial Kite calls on the shared 0.8/s budget. A
        started fetch now refreshes every contract recently asked for that is not fresh (_optquote_batch)."""
        wanted = list(dict.fromkeys(str(s or "").strip().upper() for s in tradingsymbols))
        if len(wanted) > MAX_OPTION_QUOTES:
            raise KiteError(f"At most {MAX_OPTION_QUOTES} contracts per option-quotes call", "INVALID")
        invalid, valid = [], {}
        index = await self._option_index()
        # T-3685: a BSE index contract (SENSEX/BANKEX/SENSEX50) is looked up in the Kite BFO list; the BFO list is read
        # only when such a symbol is asked and not in the NFO list
        bse = (await self._bse_option_index()
               if any(s not in index and s.startswith(BSE_INDEX_ROOTS) for s in wanted) else {})
        today = datetime.now(IST).date()
        for symbol in wanted:
            inst = (index.get(symbol) or bse.get(symbol)) if _TRADINGSYMBOL.match(symbol) else None
            if inst is None:
                invalid.append({"tradingsymbol": symbol, "reason": f"{symbol or '(empty)'} is not an option contract "
                                                                   "in the Kite NFO or BFO instrument list"})
            elif date.fromisoformat(inst["expiry"]) < today:
                invalid.append({"tradingsymbol": symbol, "reason": f"{symbol} expired on {inst['expiry']}"})
            else:
                valid[symbol] = inst
        started = time.monotonic()
        # G3 #4: one schedule read per request. T-3263: NFO option contracts only (_option_index), so the options' quiet
        # rule: no pre-open for options (NSE/FAOP/74970 Annexure FAQ Q5), the held quote answers until the F&O open
        since = shared.session.options_quiet_since(datetime.now(IST))
        live = await self._ws_option_quotes(valid)          # T-1314: live ticks first; REST only for the rest
        rest = {s: inst for s, inst in valid.items() if s not in live}
        asked = time.monotonic()
        for symbol, inst in rest.items():
            self._optquote_wanted[symbol] = (asked, inst)   # T-1295: the next fetch refreshes it, whoever starts it
        deadline = started + (OPTION_QUOTE_WAIT if wait is None else max(0.0, wait))   # the engine read counts too
        misses = [s for s in rest if self._fresh_quote(s, since) is None]
        if misses:
            # T-1967 (live 30 Oct: option-quotes p95 2.0 s, strike probes answered 'pending'): the reader waits only for
            # the fetches in flight that cover its misses plus ONE fetch of its own for what none covers (single_flight).
            # Before, a reader whose misses were not in the running fetch waited for it and only THEN sent its own.
            failed = self._optquote_failed
            failed = failed if failed and time.monotonic() - failed[0] < self._optquote_ttl() else None
            # G3 #4: a recently failed Kite fetch starts no new one; it is raised only when a miss has no recent body to
            # answer with (before: raised even when every miss still had its last quote, e.g. logged out after the close)
            tasks, uncovered = self._optquote_flights.join(misses, None if failed else self._fetch_option_quotes)
            if failed and uncovered and not all(self._recent_quote(s, since) for s in uncovered):
                raise failed[1]
            # T-2194 (live 29 Oct: option-quotes p95 2.0 s for decisions' liquidity reads): a request with something to
            # answer with (a live tick, a cached or a recent body) is answered at once while the fetch runs; it waits
            # only when it has nothing at all (before: it waited for the fetch even when every miss had its last quote)
            answerable = bool(live) or any(self._fresh_quote(s, since) is not None or self._recent_quote(s, since)
                                           for s in rest)
            # T-2893 (live 5 Nov: option-quotes p95 1.4-2.0 s for decisions' liquidity check, budget 500 ms): a set
            # asked again just past the 60 s window (the strike probe revisits every ~75 s) had nothing "recent", so the
            # reader waited for the fetch although every contract had a body seconds past the window. A set whose every
            # contract has a body up to REST_SERVE_STALE_MAX old is answered at once (those contracts in ``pending``,
            # their last bodies in ``stale_quotes``, labelled KITE_STALE with their age) while the ONE fetch started
            # above refreshes them; only a set with a contract never held (a first sight) still waits, as before. While
            # the last fetch failed (cleared by the next good one), the read waits as before: the failure is the answer.
            revisit = (self._optquote_failed is None and bool(rest)
                       and all(self._stale_quote(s, since) for s in rest))
            remaining = deadline - time.monotonic()
            if tasks and not answerable and not revisit and remaining > 0:
                await asyncio.wait(set(tasks), timeout=remaining)   # bounded: never queues behind a slow fetch
                errors = [t.exception() for t in tasks if t.done() and not t.cancelled() and t.exception() is not None]
                if errors and not any(self._fresh_quote(s, since) is not None or self._recent_quote(s, since)
                                      for s in rest):
                    raise errors[0]
        quotes, missing, pending, stale = {}, [], [], {}
        for s in valid:
            if s in live:
                quotes[s] = live[s]
                continue
            body = self._fresh_quote(s, since)
            if body is None:
                # T-792: while the refetch is in flight, answer with the last quote (its timestamp is the truth; the
                # orchestrator rejects one older than its max age) instead of 'pending' on every TTL boundary.
                body = self._recent_quote(s, since)
            if body:
                quotes[s] = body
            elif body is None:
                pending.append(s)
                if old := self._stale_quote(s, since):   # T-2893: the last body, labelled, never as a live quote
                    stale[s] = {**old, "source": SOURCE_STALE, "stale": True,
                                "cache_age_seconds": round(time.monotonic() - self._cache[f"optquote:{s}"][0], 1)}
            else:
                missing.append(s)
        stamps = [kite_time(b.get("timestamp")) for b in quotes.values()]
        source, freshness = self._judged(stamps) if quotes else (None, None)
        return {"source": source, "freshness": freshness, "provider": "KITE", "quotes": quotes,
                "invalid": invalid, "missing": missing, "pending": pending, "stale_quotes": stale}

    async def _engine_ticks(self, tokens: list[int], tier: str = "C") -> dict:
        """The engine's ``/ticks/latest`` body for ``tokens`` (ws state, ticks, which tokens the socket holds); raises on
        any trouble (caller backs off). The read leases the tokens at ``tier`` (C contracts, V page prices), so it is a POST
        with the machine's service token (T-2528); it never calls Kite."""
        base = engine_base()
        if base is None:
            raise OSError("no acceptable SIGNAL_ENGINE_URL")
        if self._engine_client is None or self._engine_client.is_closed:   # T-3510: one client, not one per read
            self._engine_client = httpx.AsyncClient(timeout=ENGINE_TICK_TIMEOUT)
        response = await self._engine_client.post(f"{base}/ticks/latest", headers=service_headers(),
                                                  params={"tokens": ",".join(str(t) for t in tokens), "tier": tier})
        response.raise_for_status()
        body = response.json()
        return body if isinstance(body, dict) else {}

    async def aclose(self) -> None:
        """T-3510: close the one engine client (the app's lifespan calls this at shutdown)."""
        client, self._engine_client = self._engine_client, None
        if client is not None:
            await client.aclose()

    async def _stream_view(self, tokens: list[int], tier: str = "C") -> dict | None:
        """T-1148: THE engine read of both quote routes (/option-quotes and /quotes): one ``/ticks/latest`` call, as a
        view stream_quote.state judges ({"ws", "ticks", "subscribed"}); None when the engine is off, backing off, slow or
        failed (the caller's REST path answers; a failure skips the engine for ENGINE_RETRY s). Never raises."""
        if not tokens or self.engine_ticks is None or time.monotonic() < self._engine_down_until:
            return None
        try:
            asked = sorted(set(tokens))[:ENGINE_TICKS_MAX]
            body = await asyncio.wait_for(self.engine_ticks(asked) if tier == "C" else self.engine_ticks(asked, tier),
                                          ENGINE_TICK_TIMEOUT)
        except Exception as exc:   # noqa: BLE001 - the engine is optional: REST answers, and the engine is skipped a while
            slow = isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException))
            self.quote_counts["engine_slow" if slow else "engine_failed"] += 1
            now, wait = time.monotonic(), ENGINE_SLOW_RETRY if slow else ENGINE_RETRY
            # T-3864 (live 17 Nov 2026: up to 13 identical lines in one millisecond): readers that were already waiting
            # when the engine went slow share the first one's line (their count stays in quote_counts); a failure that
            # lengthens the skip (a slow read, then a failed one: 5 s -> 30 s) is said again with its wait
            first = now >= self._engine_down_until
            if first or wait > self._engine_backoff_s:
                self._engine_backoff_s = wait
                log.info("engine ticks read skipped: %s (stream skipped %.0f s)", type(exc).__name__, wait)
            self._engine_down_until = max(self._engine_down_until, now + wait)
            return None
        body = body if isinstance(body, dict) else {}
        if not isinstance(body.get("ticks"), dict):   # a bare {token: tick} map (older engine): fresh ticks only
            body = {"ticks": body, "ws": {}, "subscribed": None}
        return body

    async def _ws_option_quotes(self, valid: dict[str, dict]) -> dict[str, dict]:
        """T-1314: {symbol: option-quote body} for every contract with a fresh, complete engine tick (stream_quote LIVE
        and a two-sided book); {} when the market is closed (no live tick to serve), the engine is off, backing off, or
        slow. Never raises. This route feeds the decisions gate, so a QUIET contract still goes to Kite REST here:
        approving needs a recent full book or a fresh REST read (T-1148 item 2, fail closed)."""
        if not valid or not market_session()["is_market_open"]:
            return {}
        by_token: dict[int, str] = {}
        for symbol, inst in valid.items():
            tok = str(inst.get("instrument_token") or "")
            if tok.isdigit() and len(by_token) < ENGINE_TICKS_MAX:
                by_token.setdefault(int(tok), symbol)
        view = await self._stream_view(sorted(by_token)) if by_token else None
        if view is None:
            return {}
        ticks, now = view["ticks"], datetime.now(IST)
        out = {}
        for tok, symbol in by_token.items():
            if stream_quote.state(view, tok, now, ENGINE_TICK_MAX_AGE)[0] != stream_quote.LIVE:
                continue
            q = tick_quote(ticks.get(str(tok)))
            if q is None:
                continue
            body = self._option_quote_body(symbol, valid[symbol], q)
            body["feed"] = FEED_WS
            # T-3514: the tick's real best-level quantities (collector full mode) for the options lane's depth check;
            # tick_quote's one-level book carries a placeholder quantity, so only the tick's own numbers are served
            tick = ticks.get(str(tok)) or {}
            for key, src in (("bidQty", "bid_qty"), ("askQty", "ask_qty")):
                qty = tick.get(src)
                if isinstance(qty, (int, float)) and not isinstance(qty, bool) and 0 < qty < float("inf"):
                    body["leg"][key] = qty
            out[symbol] = body
            tape = getattr(self, "tape", None)
            if tape is not None:
                tape.record(body)   # deduplicated by the tape: an unchanged tick writes nothing
        return out

    # ── /quotes: stocks and indices, stream first (T-1148) ─────────────────
    async def _nse_tokens(self, names: list[str]) -> dict[str, int]:
        """"NSE:<tradingsymbol>" -> Kite instrument token from the day's NSE instrument dump (indices included), rebuilt
        only when the cached dump changes; {} when the dump cannot be read (every name then goes to REST)."""
        try:
            rows = await self.kite.instruments("NSE")
        except Exception:   # noqa: BLE001 - no token map: the REST path answers as before
            return {}
        if self._nse_index_src is not rows:
            index: dict[str, int] = {}
            for r in rows:
                tok, sym = str(r.get("instrument_token") or ""), r.get("tradingsymbol")
                if sym and tok.isdigit():
                    index.setdefault(f"NSE:{sym}", int(tok))
            self._nse_index, self._nse_index_src = index, rows
        return {n: self._nse_index[n] for n in names if n in self._nse_index}

    async def _stream_quotes(self, wanted: list[str]) -> dict[str, dict]:
        """T-1148 / T-3067: {name: Kite-/quote-shaped body} of every name the engine stream answers (stream_quote LIVE or
        QUIET), one engine read that also leases them on the stream (tier V); {} when the stream answers none."""
        tokens = await self._nse_tokens(wanted)
        view = await self._stream_view(sorted(set(tokens.values())), "V") if tokens else None
        now = datetime.now(IST)
        quotes: dict[str, dict] = {}
        for name in wanted:
            tok = tokens.get(name)
            kind = stream_quote.state(view, tok, now, ENGINE_TICK_MAX_AGE)[0] if view and tok else None
            if kind is not None:
                quotes[name] = equity_quote(view["ticks"][str(tok)], kind, now)
                self.quote_counts["stream_live" if kind == stream_quote.LIVE else "stream_quiet"] += 1
        return quotes

    async def quotes(self, names: list[str], wait: float | None = None) -> dict:
        """T-1148 (owner 24 Oct: "lets get data from stream as that's more reliable and fast"): the /quotes batch for NSE
        stocks and indices. Every instrument the engine stream answers (stream_quote LIVE, or QUIET: connected, held, no
        update since, labelled "last trade HH:MM") is answered from its packet with NO Kite call; the read also leases
        it on the stream (tier V), so the next read of an instrument outside the universe is answered by the stream too.
        Only the rest go to Kite REST, as ONE background refresh (_rest_quotes): a reader is answered at once from the
        last REST body (its own timestamp; readers judge its age) and waits (at most ``wait`` / OPTION_QUOTE_WAIT
        seconds) only for an instrument it has nothing for yet. Returns {"quotes", "feeds", "pending"}."""
        wanted = list(dict.fromkeys(names))
        quotes = await self._stream_quotes(wanted)
        rest = [n for n in wanted if n not in quotes]
        pending: list[str] = []
        missing: list[str] = []
        if rest:
            # T-2194: the reader waits for Kite only when the stream answered none of its names (before: a batch of 50
            # with names off the stream held its stream answers for the full OPTION_QUOTE_WAIT)
            limit = 0.0 if quotes else (OPTION_QUOTE_WAIT if wait is None else max(0.0, wait))
            got, missing = await self._rest_quotes(rest, limit)
            quotes.update(got)
            pending = [n for n in rest if n not in got and n not in missing]
            self.quote_counts["rest"] += len(got)
            self.quote_counts["pending"] += len(pending)
        feeds = {n: q.get("feed") for n, q in quotes.items()}
        return {"quotes": quotes, "feeds": feeds, "pending": pending, "missing": missing}

    async def _rest_quotes(self, names: list[str], wait: float) -> tuple[dict[str, dict], list[str]]:
        """T-1148: the Kite REST bodies of instruments the stream does not answer, never queued behind Kite: the last body
        of each (within OPTION_QUOTE_SERVE_STALE s, its own Kite timestamp) is answered at once while ONE background
        refresh (kite.quote: shared limiter, batched with the other quote reads) fetches those older than the client's
        QUOTE_CACHE_TTL. The reader waits for that refresh only when it has nothing at all for some name, and at most
        ``wait`` s. A failed refresh with nothing to serve raises its KiteError (the route's 503, as before).
        T-1716 (live Sat 24 Oct: the Dashboard's /quotes waited 1.0-2.0 s on most reads off-market; the stream holds no
        packet from today, so every name goes to REST, and a body older than 60 s counted as nothing held): a body
        fetched after the close that began the current quiet spell is held whatever its age (serve_window, the T-1690
        rule), so off-market no reader waits for Kite. ``cache_age_seconds`` on each body says how old the read is; the
        body keeps Kite's own timestamp, so readers still judge it as old. The background refresh is unchanged.
        T-2194: an expired body (up to REST_SERVE_STALE_MAX s) is answered labelled "stale" while the refresh runs; a
        name Kite answered nothing for is returned in ``missing`` for OPTION_QUOTE_TTL s (before: never held, so every
        read re-asked Kite and waited for it); the reader waits only when it has nothing at all to answer with.
        Returns (bodies, missing names)."""
        # T-3263: /quotes takes NSE stocks and indices only (api.market_quotes), which move from the 09:00 pre-open
        now, since = time.monotonic(), shared.session.quiet_since(datetime.now(IST))
        if not self._rest_loaded:
            self._rest_loaded = True
            await asyncio.to_thread(self._load_rest_bodies, since, now)

        def held_body(n: str, at: float):
            hit = self._rest_bodies.get(n)
            if hit and at - hit[0] < serve_window(self._rest_wall.get(n), OPTION_QUOTE_SERVE_STALE, since):
                return hit
            return None
        def stale_body(n: str, at: float):
            hit = self._rest_bodies.get(n)
            return hit if hit and at - hit[0] < REST_SERVE_STALE_MAX else None

        def kite_missing(n: str, at: float) -> bool:
            marked = self._rest_missing.get(n)
            return marked is not None and at - marked < OPTION_QUOTE_TTL
        held = {n: hit for n in names if (hit := held_body(n, now))}
        stale = {n: hit for n in names if n not in held and (hit := stale_body(n, now))}
        settled = shared.session.settled_since(datetime.now(IST))   # T-1748: a final body is never refetched
        due = [n for n in names if (n not in held and not kite_missing(n, now))
               or (n in held and now - held[n][0] >= QUOTE_CACHE_TTL
                   and not build_is_final(self._rest_wall.get(n), settled))]
        # T-1967: the one single-flight rule (single_flight): join the refreshes covering ``due``, ONE new one for the rest
        tasks = self._rest_flights.join(due, lambda flight: self._fetch_rest(flight.names))[0] if due else []
        answerable = bool(held or stale) or any(kite_missing(n, now) for n in names)
        if tasks and not answerable and wait > 0:
            await asyncio.wait(set(tasks), timeout=wait)
            for task in tasks:
                if task.done() and not task.cancelled() and task.exception() is not None:
                    raise task.exception()
        out, missing, at = {}, [], time.monotonic()
        for n in names:
            if hit := held_body(n, at):
                out[n] = {**hit[1], "feed": FEED_REST, "cache_age_seconds": round(at - hit[0], 1)}
            elif hit := stale_body(n, at):
                out[n] = {**hit[1], "feed": FEED_REST, "cache_age_seconds": round(at - hit[0], 1), "stale": True}
            elif kite_missing(n, at):
                missing.append(n)
        return out, missing

    def _load_rest_bodies(self, since: datetime | None, mono_now: float) -> None:
        """T-1928: reload the kept quiet-spell bodies (only while the market is quiet; a body already held wins)."""
        try:
            rows = quiet_rows(json.loads(self._rest_file.read_text(encoding="utf-8")), since)
        except (OSError, ValueError):
            return   # no file yet, or a torn one: the first read asks Kite as before
        wall_now = datetime.now(IST)
        for name, row in rows.items():
            if name not in self._rest_bodies:
                wall = datetime.fromisoformat(row["wall"])
                self._rest_bodies[name] = (mono_now - max(0.0, (wall_now - wall).total_seconds()), row["body"])
                self._rest_wall[name] = wall

    def _keep_rest_bodies(self, since: datetime) -> None:
        """T-1928: write the bodies of this quiet spell (atomic replace; at most the 2 000 held)."""
        rows = quiet_rows({n: {"wall": self._rest_wall[n].isoformat(), "body": hit[1]}
                           for n, hit in self._rest_bodies.items() if n in self._rest_wall}, since)
        # T-3807 (live 17 Nov: "[Errno 2] ... rest_quotes_quiet.tmp -> rest_quotes_quiet.json" x15): two fetches saved at
        # once through one fixed temporary name; the shared atomic save gives each writer its own
        try:
            write_text_atomic(self._rest_file, json.dumps(rows, separators=(",", ":")))
        except OSError as exc:
            log.warning("quiet_quotes_not_saved error=%s", type(exc).__name__, exc_info=True)

    async def _fetch_rest(self, names: list[str]) -> None:
        raw = await self.kite.quote(names)
        stored, wall = time.monotonic(), datetime.now(IST)
        for n in names:
            if isinstance(raw.get(n), dict):
                self._rest_bodies[n] = (stored, raw[n])
                self._rest_wall[n] = wall
                self._rest_missing.pop(n, None)
            else:
                self._rest_missing[n] = stored   # T-2194: Kite has no quote for it: answered "missing", not re-waited
        if len(self._rest_missing) > 2_000:
            self._rest_missing = {n: at for n, at in self._rest_missing.items() if stored - at < OPTION_QUOTE_TTL}
        since = shared.session.quiet_since(wall)
        if self._rest_file is not None and since is not None and wall >= since:
            await asyncio.to_thread(self._keep_rest_bodies, since)
        if len(self._rest_bodies) > REST_BODIES_MAX:   # bounded: callers asking for a changing set of instruments
            since = shared.session.quiet_since(datetime.now(IST))
            self._rest_bodies = {n: hit for n, hit in self._rest_bodies.items()
                                 if stored - hit[0] < serve_window(self._rest_wall.get(n), REST_SERVE_STALE_MAX,
                                                                   since)}
            if len(self._rest_bodies) > REST_BODIES_MAX:   # held after the close: the newest REST_BODIES_MAX stay
                newest = sorted(self._rest_bodies.items(), key=lambda item: item[1][0], reverse=True)[:REST_BODIES_MAX]
                self._rest_bodies = dict(newest)
                self._evicted("rest_quotes", "Held /quotes bodies reached their bound (%d): the oldest leave memory "
                              "and are asked of Kite again when read", REST_BODIES_MAX)
            # T-4076: the fetch time of a dropped body goes with it (before, one stayed for every name ever asked)
            self._rest_wall = {n: at for n, at in self._rest_wall.items() if n in self._rest_bodies}
            self._rest_wall = {n: w for n, w in self._rest_wall.items() if n in self._rest_bodies}

    def _optquote_batch(self, first: list[str], taken: set[str] = frozenset()) -> list[str]:
        """T-1295: what one fetch refreshes: the misses it collected first (its starter's and those of readers that
        joined it), then every other contract asked for within OPTION_QUOTE_SERVE_STALE seconds that is not fresh
        (another caller's miss, or an expired body being served stale) and that no other fetch in flight covers
        (``taken``, T-1967), most recently asked first, up to OPTION_QUOTE_FETCH_MAX. Contracts nobody asked for in
        that window are forgotten, so a card that left the queue costs nothing."""
        now, since = time.monotonic(), shared.session.options_quiet_since(datetime.now(IST))   # T-3263: options only
        self._optquote_wanted = {s: v for s, v in self._optquote_wanted.items() if now - v[0] < OPTION_QUOTE_SERVE_STALE}
        others = sorted((s for s in self._optquote_wanted
                         if s not in first and s not in taken and self._fresh_quote(s, since) is None),
                        key=lambda s: self._optquote_wanted[s][0], reverse=True)
        head = [s for s in first if s in self._optquote_wanted][:OPTION_QUOTE_FETCH_MAX]
        return head + others[:OPTION_QUOTE_FETCH_MAX - len(head)]

    async def _fetch_option_quotes(self, flight: Flight) -> None:
        """ONE Kite /quote call for the batch _optquote_batch picks when the task starts (so readers that joined the
        flight since it was scheduled are in it; the flight is then closed); every symbol is cached, a contract Kite has
        no quote for as {} (missing)."""
        symbols = flight.close(self._optquote_batch(flight.names, self._optquote_flights.covered(but=flight)))
        insts = {s: self._optquote_wanted[s][1] for s in symbols}
        if not symbols:
            return
        try:
            raw = await self.kite.quote([f"{_quote_exchange(insts[s])}:{s}" for s in symbols])
        except KiteError as exc:
            self._optquote_failed = (time.monotonic(), exc)
            raise
        except Exception as exc:
            self._optquote_failed = (time.monotonic(), KiteError(f"Kite option quote failed ({type(exc).__name__})"))
            raise self._optquote_failed[1] from exc
        self._optquote_failed = None
        tape = getattr(self, "tape", None)
        for body in self._hold_option_bodies(raw, insts).values():
            if body and tape is not None:
                tape.record(body)

    def _hold_option_bodies(self, raw: dict, insts: dict[str, dict]) -> dict[str, dict]:
        """THE store of Kite REST option-quote bodies (the option-quote fetch and, T-2995, every chain build): each
        contract of ``insts`` cached from ``raw`` (Kite's /quote answer keyed "NFO:<symbol>"), a contract Kite has no
        quote for as {} (missing). Returns {symbol: body}."""
        now, wall, held = time.monotonic(), datetime.now(IST), {}
        for s, inst in insts.items():
            q = dict(raw.get(f"{_quote_exchange(inst)}:{s}") or {})
            body = {**self._option_quote_body(s, inst, q, depth=True), "feed": FEED_REST} if q else {}
            self._cache[f"optquote:{s}"] = (now, body)
            self._optquote_wall[s] = wall
            held[s] = body
        if len(self._optquote_wall) > OPTION_QUOTE_HELD_MAX:
            self._drop_unservable_quotes()
        if len(self._optquote_wall) > OPTION_QUOTE_HARD_MAX:
            self._drop_oldest_quotes(keep=held)
        return held

    def _drop_oldest_quotes(self, keep) -> None:
        """T-4076: past OPTION_QUOTE_HARD_MAX held bodies the least recently fetched leave (never one of ``keep``, the
        bodies just stored); a dropped body is 'not cached' to every reader, which asks Kite for it again."""
        extra = len(self._optquote_wall) - OPTION_QUOTE_HARD_MAX
        oldest = sorted((s for s in self._optquote_wall if s not in keep),
                        key=lambda s: self._cache.get(f"optquote:{s}", (0.0,))[0])[:extra]
        for symbol in oldest:
            self._cache.pop(f"optquote:{symbol}", None)
            self._optquote_wall.pop(symbol, None)
        if oldest:
            self._evicted("option_quotes", "Held option-quote bodies reached their bound (%d): the least recently "
                          "fetched leave memory and are asked of Kite again when read", OPTION_QUOTE_HARD_MAX)

    def _drop_unservable_quotes(self) -> None:
        """5 Nov 2026 (live: market-data 445 of 640 MB, +258 MB in the hour; decisions' liquidity check quotes a changing
        set of stock option contracts, ~12 Kite calls a minute of up to 120 contracts each): every option-quote body
        (Kite's five-level depth included) stayed in ``_cache`` for the life of the process, one per contract ever
        asked, although a body past serve_window (_held_quote with REST_SERVE_STALE_MAX, the longest rule any read
        uses: T-2893's labelled stale copy) is never answered again. Those bodies are dropped; every answer is unchanged (a dropped body was already
        'not cached' to every reader), and a body held after the close (served whatever its age) stays."""
        since = shared.session.options_quiet_since(datetime.now(IST))   # T-3263: the option reads' own rule
        for symbol in [s for s in self._optquote_wall if self._held_quote(s, REST_SERVE_STALE_MAX, since) is None]:
            self._cache.pop(f"optquote:{symbol}", None)
            self._optquote_wall.pop(symbol, None)

    def _optquote_ttl(self) -> float:
        return max(self.ttl, OPTION_QUOTE_TTL)

    def _held_quote(self, symbol: str, in_session: float, since: datetime | None):
        """The cached body while younger than ``serve_window`` (G3 #4, the one quiet-market rule of the chain, the index
        list and /quotes): a body fetched after the close that began the current quiet spell holds the last values Kite
        serves until the next pre-open, so it is held whatever its age and never refetched (before: Kite was asked every
        OPTION_QUOTE_TTL s all night, readers waited up to OPTION_QUOTE_WAIT s, and a logged-out Kite turned Friday's
        last quote into an error). The body keeps Kite's own timestamp and its KITE_CLOSED label."""
        hit = self._cache.get(f"optquote:{symbol}")
        if hit and time.monotonic() - hit[0] < serve_window(self._optquote_wall.get(symbol), in_session, since):
            return hit[1]
        return None

    def _recent_quote(self, symbol: str, since: datetime | None = None):
        """An expired quote body still within OPTION_QUOTE_SERVE_STALE seconds, or held after the close (never a
        'missing' {} marker)."""
        return self._held_quote(symbol, OPTION_QUOTE_SERVE_STALE, since) or None

    def _stale_quote(self, symbol: str, since: datetime | None = None):
        """T-2893: a body past OPTION_QUOTE_SERVE_STALE but within REST_SERVE_STALE_MAX (the /quotes T-2194 bound): never
        answered as a quote, only shown labelled stale while its refresh runs, and it spares the reader the wait."""
        return self._held_quote(symbol, REST_SERVE_STALE_MAX, since) or None

    def _fresh_quote(self, symbol: str, since: datetime | None = None):
        """The cached body, {} for a contract Kite has no quote for, None when not cached (or expired)."""
        return self._held_quote(symbol, self._optquote_ttl(), since)

    def _option_quote_body(self, symbol: str, inst: dict, q: dict, depth: bool = False) -> dict:
        """The served option-quote body. ``depth`` (T-1618, REST path only): carry Kite's five-level market depth so the
        quote tape records it (quote_tape.book_depth, T-1344); the WebSocket tick_quote's book is a made-up one-level
        top of book, so that path never passes it."""
        expiry = date.fromisoformat(inst["expiry"])
        stamp = kite_time(q.get("timestamp") or q.get("last_trade_time"))
        q["_tradingsymbol"] = symbol
        strike = float(inst["strike"])
        leg = option_side(q, strike=strike, expiry=expiry, spot=None, now=stamp or datetime.now(IST),
                          call=inst["instrument_type"] == "CE", index=is_index(inst.get("name")))
        return {"source": self._source([stamp]), "provider": "KITE", "timestamp": stamp.isoformat() if stamp else None,
                "tradingsymbol": symbol, "underlying": inst.get("name"), "strike": strike,
                "option_type": inst["instrument_type"], "expiry": expiry.isoformat(),
                "lot_size": int(inst["lot_size"]) if inst.get("lot_size") else None, "leg": leg,
                **({"depth": q["depth"]} if depth and isinstance(q.get("depth"), dict) else {})}

    # ── OI analytics / active strikes / candles ────────────────────────────
    async def oi_analytics(self, symbol: str) -> dict:
        return oi_analytics_from_chain(await self.option_chain(symbol))

    async def active_strikes(self, symbol: str) -> dict:
        return active_strikes_from_chain(await self.option_chain(symbol))

    async def option_candles(self, symbol: str, strike: float | None, option_type: str, interval: str = "5minute") -> dict:
        """The contract's candles of the chain's session (window: ``option_candle_window``)."""
        chain = await self.option_chain(symbol)
        strike = float(strike) if strike else chain["atm_strike"]
        side = option_type.upper()
        expiries, rows = await self.contracts(symbol)
        inst = next((r for r in rows if r["expiry"] == chain["expiry"] and float(r["strike"]) == strike
                     and r["instrument_type"] == side), None)
        if not inst:
            raise KiteError(f"No {symbol} {strike:g} {side} contract for {chain['expiry']}", "MISSING")
        window = option_candle_session(chain.get("timestamp"), datetime.now(IST))
        candles = await self.kite.historical(inst["instrument_token"], interval, window["start"], window["end"], oi=True)
        out = []
        for c in candles:
            stamp = kite_time(c[0])
            out.append({"time": stamp.strftime("%H:%M") if stamp else str(c[0]), "timestamp": stamp.isoformat() if stamp else None,
                        "open": c[1], "high": c[2], "low": c[3], "close": c[4], "volume": c[5],
                        "oi": c[6] if len(c) > 6 else None})
        return {"success": True, "data": {"symbol": symbol, "strike": strike, "option_type": side,
                                          "contract_key": f"{symbol}_{int(strike)}_{side}", "tradingsymbol": inst["tradingsymbol"],
                                          "timeframe": interval.replace("minute", "m"), "candles": out,
                                          "session": window["session"], "session_words": window["session_words"],
                                          "stale_chain": window["stale_chain"],
                                          "indicators": {}, "signals": [], "current_state": {},
                                          "source": chain["source"], "provider": "KITE"}}
