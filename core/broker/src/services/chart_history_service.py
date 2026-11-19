"""Live-chart history: paged Kite candles with a disk cache, server-side indicators and key levels (6 Oct 2026).

User feedback (6 Oct): the Live chart showed at most 1 day; ranges up to MAX and scroll-back are needed, breakout
levels must be clearly marked and more indicators are wanted. One implementation serves all of it:

- Kite historical days per request: the shared cap of core/config/kite_limits.yaml history_max_days (T-1548;
  UNVALIDATED: Kite documents no cap). A longer window is paged server-side, oldest page last. Every page is read
  through the market_data history endpoint (T-1176: market_data is the one Kite REST history gateway; it owns Kite pacing,
  the completed-candle cache and single flight). This module never calls Kite historical itself.
- Display cache: one JSON file per symbol+interval under data/zerodha (the day file is the existing
  candles_{SYMBOL}_day.json kept by candle_sync, same row shape). Only the missing head/tail of a request (and, T-2416,
  a gap inside the newest session) is read, and only from market_data.
- Indicators are assembled here from the one shared implementation (shared/contracts/indicators.py through the
  numpy adapter wilder_indicators.py, T-958; audit C-003) and returned under ``indicators`` aligned to ``candles`` (null where undefined). VWAP is null for indices
  (audit C-002: index candles carry no volume).
- Levels (PDH/PDL/PDC, opening range, fractal swings, 20-day and 52-week high/low) are derived from the candles.

Read-only market data; no orders, no credentials in the payload. Every network call goes through an injectable
client so tests use fakes (never Kite).
"""
from __future__ import annotations

import asyncio
import bisect
import json
import logging
import math
import os
import threading
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)
from typing import Any, Callable

import numpy as np
from shared.observability.step_timing import StepTimer
from shared.contracts import market_data_client
from src.services.chart_stream_tail import DEFAULT_READER, StreamReader, StreamTail, read_stream_tail

from src.services import wilder_indicators as wi

try:  # T-1548: the one Kite history days-per-request cap; by path in a checkout without the mia root (never a copy)
    from shared.contracts.kite_history import HISTORY_MAX_DAYS, close_moved   # T-2636: the one re-adjust rule
    from shared.contracts.kite_history import last_bar_open   # T-2995: market-data's bar grid
except ImportError:  # pragma: no cover - mia root not on sys.path
    import importlib.util as _ilu
    _hspec = _ilu.spec_from_file_location("market_contracts_kite_history",
                                          Path(__file__).resolve().parents[3] / "shared" / "contracts" / "kite_history.py")
    _khist = _ilu.module_from_spec(_hspec)
    _hspec.loader.exec_module(_khist)
    HISTORY_MAX_DAYS = _khist.HISTORY_MAX_DAYS
    close_moved = _khist.close_moved
    last_bar_open = _khist.last_bar_open

_log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
CANDLE_DIR = BROKER_DATA_DIR / "zerodha"

INTERVAL_MINUTES: dict[str, int] = {"minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15,
                                    "30minute": 30, "60minute": 60, "day": 375}
# Most calendar days asked of Kite per historical request, by interval: the shared cap of core/config/kite_limits.yaml
# history_max_days through its one reader shared.contracts.kite_history (T-1548; UNVALIDATED: Kite documents no cap).
KITE_MAX_DAYS: dict[str, int] = dict(HISTORY_MAX_DAYS)
# Ranges the UI offers (calendar days) and the timeframes that make sense for each — Kite keeps intraday
# candles for a limited history, so the long ranges are day candles only.
RANGE_DAYS: dict[str, int] = {"1D": 1, "5D": 7, "1M": 31, "3M": 92, "6M": 183, "1Y": 366, "5Y": 1827, "MAX": 7305}
RANGE_INTERVALS: dict[str, list[str]] = {
    "1D": ["minute", "5minute", "15minute", "60minute"],
    "5D": ["minute", "5minute", "15minute", "60minute", "day"],
    "1M": ["minute", "5minute", "15minute", "60minute", "day"],   # T-4141: the page offers 1m for 1M (60 days of minute candles)
    "3M": ["15minute", "60minute", "day"],
    "6M": ["60minute", "day"],
    "1Y": ["60minute", "day"],
    "5Y": ["day"],
    "MAX": ["day"],
}
MAX_CACHED_ROWS = 80_000          # per symbol+interval file (minute candles: ~ 200 sessions)
# T-2184 / T-2197 (live 29 Oct: candles/history p95 0.8-1.7 s in session while its p50 was ~250 ms): every NEW intraday
# bar rewrote the whole display file (NIFTY 5minute / minute: 11 MB, 80 000 rows; json.dumps ~100 ms of GIL-held CPU on
# the dev host, several times that under load, stalling every read of the server), i.e. once a minute per open minute
# chart and once per 5 minutes per open 5-minute chart, for each symbol. The file is only this service's restart copy
# (the day files, shared with data_fetcher / candle_sync, are still written on every change): a restart reads the tail
# again from the newest bar on disk (missing_windows), so a file a few bars behind loses nothing. An intraday file is now
# written at most once per this many seconds; in between, the merged rows are kept as the parsed copy (remember_cache,
# the T-1714 forming-bar path). Technical bound, no trading value: one 5-minute bar.
INTRADAY_FILE_WRITE_EVERY_S = 300.0
_FILE_WRITTEN: dict[str, float] = {}   # cache file -> monotonic time this process last wrote it
_write_clock = time.monotonic          # the clock of _FILE_WRITTEN (a test replaces it; asyncio keeps the real one)
# T-794: when the cache's tail was last refetched from Kite, per (cache dir, symbol, interval). The chart's 52-week /
# 20-day levels need day candles, and refetching today's day-candle tail on every chart read doubled each read's Kite
# calls (8-11 s per 1D chart on 15 Oct while the shared historical budget was busy).
# Value: (monotonic time, the request's UTC clock) of the last read that asked market_data for the tail.
_TAIL_FETCHED: dict[tuple, tuple[float, datetime]] = {}
# T-1928: how long a chart read waits for its tail top-up (the forming bar, bars closed since the last read) before it
# answers with the closed bars it holds; the top-up then finishes in the background for the next read. UNCALIBRATED
# (a quarter of the server's 500 ms read budget, core/config/ui/perf-budget.json apiP95Ms.broker, for the rest of the read).
TAIL_WAIT_SECONDS = 0.25
# T-4025: inside an open session a read whose cache holds no bar of today waits this long for its top-up before it
# answers the last session marked today_missing. UNCALIBRATED technical bound: one Kite history page took 3-5 s in
# session (T-840, 16 Oct), well under the page's 25 s read timeout (web chart/model.js HISTORY_TIMEOUT_MS).
TODAY_WAIT_SECONDS = 5.0
_TAIL_TASKS: dict[tuple, asyncio.Future] = {}   # one top-up in flight per (cache dir, symbol, interval)
# T-3051: per (cache dir, symbol, interval), the closed_end of the closed-sessions read this process made (one per session)
_CLOSED_DAYS_READ: dict[tuple, datetime] = {}


def _settle_tail_task(task: asyncio.Future) -> None:
    """A background top-up's failure is logged (the next read asks again), never left unretrieved."""
    if not task.cancelled() and task.exception() is not None:
        _log.warning("chart_tail_topup_failed error=%s", type(task.exception()).__name__)
LEVELS_DAY_TAIL_SECONDS = 300.0


def tail_is_final(fetched_at: datetime, now: datetime, interval: str) -> bool:
    """T-1675 (24 Oct, closed market: every Dashboard chart read still asked market_data for the tail, 0.3-0.8 s of the
    0.35-1.5 s read): while prices cannot move (shared.session.quiet_since, the one rule shared with market_data), a
    tail read made once the candles settled already holds the session's final candles, so the next read serves the
    cache and asks nothing. Settled = shared.session.bars_final_at: the F&O close + BAR_SETTLE_SECONDS (the value
    market_data re-reads a just-ended bar after); day candles from the end of the CM post-close session + the same
    settle (it changes day volume). Review 24 Oct: a read at 15:40:03 used to freeze the 15:39 bar and the day candle
    until the next session. T-4169: a read of the evening is provisional until the next morning's settle (see below).
    In session, pre-open, or when the calendar cannot say, the tail is read as before. T-1928:
    a final tail read is also kept next to the cache files (tail_state), so a restart does not read it again."""
    from src.services import market_state_service as ms
    final_at = ms.bars_final_at(now, day_bars=interval == "day")
    if final_at is None or fetched_at < final_at:
        return False
    # T-4169 (live 19 Nov 08:33-09:19: NIFTY 15m closed at 25,220.45 beside the 1m's 25,227.95, the index day candles one
    # session behind): a read made the evening of the session may still hold the pre-auction close (shared.session.
    # day_close_provisional, T-3186: Kite's candle is final from 08:03 next morning). Counting it final froze the
    # provisional bar until the next session opened, so the first read after day_close_settled_at asks again, once.
    return not ms.day_close_provisional(final_at.astimezone(IST).date(), fetched_at)
_file_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()

# T-1928 (live 25 Oct, Sunday: the first chart reads after the 11:36 UTC restart took 1.27-1.28 s, the rest 5-40 ms):
# the tail-read instant (T-1675) and the day's re-adjust check (T-1714) were held in memory only, so after every
# restart each symbol and interval asked market_data / Kite again for candles that could not change. Both are kept in
# one small JSON next to the cache files: {"SYMBOL|interval": {"tail_at": ISO UTC, "readjust_day": "YYYY-MM-DD"}}.
# Only a FINAL tail read is written (in session nothing is, so session reads are unchanged).
TAIL_STATE_FILE = "chart_tail_state.json"
_TAIL_STATE: dict[str, dict[str, dict]] = {}   # cache dir -> the file's rows, read once per process


def _tail_rows(base: str) -> dict[str, dict]:
    rows = _TAIL_STATE.get(base)
    if rows is None:
        try:
            rows = json.loads((Path(base) / TAIL_STATE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = {}
        rows = rows if isinstance(rows, dict) else {}
        _TAIL_STATE[base] = rows
    return rows


def kept_tail_at(base: str, symbol: str, interval: str) -> datetime | None:
    """The kept final tail-read instant of a symbol+interval (UTC), or None."""
    row = _tail_rows(base).get(f"{symbol}|{interval}") or {}
    try:
        at = datetime.fromisoformat(str(row.get("tail_at")))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def kept_readjust_day(base: str, symbol: str, interval: str) -> str | None:
    return (_tail_rows(base).get(f"{symbol}|{interval}") or {}).get("readjust_day")


def keep_tail_state(base: str, symbol: str, interval: str, **fields) -> None:
    """Merge ``fields`` into a symbol+interval's row and write the file (atomic replace; a failed write only logs)."""
    with _locks_guard:
        rows = _tail_rows(base)
        rows[f"{symbol}|{interval}"] = {**(rows.get(f"{symbol}|{interval}") or {}), **fields}
        path = Path(base) / TAIL_STATE_FILE
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, separators=(",", ":"), sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            _log.warning("chart_tail_state_not_kept error=%s", exc)


# Copy of shared/contracts/kite_session.py::response_session_expired (the server is standalone and does not import the
# shared package). tests/test_chart_history_service.py asserts both copies agree; change both (T-763).
def response_session_expired(response: Any) -> bool:
    """True when a failed response means the Kite session must be renewed: Kite's 401/403, or the shared Insight
    gateway's HTTP 503 with body status TOKEN_EXPIRED."""
    code = getattr(response, "status_code", None)
    if code in (401, 403):
        return True
    if not code or code == 200:
        return False
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - a non-JSON body cannot carry the gateway's status field
        return False
    return isinstance(body, dict) and body.get("status") == "TOKEN_EXPIRED"


class KiteHistoryError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ----------------------------------------------------------------------------- symbols

# T-916 (owner 17 Oct: "No Kite instrument token for 'MIDCPNIFTY'"): index names come from the ONE map,
# shared/contracts/kite_names.py (T-905). The chart's own three-entry token map missed MIDCPNIFTY and SENSEX and sent
# them to the equity lookup under their F&O root, which Kite's NSE/BSE dump does not list (it lists the spot as
# "NIFTY MID SELECT", segment INDICES). /opt/mia (the mia root) is on PYTHONPATH in the Docker image and in tests; a
# checkout without it loads the same file by path (never a copy).
try:
    from shared.contracts import kite_names as _kite_names
except ImportError:  # pragma: no cover - mia root not on sys.path
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("market_contracts_kite_names",
                                         Path(__file__).resolve().parents[3] / "shared" / "contracts" / "kite_names.py")
    _kite_names = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_kite_names)


def is_index(symbol: str) -> bool:
    """An index in any alias form (NIFTY, "NIFTY 50", MIDCPNIFTY, "NSE:NIFTY BANK", SENSEX ...)."""
    return _kite_names.is_index(symbol)


def index_instrument(symbol: str) -> tuple[str, str] | None:
    """(spot tradingsymbol, exchange) of an index as Kite's instrument dump lists it: MIDCPNIFTY -> ("NIFTY MID
    SELECT", "NSE"), SENSEX -> ("SENSEX", "BSE"); None for anything else."""
    root = _kite_names.index_root(symbol)
    if root is None:
        return None
    return _kite_names.index_spot_name(root), _kite_names.INDEX_EXCHANGE.get(root, "NSE")


def resolve_index_token(symbol: str, api_key: str, access_token: str, *,
                        loader: Callable[[str, str, str], dict[int, dict]] | None = None) -> tuple[int | None, str]:
    """(token, exchange) of an index from TODAY's Kite NSE/BSE dump by its spot tradingsymbol; (None, reason)
    otherwise. Raises KiteHistoryError 503 when the Kite session is not valid."""
    spot, exchange = index_instrument(symbol) or (symbol.strip().upper(), "NSE")
    loader = loader or _load_instruments
    try:
        rows = loader(exchange, api_key, access_token)
    except Exception as exc:
        if type(exc).__name__ == "KiteSessionInvalid":
            raise KiteHistoryError("Zerodha session expired. Reconnect Kite in Settings.", 503) from exc
        rows = {}
    if not rows:
        return None, f"the Kite {exchange} instrument list could not be read"
    token = _symbol_index(exchange, rows).get(spot)
    if token:
        return int(token), exchange
    return None, f"index '{spot}' is not in today's Kite {exchange} instrument list"


def resolve_token(symbol: str, exchange_hint: str = "") -> int | None:
    s = symbol.strip().upper()
    try:
        from src.services.candle_sync import _instrument_token_for
        return _instrument_token_for(s, exchange_hint=exchange_hint)
    except Exception:
        return None


# ----------------------------------------------------------------------------- F&O contracts (8 Oct 2026)
#
# The Live chart v2 "Premium" view asks for an option/future by its Kite tradingsymbol (the Tracker leg's
# ``tradingsymbol``, e.g. NIFTY26O1325200CE weekly, NIFTY26OCT25200CE monthly, NIFTY26OCTFUT) plus, when known, its
# exchange (NFO / BFO). Equity resolution (holdings snapshot + NSE/BSE EQ cache) cannot see these, so the token comes
# from Kite's per-exchange instrument dump, loaded through instrument_catalogue.instruments_for (the same loader the
# personal-positions read uses; cached in-process per IST day, so a chart request adds no Kite call once the dump
# is loaded that day, and the first one of the day adds exactly one GET /instruments/{exchange}).
#
# Primary sources (Kite Connect v3, read 8 Oct 2026):
#  - https://kite.trade/docs/connect/v3/market-quotes/#instruments : GET /instruments/:exchange is a CSV
#    (instrument_token, tradingsymbol, name, expiry, strike, lot_size, instrument_type, segment, exchange), generated
#    once a day; "Exchanges may reuse instrument tokens for different derivative instruments after each expiry", so
#    the key is exchange + tradingsymbol. We therefore resolve by tradingsymbol from TODAY's dump on every lookup and
#    never persist a derivative token (the candle cache is keyed by tradingsymbol, not token).
#  - https://kite.trade/docs/connect/v3/historical/ : GET /instruments/historical/:instrument_token/:interval works
#    for any listed instrument token, F&O included. Limits that matter here: the instrument master only lists ACTIVE
#    contracts, so an expired contract has no token (history for it is not retrievable through the API; we say so
#    and serve any cached candles); ``continuous=1`` is for NFO/MCX futures day candles only (not used here; the
#    backtest stores it); ``oi=1`` adds a 7th column (open interest) - not requested here (T-3250, docs re-read
#    2026-11-14: the chart has no per-bar OI place, and an oi=1 read would bypass market-data's stream tail and hold
#    separate day pieces), and parse_rows ignores extra columns.
DERIVATIVE_EXCHANGES: tuple[str, ...] = ("NFO", "BFO")
_BSE_ROOTS = ("SENSEX", "BANKEX", "SENSEX50")
_deriv_index_lock = threading.Lock()
_deriv_index: dict[str, tuple[Any, dict[str, int]]] = {}   # exchange -> (dump object it was built from, symbol->token)


def looks_like_derivative(symbol: str) -> bool:
    """A Kite option/future tradingsymbol (weekly 26O13…CE, monthly 26OCT…PE, 26OCTFUT)."""
    from src.services.broker_positions import _FUTURE_RE, _OPTION_RE
    s = symbol.strip().upper()
    return bool(_OPTION_RE.match(s) or _FUTURE_RE.match(s))


def _derivative_exchanges(symbol: str, exchange_hint: str) -> list[str]:
    hint = exchange_hint.strip().upper()
    if hint in DERIVATIVE_EXCHANGES:
        return [hint]
    s = symbol.strip().upper()
    return ["BFO", "NFO"] if s.startswith(_BSE_ROOTS) else ["NFO", "BFO"]


def _load_instruments(exchange: str, api_key: str, access_token: str) -> dict[int, dict]:
    """Kite's instrument dump for one exchange via instrument_catalogue.instruments_for (per-IST-day cache, shared Kite
    limiter). {} when Kite could not be read. KiteSessionInvalid propagates."""
    import httpx
    from src.services import broker_positions as bp, instrument_catalogue
    with httpx.Client(timeout=bp._timeout()) as client:
        return instrument_catalogue.instruments_for(client, exchange, {})


def _symbol_index(exchange: str, rows: dict[int, dict]) -> dict[str, int]:
    """tradingsymbol -> token for one dump, rebuilt only when the dump object changes (next IST day)."""
    with _deriv_index_lock:
        hit = _deriv_index.get(exchange)
        if hit is not None and hit[0] is rows:
            return hit[1]
    index = {str(r.get("tradingsymbol") or "").upper(): tok for tok, r in rows.items() if r.get("tradingsymbol")}
    if rows:
        with _deriv_index_lock:
            _deriv_index[exchange] = (rows, index)
    return index


def resolve_derivative_token(symbol: str, exchange_hint: str, api_key: str, access_token: str, *,
                             loader: Callable[[str, str, str], dict[int, dict]] | None = None) -> tuple[int | None, str]:
    """(token, exchange) for an NFO/BFO contract by tradingsymbol; (None, reason) when it is not in today's dump.
    Raises KiteHistoryError 503 when the Kite session is not valid."""
    loader = loader or _load_instruments
    s = symbol.strip().upper()
    unreadable: list[str] = []
    tried: list[str] = []
    for exchange in _derivative_exchanges(s, exchange_hint):
        try:
            rows = loader(exchange, api_key, access_token)
        except Exception as exc:
            if type(exc).__name__ == "KiteSessionInvalid":
                raise KiteHistoryError("Zerodha session expired. Reconnect Kite in Settings.", 503) from exc
            rows = {}
        if not rows:
            unreadable.append(exchange)
            continue
        tried.append(exchange)
        token = _symbol_index(exchange, rows).get(s)
        if token:
            return int(token), exchange
    if tried:
        return None, (f"not in today's Kite {'/'.join(tried)} instrument list (expired or unknown contract; Kite "
                      "serves history only for contracts that are still listed)")
    return None, f"the Kite {'/'.join(unreadable)} instrument list could not be read"


def resolve_equity_token(symbol: str, exchange_hint: str, api_key: str, access_token: str, *,
                         loader: Callable[[str, str, str], dict[int, dict]] | None = None) -> tuple[int | None, str]:
    """(token, exchange) for an NSE/BSE cash symbol from TODAY's Kite instrument dump; (None, reason) otherwise.

    T-542 (user 9 Oct 2026: "Chart unavailable: No Kite instrument token for 'ANANDRATHI'"): the equity resolver
    (holdings snapshot + local NSE/BSE EQ cache) misses symbols the local cache does not hold, although Kite lists
    them. Same primary source and loader as resolve_derivative_token (GET /instruments/:exchange, cached per IST day).
    Raises KiteHistoryError 503 when the Kite session is not valid."""
    loader = loader or _load_instruments
    s = symbol.strip().upper()
    hint = exchange_hint.strip().upper()
    exchanges = [hint] if hint in ("NSE", "BSE") else []
    exchanges += [e for e in ("NSE", "BSE") if e not in exchanges]
    unreadable: list[str] = []
    tried: list[str] = []
    for exchange in exchanges:
        try:
            rows = loader(exchange, api_key, access_token)
        except Exception as exc:
            if type(exc).__name__ == "KiteSessionInvalid":
                raise KiteHistoryError("Zerodha session expired. Reconnect Kite in Settings.", 503) from exc
            rows = {}
        if not rows:
            unreadable.append(exchange)
            continue
        tried.append(exchange)
        token = _symbol_index(exchange, rows).get(s)
        if token:
            return int(token), exchange
    if tried:
        return None, f"not in today's Kite {'/'.join(tried)} instrument list (unknown or delisted symbol)"
    return None, f"the Kite {'/'.join(unreadable)} instrument list could not be read"


# ----------------------------------------------------------------------------- Kite paging

def _ist(dt: datetime) -> datetime:
    return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)


def page_windows(interval: str, from_dt: datetime, to_dt: datetime) -> list[tuple[datetime, datetime]]:
    """Split [from, to] into Kite-sized windows, newest first (so a user paging back sees recent data first)."""
    cap = timedelta(days=KITE_MAX_DAYS.get(interval, 60))
    out: list[tuple[datetime, datetime]] = []
    end = to_dt
    while end > from_dt:
        start = max(from_dt, end - cap)
        out.append((start, end))
        end = start - timedelta(seconds=1)
    return out


def parse_rows(raw: list, interval: str) -> list[dict]:
    """Kite rows [ts, o, h, l, c, v(, oi)] -> {time (epoch s), date (ISO IST), open, high, low, close, volume}."""
    out: list[dict] = []
    for item in raw or []:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            continue
        ts = str(item[0]).strip()
        if len(ts) > 5 and ts[-5] in "+-" and ts[-3] != ":":
            ts = ts[:-2] + ":" + ts[-2:]
        try:
            dt = datetime.fromisoformat(ts.replace(" ", "T", 1))
        except ValueError:
            continue
        dt = dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)
        try:
            out.append({"time": int(dt.timestamp()), "date": dt.isoformat(), "open": float(item[1]),
                        "high": float(item[2]), "low": float(item[3]), "close": float(item[4]),
                        "volume": int(float(item[5]))})
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda c: c["time"])
    return out


def clear_window(interval: str, start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """T-2995 (server-chart p95 1217 ms in session): market-data serves a window from its held day pieces only when its
    edges are clear (history_days.edges_are_clear: ``from`` on a bar open, a day read to 23:59:59). The pager asked from
    ``now`` minus the page cap (and a user range from any instant), so every older page and every first read was an
    exact window, a fresh key each second: a Kite call each time, waiting on the Kite history budget. ``from`` now
    starts at the open of the bar that contains it, on market-data's grid (shared.contracts.kite_history.last_bar_open:
    the bar holding ``from`` stays in the answer, as Kite's day read gave it), and a day read ends at 23:59:59 of its
    last day (the same day candles)."""
    lo = last_bar_open(interval, _ist(start)).replace(tzinfo=IST)
    hi = _ist(end).replace(hour=23, minute=59, second=59, microsecond=0) if interval == "day" else _ist(end)
    return lo, hi


async def _read_page(client: Any, token: int, interval: str, start: datetime, end: datetime, **extra) -> dict:
    """One market_data history read (the only history source; T-1176): its JSON body, Kite errors raised."""
    start, end = clear_window(interval, start, end)
    params = {"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"), **extra}
    response = await client.get(market_data_client.historical_url(token, interval), params=params,
                                headers={"X-MarketMind-Caller": "server-chart"})   # T-1313 caller tag
    status = int(getattr(response, "status_code", 0))
    if response_session_expired(response):          # Kite 401/403 or the gateway's TOKEN_EXPIRED (T-763)
        raise KiteHistoryError("Zerodha session expired. Reconnect Kite in Settings.", 503)
    if status == 429:
        raise KiteHistoryError("Zerodha rate limit hit; try again in a moment.", 429)
    if status != 200:
        raise KiteHistoryError(f"Zerodha historical API returned HTTP {status}", 502)
    try:
        payload = response.json()
        if payload.get("provider") != "KITE":
            raise ValueError("Insight data returned an invalid historical response")
        payload["candles"] = payload.get("candles") or []
    except Exception as exc:
        raise KiteHistoryError(f"Unreadable Zerodha response: {exc}", 502) from exc
    return payload


async def fetch_kite_pages(client: Any, token: int, interval: str, from_dt: datetime, to_dt: datetime) -> list[dict]:
    """Page historical candles through the market_data history endpoint (the only history source; T-1176). Tests pass
    a fake async client."""
    rows: dict[int, dict] = {}
    for start, end in page_windows(interval, from_dt, to_dt):
        page = parse_rows((await _read_page(client, token, interval, start, end))["candles"], interval)
        for c in page:
            rows[c["time"]] = c
        if not page:
            break   # nothing older on Kite for this instrument: stop paging back
    return [rows[t] for t in sorted(rows)]


async def recheck_kite_window(client: Any, token: int, interval: str, from_dt: datetime,
                              to_dt: datetime) -> tuple[list[dict], bool]:
    """T-2636: [from, to] (at most one page: READJUST_OVERLAP_DAYS) read FRESH from Kite by market_data's re-adjust
    check (``recheck``; once per token, interval and session there), never its held days: (rows, market_data saw a
    re-adjustment and dropped the token's held days)."""
    payload = await _read_page(client, token, interval, from_dt, to_dt, recheck="true")
    return parse_rows(payload["candles"], interval), bool(payload.get("readjusted"))


# ----------------------------------------------------------------------------- cache

def cache_path(symbol: str, interval: str, base: Path | None = None) -> Path:
    return (base or CANDLE_DIR) / f"candles_{symbol.upper()}_{interval}.json"


def _lock_for(path: Path, table: dict[str, threading.Lock] | None = None) -> threading.Lock:
    """The lock of ``path`` in ``table`` (default: the file read/write locks)."""
    with _locks_guard:
        return (_file_locks if table is None else table).setdefault(str(path), threading.Lock())


# T-2416 (NIFTY chart, live 30 Oct 2026): one merge of a top-up into a cache file at a time (reload, merge, write), so
# two top-ups of the same file (a background tail top-up and a scroll-back or gap read) never write over each other's rows.
# A lock of its own: save_cache / load_cache take the file lock inside it.
_merge_locks: dict[str, threading.Lock] = {}


def _normalise_cached(rows: list, interval: str) -> list[dict]:
    """Rows from disk (day files written by candle_sync carry only ``date`` = YYYY-MM-DD) -> the service shape."""
    out: dict[int, dict] = {}
    for c in rows or []:
        if not isinstance(c, dict):
            continue
        t = c.get("time")
        if t is None:
            d = str(c.get("date") or "")
            try:
                dt = datetime.fromisoformat(d)   # a day row (YYYY-MM-DD) is midnight IST, as Kite stamps day candles
            except ValueError:
                continue
            dt = dt.replace(tzinfo=IST) if dt.tzinfo is None else dt
            t = int(dt.timestamp())
        try:
            out[int(t)] = {"time": int(t), "date": c.get("date") or datetime.fromtimestamp(int(t), IST).isoformat(),
                           "open": float(c["open"]), "high": float(c["high"]), "low": float(c["low"]),
                           "close": float(c["close"]), "volume": int(float(c.get("volume") or 0))}
        except (KeyError, TypeError, ValueError):
            continue
    return [out[t] for t in sorted(out)]


# T-1660 (owner 24 Oct: "pages still slow", Dashboard history reads 0.7-0.85 s): every chart read parsed and normalised
# the whole display cache (NIFTY 5minute: 11 MB, ~80 000 rows since 2022) and wrote it back, ~350 ms of CPU per read
# that also held the server's other reads (news) behind it. The parsed rows are kept per file and reused while the
# file's (mtime_ns, size, inode) is unchanged; any writer (this module, candle_sync's day file) changes the stamp.
_PARSED: OrderedDict[str, tuple[tuple[int, int, int], list[dict]]] = OrderedDict()
_PARSED_MAX_FILES = 64
# T-2984 (broker 141 -> 679 MB in session on 5 Nov, ~60 MB/h): the file cap was applied only when a read parsed a file;
# the two writers (save_cache, remember_cache) added entries without it, so every first chart of another contract or
# symbol grew the cache past 64 files, and a file can hold MAX_CACHED_ROWS rows (~0.6 KB each in Python: ~47 MB). It is
# now bounded in rows too (all paths, least recently used first; a hit moves the file to the newest end, so the hot
# NIFTY / BANKNIFTY files stay). An evicted file is parsed from disk again on its next read: same rows. UNCALIBRATED
# technical bound (~150 MB worst case), no trading value.
_PARSED_MAX_ROWS = 250_000
_parsed_lock = threading.Lock()


def _hold_parsed(key: str, stamp: tuple[int, int, int], rows: list[dict]) -> None:
    """Keep ``rows`` as the parsed copy of file ``key`` (newest end), then trim to the file and row bounds (the rows
    are summed over at most _PARSED_MAX_FILES entries, so no counter can drift from the contents)."""
    with _parsed_lock:
        _PARSED.pop(key, None)
        _PARSED[key] = (stamp, rows)
        held = sum(len(entry[1]) for entry in _PARSED.values())
        while _PARSED and (len(_PARSED) > _PARSED_MAX_FILES or held > _PARSED_MAX_ROWS):
            held -= len(_PARSED.popitem(last=False)[1][1])


def _drop_parsed(key: str) -> None:
    with _parsed_lock:
        _PARSED.pop(key, None)


def _parsed_hit(key: str, stamp: tuple[int, int, int]) -> list[dict] | None:
    with _parsed_lock:
        hit = _PARSED.get(key)
        if hit is None or hit[0] != stamp:
            return None
        _PARSED.move_to_end(key)
        return hit[1]


def _stamp(p: Path) -> tuple[int, int, int] | None:
    try:
        st = p.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def load_cache(symbol: str, interval: str, base: Path | None = None) -> list[dict]:
    """The cached candles, oldest first. A new list each call (callers may extend it); the rows are shared, read-only."""
    p = cache_path(symbol, interval, base)
    stamp = _stamp(p)
    if stamp is None:
        return []
    try:
        with _lock_for(p):
            hit = _parsed_hit(str(p), stamp)
            if hit is not None:
                return list(hit)
            rows = _normalise_cached(json.loads(p.read_text(encoding="utf-8")), interval)
            _hold_parsed(str(p), stamp, rows)
            return list(rows)
    except Exception:
        return []


# T-1675 (24 Oct: the first Dashboard chart read after a restart took 1.5-2 s, parsing the 11 MB NIFTY file): the
# files the Dashboard opens with are parsed once at start, in a background thread (health answers meanwhile). Disk
# only: no market_data or Kite call; a read that comes first simply waits for the same per-file lock.
WARM_AT_START: tuple[tuple[str, str], ...] = (("NIFTY", "5minute"), ("BANKNIFTY", "5minute"), ("NIFTY", "day"),
                                              ("BANKNIFTY", "day"))


def warm_parsed_caches(pairs: tuple[tuple[str, str], ...] = WARM_AT_START, base: Path | None = None) -> threading.Thread:
    def run() -> None:
        for symbol, interval in pairs:
            load_cache(symbol, interval, base)
    thread = threading.Thread(target=run, name="chart-cache-warm", daemon=True)
    thread.start()
    return thread


def save_cache(symbol: str, interval: str, rows: list[dict], base: Path | None = None) -> None:
    p = cache_path(symbol, interval, base)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = rows[-MAX_CACHED_ROWS:]
    if interval == "day":   # keep candle_sync's row shape (date = YYYY-MM-DD) so both services share the file
        payload = [{"date": c["date"][:10], "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"],
                    "volume": c["volume"]} for c in rows]
    else:
        payload = rows
    with _lock_for(p):
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        _FILE_WRITTEN[str(p)] = _write_clock()
        stamp = _stamp(p)
        if interval != "day" and stamp is not None:   # intraday rows are stored as-is: the next read needs no parse
            _hold_parsed(str(p), stamp, list(rows))
        else:                                          # a day file is reshaped on disk: parse it once on the next read
            _drop_parsed(str(p))


def remember_cache(symbol: str, interval: str, rows: list[dict], base: Path | None = None) -> None:
    """T-1714 (dev perf capture 24 Oct: candles/history 1.25 s): in session every chart read refetches the tail and the
    forming bar has always moved, so the whole file (NIFTY minute/5minute: 11 MB, ~80 000 rows) was serialised and
    rewritten on every read (~120 ms CPU on a tmpfs copy, more on the live disk). When only the newest bar moved, the
    rows are kept as the parsed cache of the file as it is on disk instead; the file is written when a new bar appears
    (or an older bar moved), and the next read refetches the tail from the newest bar as before, so nothing is lost on
    a restart. Any other writer changes the file's stamp and the next read parses the file again."""
    p = cache_path(symbol, interval, base)
    with _lock_for(p):
        stamp = _stamp(p)
        if stamp is not None:
            _hold_parsed(str(p), stamp, list(rows[-MAX_CACHED_ROWS:]))


def intraday_write_due(symbol: str, interval: str, base: Path | None = None) -> bool:
    """T-2184: whether a changed intraday file is written now (never written by this process, or last written at least
    INTRADAY_FILE_WRITE_EVERY_S ago); otherwise its rows stay the parsed copy until the next due write."""
    written = _FILE_WRITTEN.get(str(cache_path(symbol, interval, base)))
    return written is None or _write_clock() - written >= INTRADAY_FILE_WRITE_EVERY_S


def merge_fetched(cached: list[dict], fresh: list[dict]) -> tuple[list[dict], bool, set]:
    """``cached`` (oldest first, unique times) with the ``fresh`` Kite rows laid over it: (rows, a new time was added,
    the times whose row changed). T-2184: only the part of ``cached`` from the oldest fresh time on is merged and sorted;
    the rows before it are kept as they are (before: every top-up rebuilt and sorted a dict of the whole 80 000-row
    cache on the event loop, for a tail of one or two bars). The result is the same as merging everything."""
    if not fresh:
        return cached, False, set()
    start = bisect.bisect_left(cached, min(c["time"] for c in fresh), key=_time)
    merged = {c["time"]: c for c in cached[start:]}
    added, moved_at = False, set()
    for c in fresh:
        old = merged.get(c["time"])
        if old != c:
            added = added or old is None
            if old is not None:
                moved_at.add(c["time"])
            merged[c["time"]] = c
    if not added and not moved_at:
        return cached, False, set()
    return cached[:start] + [merged[t] for t in sorted(merged)], added, moved_at


def merge_into_cache(symbol: str, interval: str, fresh: list[dict], base: Path | None = None, *,
                     snapshot: list[dict], reset: bool = False) -> tuple[list[dict], bool, set]:
    """Lay ``fresh`` over the cache AS IT IS NOW and keep the result: (rows, a new time was added, the times whose row
    changed). One merge per file at a time (_merge_locks); runs in a worker thread.

    T-2416 (NIFTY chart, live 30 Oct 2026; 15-minute chart: today's bars before 14:30 gone, 5-minute: before 14:40):
    the background tail top-up merged its rows into the read's ``cached`` variable, which the same read had meanwhile cut
    down to the bars it answers with (bars final at the last tail read; after a restart that read is the previous
    evening's, so every bar of today was cut) and wrote that over the file. Now the merge reloads the cache (the
    parsed copy in memory when the file is unchanged) and never sees a read's answer. ``snapshot`` (the rows the read
    started from) is used only when the file cannot be read; ``reset`` (a re-adjusted equity) starts empty."""
    with _lock_for(cache_path(symbol, interval, base), _merge_locks):
        current = [] if reset else (load_cache(symbol, interval, base) or snapshot)
        rows, added, moved_at = merge_fetched(current, fresh)
        if reset or added or moved_at:   # T-1660: an unchanged tail (a closed market's last candle) rewrites nothing
            # A day file is shared (data_fetcher and candle_sync read candles_<SYM>_day.json) and its forming bar is the
            # whole day, so a moved day bar is always written: memory-only left the file on the first read's value all
            # session for every other reader. Day files are small; intraday files are not, and T-2184: a changed
            # intraday file is written at most once per INTRADAY_FILE_WRITE_EVERY_S.
            if reset or interval == "day" or ((added or moved_at - {rows[-1]["time"]})
                                              and intraday_write_due(symbol, interval, base)):
                save_cache(symbol, interval, rows, base)
            else:   # T-1714 / T-2184: kept in memory until the next due write (the forming bar alone never writes)
                remember_cache(symbol, interval, rows, base)
        return rows, added, moved_at


def _time(c: dict) -> int:
    return c["time"]


# T-2416 (NIFTY chart, live 30 Oct 2026): open time (epoch s) through which the newest session's bars were read from
# Kite by a gap fill, per (cache dir, symbol, interval). A bar Kite does not have (no trade in that minute: an illiquid stock) is
# then not asked again by this process; a restart asks once more.
_GAP_CHECKED: dict[tuple, int] = {}


def session_gap(cached: list[dict], interval: str, checked_through: int = 0) -> datetime | None:
    """The open (UTC) of the first bar missing between the session open of the newest cached bar's day and that bar,
    or None. The open is the day's own (shared.session through market_state_service; Muhurat 8 Nov 2026: 14:20), never
    a fixed 09:15; a day the calendar does not know is not checked. Bars at or before ``checked_through`` were already
    asked of Kite (_GAP_CHECKED). Day candles have no session grid."""
    if not cached or interval == "day":
        return None
    from src.services import market_state_service as ms
    last = cached[-1]["time"]
    opened = ms.session_open_at(datetime.fromtimestamp(last, IST).date(), "CM_CAS")
    if opened is None:
        return None
    open_ts, step = int(opened.timestamp()), INTERVAL_MINUTES[interval] * 60
    held = {c["time"] for c in cached[bisect.bisect_left(cached, open_ts, key=_time):]}
    for t in range(open_ts, last, step):
        if t > checked_through and t not in held:
            return datetime.fromtimestamp(t, timezone.utc)
    return None


# T-4201 (RELIANCE 15m, Range 5D, 19 Nov 2026: 10 candles for 17 Nov and none for 18 Nov): session_gap looks inside the
# NEWEST session only, so a session before it that was stored partly (a read cut short) or never (a day the process was
# down) stayed missing for good. The sessions between the first and the newest held day are checked too. Per (cache
# dir, symbol, interval) the session days already asked of Kite by this process (a bar Kite does not have is not asked
# again; a restart asks once more), and at most PAST_GAP_DAYS_PER_READ days per read so one chart never queues a long
# run of Kite pages (UNCALIBRATED technical bounds, not market values).
_GAP_DAYS_CHECKED: dict[tuple, set[str]] = {}
PAST_GAP_DAYS_PER_READ = 3
MINUTE_GAP_HELD_SHARE = 0.5   # 1-minute bars: an illiquid stock has no bar in a quiet minute, so a day is a gap only below this share


def past_session_gaps(cached: list[dict], interval: str, from_dt: datetime, to_dt: datetime,
                      checked_days: set[str] = frozenset(), limit: int = PAST_GAP_DAYS_PER_READ,
                      ) -> list[tuple[str, datetime, datetime]]:
    """Sessions strictly between the first and the newest held day, inside [from, to], whose bars the cache does not
    hold: [(IST day, window start UTC, window end UTC)], oldest first, at most ``limit``, none already asked
    (``checked_days``). A session's grid runs from its continuous open to the continuous close of stocks (shared.session
    through market_state_service: the day's own era, a special session its own times; a day the calendar cannot say is
    not checked); the days are the exchange calendar's trading days. Intraday intervals only. A bar of 5 minutes or
    more missing anywhere on the grid, or half of the 1-minute grid, makes the day a gap."""
    if not cached or interval == "day" or interval not in INTERVAL_MINUTES:
        return []
    from src.services import market_state_service as ms
    step = INTERVAL_MINUTES[interval] * 60
    first_day = _ist(datetime.fromtimestamp(cached[0]["time"], timezone.utc)).date()
    newest_day = _ist(datetime.fromtimestamp(cached[-1]["time"], timezone.utc)).date()
    day = max(first_day + timedelta(days=1), _ist(from_dt).date())   # the first held day is the head read's (missing_windows)
    last_day = min(newest_day - timedelta(days=1), _ist(to_dt).date())
    held_by_day: dict[date, set[int]] = {}
    for c in cached[bisect.bisect_left(cached, int(datetime.combine(day, datetime.min.time(), IST).timestamp()), key=_time):]:
        held_by_day.setdefault(datetime.fromtimestamp(c["time"], IST).date(), set()).add(c["time"])
    out: list[tuple[str, datetime, datetime]] = []
    while day <= last_day and len(out) < limit:
        if day.isoformat() not in checked_days and ms.is_trading_day(day) is True:
            opened, closed = ms.session_open_at(day, "CM_CAS"), ms.session_close_at(day, "CM_CAS")
            if opened is not None and closed is not None:
                grid = range(int(opened.timestamp()), int(closed.timestamp()), step)
                held = held_by_day.get(day, set())
                missing = sum(1 for t in grid if t not in held)
                if missing and (missing > len(grid) * (1 - MINUTE_GAP_HELD_SHARE) if interval == "minute" else True):
                    out.append((day.isoformat(), opened.astimezone(timezone.utc),
                                datetime.fromtimestamp(grid[-1] + step, timezone.utc)))
        day += timedelta(days=1)
    return out


def missing_windows(cached: list[dict], interval: str, from_dt: datetime, to_dt: datetime,
                    gap_from: datetime | None = None) -> list[tuple[datetime, datetime]]:
    """Which parts of [from, to] the cache cannot answer. The tail after the newest cached candle is always
    refetched from that candle (it may still have been forming when it was stored). ``gap_from`` (session_gap: a bar
    missing inside the newest session) moves the start of that read back to the gap, so the session from its open is
    complete in the answer; a gap outside [from, to] is not this read's to fill."""
    if not cached:
        return [(from_dt, to_dt)]
    first = datetime.fromtimestamp(cached[0]["time"], timezone.utc)
    last = datetime.fromtimestamp(cached[-1]["time"], timezone.utc)
    if gap_from is not None and not from_dt <= gap_from <= to_dt:
        gap_from = None
    out: list[tuple[datetime, datetime]] = []
    if from_dt < first - timedelta(days=1):
        out.append((from_dt, first))
    if to_dt > last:
        out.append((min(last, gap_from) if gap_from is not None else last, to_dt))
    elif gap_from is not None:
        out.append((gap_from, to_dt))
    return out


# T-820 (corporate actions): Kite re-adjusts an equity's past candles on a split / bonus / rights / spin-off /
# extraordinary dividend (Zerodha support, "Why does the Open, High, Low, Close (OHLC) of historical data on the Kite
# charts sometimes not match the records updated in NSE or BSE?", https://support.zerodha.com/category/trading-and-markets/
# kite-web-and-mobile/charts/articles/kite-charts-not-matching-as-per-the-records-in-nse-or-bse, retrieved 2026-11-01).
# WHEN it is applied is UNVERIFIED: that article and https://kite.trade/docs/connect/v3/historical/ (retrieved
# 2026-11-01) say nothing on timing; Kite forum staff (rakeshr, Oct 2018, https://kite.trade/forum/discussion/5004)
# said "over upcoming weekends". A cache that only fetches missing windows would then mix unadjusted cached candles
# with adjusted new ones. Once per symbol, interval and trading SESSION (T-2636: shared.session.session_of through
# market_state_service; a weekend, holiday or pre-open morning belongs to the last session, so a closed day never
# re-runs it; an unverified day does not run it) an equity re-reads READJUST_OVERLAP_DAYS of cached sessions FRESH from
# Kite through market_data's re-adjust check (recheck_kite_window; before T-2636 the read went through market_data's
# held days and compared the cache with itself). A moved close, or market_data reporting the re-adjustment (it then
# dropped the token's held days), replaces this cache with a read of the requested range instead of merging.
READJUST_OVERLAP_DAYS = 7
_READJUST_CHECKED: dict[tuple, str] = {}


def moved_closes(cached: list[dict], fresh: list[dict]) -> list[str]:
    """Candles in both whose close moved (shared close_moved); the cache's last day is excluded (it may be forming)."""
    if not cached:
        return []
    last_day = max(str(c.get("date", ""))[:10] for c in cached)
    old = {c["time"]: c["close"] for c in cached if str(c.get("date", ""))[:10] < last_day}
    return [f"{c.get('date')} {old[c['time']]:g}->{c['close']:g}" for c in fresh
            if c["time"] in old and close_moved(old[c["time"]], c["close"])]


def complete_days(rows: list[dict], fetched_at: datetime | None, now: datetime) -> list[dict]:
    """T-1928: the stored day candles that are certainly complete, served while a day top-up is still queued.

    Every stored day but the newest was re-read by a later tail read that already returned a newer day, so it is final.
    The newest is kept only when the last tail read came after that day's candle became final
    (market_state_service.day_bar_final_at). Today's forming day is never served as a complete day. A past day stored
    while it was still forming means the previous day's high/low/close are not known yet: then no day candle is served
    (an empty list; the levels fall back to the chart's own closed bars), never an older day as "the previous day"."""
    if not rows:
        return rows
    from src.services import market_state_service as ms
    try:
        newest = date.fromisoformat(str(rows[-1].get("date", ""))[:10])
    except ValueError:
        return rows[:0]
    final_at = ms.day_bar_final_at(newest)
    if fetched_at is not None and final_at is not None and fetched_at >= final_at:
        return rows
    if newest >= ms.ist_today(now):
        return rows[:-1]
    return rows[:0]


def _open_session_missing(rows: list[dict], interval: str, now: datetime | None, *, waiting: bool = True) -> bool:
    """T-4025: today is a verified trading day whose continuous open has passed (shared.session through
    market_state_service) and the intraday ``rows`` hold no bar of today. ``waiting``: also prices can still move (not
    after the close), the only time a read waits for today's bars. False for day candles, without a clock, before the
    open, on a day without a session, or when the calendar cannot say."""
    if interval == "day" or now is None or not rows:
        return False
    from src.services import market_state_service as ms
    today = ms.ist_today(now)
    if _ist(datetime.fromtimestamp(rows[-1]["time"], timezone.utc)).date() >= today or ms.is_trading_day(today) is not True:
        return False
    opened = ms.session_open_at(today)
    return opened is not None and now >= opened and (not waiting or ms.quiet_since(now) is None)


async def get_candles(symbol: str, interval: str, from_dt: datetime, to_dt: datetime, *, client_factory: Callable[[], Any] | None = None,
                      cache_base: Path | None = None, token: int | None = None, exchange: str = "",
                      instruments_loader: Callable[[str, str, str], dict[int, dict]] | None = None,
                      tail_fresh_seconds: float = 0.0, now: datetime | None = None,
                      tail_wait_seconds: float = 0.0, stream_reader: StreamReader | None = None) -> dict[str, Any]:
    """Candles for [from, to]: cache first, Kite for the missing parts, cache updated. Never raises on a partial
    failure once some data exists: the payload says ``partial`` and ``error`` instead so the chart still draws.
    ``exchange`` (NSE/BSE/NFO/BFO, optional) steers the token lookup; F&O contracts resolve from Kite's dump.
    ``now`` (the request's clock, passed by chart_history) enables the closed-market tail rule (tail_is_final).

    T-3051 (6 Nov: server-chart p50 925 ms in quiet windows): today's bars of a contract on the stream come from the
    collector (chart_stream_tail), not Kite; only the closed sessions the cache lacks are read, from market-data's held
    days. The stream's rows are overlaid on the answer and never stored: the display cache keeps Kite's candles only,
    because the first tail read once the market is closed brings Kite's final bars of the day over them. The stream
    unable to prove today (not on it, a gap, behind): the read as before; it stands in only while that read is out."""
    symbol = symbol.strip().upper()
    exchange = (exchange or "").strip().upper()
    if interval not in INTERVAL_MINUTES:
        raise KiteHistoryError("Unsupported interval", 422)
    cached = await asyncio.to_thread(load_cache, symbol, interval, cache_base)   # T-1675: a cold parse never holds the loop
    tail_key = (str(cache_base or CANDLE_DIR), symbol, interval)
    gap = session_gap(cached, interval, _GAP_CHECKED.get(tail_key, 0))
    windows = missing_windows(cached, interval, from_dt, to_dt, gap_from=gap)
    gap_asked = gap is not None and any(start == gap for start, _end in windows)
    # T-4201: an option or future trades in few minutes of a session (no bar where nothing traded), so a missing bar there
    # is no gap to read: only stocks and indices are checked session by session
    sparse = exchange in DERIVATIVE_EXCHANGES or looks_like_derivative(symbol)
    past_gaps = [] if sparse else past_session_gaps(cached, interval, from_dt, to_dt, _GAP_DAYS_CHECKED.get(tail_key, set()))   # T-4201
    windows = windows + [(start, end) for _day, start, end in past_gaps]
    gap_through = cached[-1]["time"] if cached else 0   # a gap read asks Kite for every bar up to the newest held one
    fetched_before = _TAIL_FETCHED.get(tail_key)
    if fetched_before is None and cached:   # T-1928: a final tail read kept by an earlier process
        kept = await asyncio.to_thread(kept_tail_at, tail_key[0], symbol, interval)
        fetched_before = (-math.inf, kept) if kept is not None else None
    if cached and fetched_before and (
            (tail_fresh_seconds > 0 and time.monotonic() - fetched_before[0] < tail_fresh_seconds)
            or (now is not None and tail_is_final(fetched_before[1], now, interval))):
        last = datetime.fromtimestamp(cached[-1]["time"], timezone.utc)
        windows = [w for w in windows if w[0] != last]   # the tail was refetched moments ago / is final; a head gap is not
    fetched = 0
    error = ""
    source = "cache"
    tok: int | None = None
    tail_pending = False
    answer: list[dict] | None = None   # the rows a read answers with when its top-up is still running
    resolved: tuple[int | None, str] | None = None
    closed_end_asked: datetime | None = None
    stream: StreamTail | None = None

    async def resolve() -> tuple[int | None, str]:
        """The instrument token of the read, or (None, why)."""
        nonlocal resolved
        if resolved is not None:
            return resolved
        found, why = token, ""
        if found is None and is_index(symbol):   # T-916: every index through the one name map, by its spot name
            found, why = await asyncio.to_thread(resolve_index_token, symbol, "", "", loader=instruments_loader)
        elif found is None and (exchange in DERIVATIVE_EXCHANGES or looks_like_derivative(symbol)):
            found, why = await asyncio.to_thread(resolve_derivative_token, symbol, exchange, "", "",
                                                 loader=instruments_loader)
        elif found is None:
            found = resolve_token(symbol, exchange_hint=exchange if exchange in ("NSE", "BSE") else "")
            if found is None:   # T-542: not in the local EQ cache -> today's shared NSE/BSE instrument dump
                found, why = await asyncio.to_thread(resolve_equity_token, symbol, exchange or "", "", "",
                                                     loader=instruments_loader)
        resolved = (found, why)
        return resolved

    async def readjust_session() -> str | None:
        """T-2636: the session whose re-adjust check of this equity's cache is still to run, else None."""
        if not cached or is_index(symbol) or exchange in DERIVATIVE_EXCHANGES or looks_like_derivative(symbol):
            return None
        from src.services import market_state_service as ms
        session = ms.session_of(now)   # None (unverified) = no check
        if session is None:
            return None
        session = session.isoformat()
        if _READJUST_CHECKED.get(tail_key) != session:
            _READJUST_CHECKED[tail_key] = await asyncio.to_thread(kept_readjust_day, tail_key[0], symbol, interval) or ""
        return session if _READJUST_CHECKED.get(tail_key) != session else None

    async def top_up() -> None:
        """Kite (through market-data) for the missing windows, the cache updated: the read as it always was."""
        nonlocal cached, windows, fetched, error, source, tok
        tok, why = await resolve()
        if tok is None:
            message = f"No Kite instrument token for '{symbol}'" + (f": {why}." if why else ".")
            if not cached:
                raise KiteHistoryError(message, 404)
            error = f"{message} Showing cached candles only."
        if tok is not None:
            try:
                factory = client_factory or _default_client
                client = factory()
                try:
                    reset = False
                    session = await readjust_session()
                    if session:
                        last = datetime.fromtimestamp(cached[-1]["time"], timezone.utc)
                        overlap, dropped = await recheck_kite_window(client, tok, interval,
                                                                     last - timedelta(days=READJUST_OVERLAP_DAYS), last)
                        _READJUST_CHECKED[tail_key] = session
                        await asyncio.to_thread(keep_tail_state, tail_key[0], symbol, interval, readjust_day=session)
                        moved = moved_closes(cached, overlap)
                        if moved or dropped:   # Kite re-adjusted the history: the old cached candles must not survive
                            _log.warning("chart_candles_readjusted symbol=%s interval=%s first_moved=%s market_data=%s",
                                         symbol, interval, moved[0] if moved else "-", dropped)
                            reset = True
                            windows = [(from_dt, to_dt)]
                    fresh: dict[int, dict] = {}
                    for start, end in windows:
                        for c in await fetch_kite_pages(client, tok, interval, start, end):
                            if interval == "day":   # T-1714: the stored day-row shape, or every unchanged row "moved"
                                c["date"] = c["date"][:10]
                            fresh[c["time"]] = c   # a later window's row wins, as in the one merged dict before
                            fetched += 1
                finally:
                    close = getattr(client, "aclose", None)
                    if close:
                        await close()
                # a re-adjusted (reset) cache starts empty and is always rewritten
                cached, _added, _moved = await asyncio.to_thread(merge_into_cache, symbol, interval,
                                                                 list(fresh.values()), cache_base, snapshot=cached,
                                                                 reset=reset)
                if closed_end_asked is not None:   # T-3051: the closed sessions up to today's first bar are in the cache
                    _CLOSED_DAYS_READ[tail_key] = closed_end_asked
                if past_gaps and not reset:   # T-4201: these sessions were asked of Kite; a bar it lacks is not asked again
                    _GAP_DAYS_CHECKED.setdefault(tail_key, set()).update(day for day, _s, _e in past_gaps)
                if gap_asked and not reset:   # every bar of the session up to the newest one was asked of Kite
                    _GAP_CHECKED[tail_key] = max(_GAP_CHECKED.get(tail_key, 0), int(gap_through))
                if any(end == to_dt for _start, end in windows):   # only a read that asked for the tail refreshes it
                    _TAIL_FETCHED[tail_key] = (time.monotonic(), now or datetime.now(timezone.utc))
                    if now is not None and tail_is_final(now, now, interval):   # T-1928: kept across a restart
                        await asyncio.to_thread(keep_tail_state, tail_key[0], symbol, interval, tail_at=now.isoformat())
                source = "kite+cache" if fetched else "cache"
            except KiteHistoryError as exc:
                if not cached:
                    raise
                error = f"{exc} Showing cached candles only."

    reader = stream_reader or DEFAULT_READER
    tail = next((w for w in windows if w[1] == to_dt), None)
    if tail is not None and interval != "day" and now is not None and tail_wait_seconds > 0 and reader.enabled():
        try:   # a cold instrument dump never holds the read; an invalid session is the top-up's to report, as before
            stream_token, _why = await asyncio.wait_for(resolve(), tail_wait_seconds)
        except (asyncio.TimeoutError, KiteHistoryError):
            stream_token = None
        if stream_token is not None:
            stream = await read_stream_tail(reader, stream_token, interval, tail[0], to_dt, now, index=is_index(symbol))
    stream_served = stream is not None and stream.whole
    if stream_served:   # today is the stream's: of the tail, only closed sessions the cache lacks are still read
        windows = [w for w in windows if w is not tail]
        if tail[0] <= stream.closed_end and _CLOSED_DAYS_READ.get(tail_key) != stream.closed_end:
            windows.append((tail[0], stream.closed_end))
            closed_end_asked = stream.closed_end
        gap_asked = gap is not None and any(start == gap for start, _end in windows)

    if windows or (stream_served and await readjust_session()):
        last_open = datetime.fromtimestamp(cached[-1]["time"], timezone.utc) if cached else None
        # T-1928 (live 29 Oct 09:42: day_candles 1.1-2.7 s on the read after each 5-minute day-tail window, the levels'
        # day candles queued behind market-data's shared Kite history limiter): the levels need COMPLETE prior days only
        # (PDH/PDL/PDC, 20-day and 52-week high/low; compute_levels excludes the chart's own session), so a day read
        # with stored days never waits for Kite either: its top-up (today's forming day, a head gap) runs in the
        # background the same way.
        # T-3264 (Charts, Muhurat 8 Nov: "No candles in this window" on the first 5-minute read of ITC / LT, the next
        # read fine): an intraday cache whose newest bar is older than the window's start holds none of the answer, so
        # answering with it while the tail top-up runs gave an empty "cache" answer the page reads as no candles. Then
        # the read waits for its top-up, as a read with no cache at all always did.
        # T-4025 (owner 17 Nov 14:01, NIFTY 1m 1D in session: no candle of today, "last candle 15:29 · 22 h ago"): the
        # display cache never stores the stream's bars of today (T-3051), so when the stream could not answer for a
        # moment (its 0.25 s read timed out at 14:01:05) the cache held nothing of the session under way and the read
        # answered with the previous session as if it were today's. Inside an open session such a read waits a little
        # longer for its top-up (TODAY_WAIT_SECONDS, never unbounded); if that is not enough it answers what it has with
        # tail_pending and today_missing, so the page says today's candles were not read.
        need_today = bool(windows) and _open_session_missing(stream.over(cached) if stream is not None else cached, interval, now)
        tail_only = tail_wait_seconds > 0 and bool(cached) and (
            interval == "day" or not windows
            or (len(windows) == 1 and windows[0][0] == last_open and last_open >= from_dt))
        if not tail_only:
            await top_up()
        else:
            # T-1928 (live 28-29 Oct: candles/history p95 2.0 s while its p50 was 13-110 ms): in session every chart read
            # asked market-data for the tail, and the forming bar is never held there, so EVERY read waited for a Kite
            # call queued behind the shared history limiter. The closed bars already held are the answer; the top-up
            # (forming bar, bars closed since) is waited for at most tail_wait_seconds and otherwise finishes in the
            # background for the next read (one top-up per symbol and interval at a time).
            task = _TAIL_TASKS.get(tail_key)
            mine = task is None or task.done()
            if mine:
                task = asyncio.ensure_future(top_up())
                _TAIL_TASKS[tail_key] = task
                task.add_done_callback(_settle_tail_task)
            # T-3051: nothing is waited for when the answer is whole without it (only the re-adjust check runs)
            wait = max(tail_wait_seconds, TODAY_WAIT_SECONDS) if need_today else tail_wait_seconds
            done, _pending = await asyncio.wait({task}, timeout=wait if windows else 0)
            if done:
                task.result()                      # a failure that was raised before is raised now
                if not mine:                       # another read's top-up: its rows are in the cache now
                    cached = await asyncio.to_thread(load_cache, symbol, interval, cache_base)
                    source = "cache"
            elif interval == "day":
                answer, tail_pending = complete_days(cached, fetched_before[1] if fetched_before else None,
                                                     now or datetime.now(timezone.utc)), True
            else:
                # only bars that were final when they were stored: a bar still forming at the last tail read is left
                # out (the live ticks draw it), never shown with the values it had then. Only the NEWEST stored bar can
                # have been forming: every older one was read again by the tail read that brought a newer bar (a tail
                # read starts at the newest bar), after it had closed. T-2416 (NIFTY chart, live 30 Oct 2026): the old
                # rule kept only bars that closed before the last tail read, and after a restart that read is the
                # previous evening's kept one (tail_state), so the answer dropped every bar of today.
                fetched_at = fetched_before[1] if fetched_before else None
                newest_final = fetched_at is not None and (
                    cached[-1]["time"] + INTERVAL_MINUTES[interval] * 60 <= fetched_at.timestamp())
                answer, tail_pending = (cached if newest_final or not windows else cached[:-1]), bool(windows)
    # The answer is a separate list: ``cached`` stays the cache the top-up (maybe still running) belongs to.
    shown = cached if answer is None else answer
    if stream is not None and (stream_served or answer is not None):   # not whole: only while Kite's read is out
        shown = stream.over(shown)
        source = "stream+cache"
    lo, hi = int(from_dt.timestamp()), int(to_dt.timestamp())
    rows = shown[bisect.bisect_left(shown, lo, key=_time):bisect.bisect_right(shown, hi, key=_time)]
    return {"symbol": symbol, "interval": interval, "candles": rows, "source": source, "fetched": fetched,
            "partial": bool(error), "error": error, "tail_pending": tail_pending,
            "today_missing": _open_session_missing(rows, interval, now, waiting=False),
            "earliest_cached": shown[0]["date"] if shown else None, "is_index": is_index(symbol)}


def _default_client():
    import httpx
    return httpx.AsyncClient(timeout=20)


# ----------------------------------------------------------------------------- indicators

def _clean(arr) -> list[float | None]:
    return [None if (v is None or (isinstance(v, float) and not math.isfinite(v))) else round(float(v), 4) for v in arr]


def compute_indicators(candles: list[dict], *, index: bool) -> dict[str, Any]:
    if not candles:
        return {}
    close = np.asarray([c["close"] for c in candles], dtype=float)
    high = np.asarray([c["high"] for c in candles], dtype=float)
    low = np.asarray([c["low"] for c in candles], dtype=float)
    vol = np.asarray([float(c.get("volume") or 0) for c in candles], dtype=float)
    # T-958: every series is the one shared implementation (shared/contracts/indicators.py via wilder_indicators)
    mid, up, lo = wi.bollinger(close, 20, 2.0)
    vol_sma = wi.sma(vol, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        rvol = np.where(vol_sma > 0, vol / vol_sma, np.nan)
    out = {
        "ema9": _clean(wi.ema(close, 9)), "ema20": _clean(wi.ema(close, 20)), "ema50": _clean(wi.ema(close, 50)),
        "ema200": _clean(wi.ema(close, 200)),
        "bb_mid": _clean(mid), "bb_upper": _clean(up), "bb_lower": _clean(lo),
        "rsi14": _clean(wi.rsi(close, 14)), "atr14": _clean(wi.atr(high, low, close, 14)),
        "adx14": _clean(wi.adx(high, low, close, 14)),
        "vol_sma20": _clean(vol_sma), "rvol": _clean(rvol),
        "vwap": None if index else _clean(wi.session_vwap(candles)),
        "vwap_note": "VWAP: not available for indices" if index else "",
        "definitions": {"ema": "SMA-seeded, alpha 2/(n+1)", "rsi": "Wilder 14", "atr": "Wilder 14", "adx": "Wilder 14",
                        "bollinger": "20, 2 sd (population)", "vwap": "session (IST date), typical price",
                        "rvol": "volume / SMA20(volume)"},
    }
    return out


# ----------------------------------------------------------------------------- levels

def _session(c: dict) -> date:
    return datetime.fromtimestamp(c["time"], IST).date()


def _by_session(candles: list[dict]) -> dict[date, list[dict]]:
    out: dict[date, list[dict]] = {}
    for c in candles:
        out.setdefault(_session(c), []).append(c)
    return out


def swing_points(candles: list[dict], k: int = 2, last_n: int = 8) -> list[dict]:
    """Fractal swings: a high above the k bars on both sides (and lows below). Newest ``last_n`` of each kind."""
    highs, lows = [], []
    n = len(candles)
    for i in range(k, n - k):
        h, l = candles[i]["high"], candles[i]["low"]
        if all(h > candles[j]["high"] for j in range(i - k, i + k + 1) if j != i):
            highs.append({"kind": "swing_high", "time": candles[i]["time"], "price": h})
        if all(l < candles[j]["low"] for j in range(i - k, i + k + 1) if j != i):
            lows.append({"kind": "swing_low", "time": candles[i]["time"], "price": l})
    return sorted(highs[-last_n:] + lows[-last_n:], key=lambda s: s["time"])


def compute_levels(candles: list[dict], daily: list[dict], interval: str) -> dict[str, Any]:
    """PDH/PDL/PDC, opening range (first 15 min), swings, 20-day and 52-week high/low. ``daily`` are day candles
    (may be the same list when interval == 'day')."""
    out: dict[str, Any] = {"pdh": None, "pdl": None, "pdc": None, "prev_session": None, "or_high": None, "or_low": None,
                           "or_session": None, "high_20d": None, "low_20d": None, "high_52w": None, "low_52w": None,
                           "swings": [], "session": None}
    if not candles:
        return out
    last_session = _session(candles[-1])
    out["session"] = last_session.isoformat()
    sessions = _by_session(daily or candles)
    prev = [d for d in sorted(sessions) if d < last_session]
    if prev:
        p = sessions[prev[-1]]
        out["prev_session"] = prev[-1].isoformat()
        out["pdh"], out["pdl"], out["pdc"] = max(c["high"] for c in p), min(c["low"] for c in p), p[-1]["close"]
    minutes = INTERVAL_MINUTES.get(interval, 375)
    if minutes <= 15:
        from src.services import market_state_service as ms
        today = [c for c in candles if _session(c) == last_session]
        opened = ms.session_open_at(last_session, "CM_CAS")   # the day's own open (Muhurat 8 Nov 2026: 14:20)
        open_ts = int(opened.timestamp()) if opened else None
        orb = [c for c in today if open_ts is not None and open_ts <= c["time"] < open_ts + 15 * 60]
        if orb:
            out["or_high"], out["or_low"], out["or_session"] = max(c["high"] for c in orb), min(c["low"] for c in orb), last_session.isoformat()
    days = sorted(sessions)
    done = [d for d in days if d < last_session] or days   # completed sessions only; the live one is excluded
    for key, n in (("20d", 20), ("52w", 250)):
        window = done[-n:]
        if len(window) >= min(n, 5):
            out[f"high_{key}"] = max(max(c["high"] for c in sessions[d]) for d in window)
            out[f"low_{key}"] = min(min(c["low"] for c in sessions[d]) for d in window)
            out[f"sessions_{key}"] = len(window)
    out["swings"] = swing_points(candles)
    return out


# ----------------------------------------------------------------------------- endpoint payload

async def chart_history(symbol: str, interval: str, range_key: str | None = None, *, before: int | None = None,
                        days: int | None = None, now: datetime | None = None, exchange: str = "",
                        steps: StepTimer | None = None, **deps) -> dict[str, Any]:
    """Payload for GET /zerodha/candles/history. ``range_key`` picks the window (1D..MAX); ``before`` (epoch s)
    asks for candles ending there (scroll-back), ``days`` overrides the range length; ``exchange`` (optional,
    NSE/BSE/NFO/BFO) steers the instrument lookup (an option's premium chart sends NFO/BFO). ``steps`` (T-1928) gets
    the read's Server-Timing steps: candles and day_candles (each read's own time; they run at once), reads (both
    done), levels (indicators and levels)."""
    now = now or datetime.now(timezone.utc)
    if interval not in INTERVAL_MINUTES:
        raise KiteHistoryError("Unsupported interval", 422)
    if range_key and range_key not in RANGE_DAYS:
        raise KiteHistoryError("Unsupported range", 422)
    span = days or RANGE_DAYS.get(range_key or "1D", 1)
    to_dt = datetime.fromtimestamp(before - 1, timezone.utc) if before else now
    from_dt = to_dt - timedelta(days=span)
    if range_key == "1D" and not before:   # weekends/holidays/pre-open: the last session, not an empty day
        from src.services import market_state_service as ms
        since = ms.previous_session(ms.ist_today(to_dt))   # the session before today; today's bars follow it
        from_dt = datetime.combine(since, datetime.min.time(), IST).astimezone(timezone.utc)
    steps = steps if steps is not None else StepTimer()

    async def timed(name, read):
        start = time.perf_counter()
        try:
            return await read
        finally:
            steps.steps[name] = round((time.perf_counter() - start) * 1000, 1)

    # T-2273 / T-3184 (in-app timing 7-11 Nov: market-data historical p95 0.8 s with the server's chart reads its
    # biggest caller; candles/history day_candles 251 ms on reads in session): the levels read COMPLETE prior days only
    # (compute_levels drops the chart's own session), yet their day read asked up to now, so in session every
    # LEVELS_DAY_TAIL_SECONDS per symbol it asked market-data for today's forming day candle, which is never held there:
    # one Kite call through the shared limiter each time, and this read waited up to TAIL_WAIT_SECONDS for it. The day
    # read now ends at the last second before today (IST): a held day, never today's forming one.
    levels_to = min(now, datetime.combine(now.astimezone(IST).date(), datetime.min.time(), IST) - timedelta(seconds=1))

    async def day_candles():
        try:   # 52-week / 20-day levels need day candles: cached day file, or one Kite request (cached afterwards)
            return (await get_candles(symbol, "day", now - timedelta(days=400), levels_to, exchange=exchange,
                                      tail_fresh_seconds=LEVELS_DAY_TAIL_SECONDS, now=now,
                                      tail_wait_seconds=TAIL_WAIT_SECONDS, **deps))["candles"]
        except KiteHistoryError:
            return None

    if interval == "day":
        data, day_rows = await timed("candles", get_candles(symbol, interval, from_dt, to_dt, exchange=exchange, now=now, **deps)), None
    else:
        # T-1928 (live 28 Oct: candles/history p95 2.1 s, the Charts and Trades pages' slowest read): the day candles of
        # the levels were read only after the chart's own candles answered, two gateway round trips one after the other.
        # They do not depend on each other, so both are read at once (a failed chart read still fails the answer).
        reads = await asyncio.gather(timed("candles", get_candles(symbol, interval, from_dt, to_dt, exchange=exchange, now=now,
                                                                  tail_wait_seconds=TAIL_WAIT_SECONDS, **deps)),
                                     timed("day_candles", day_candles()), return_exceptions=True)
        if isinstance(reads[0], BaseException):
            raise reads[0]
        data, day_rows = reads[0], (None if isinstance(reads[1], BaseException) else reads[1])
    steps.lap("reads")
    candles = data["candles"]
    if range_key == "1D" and not before and candles:
        last_session = _session(candles[-1])
        candles = [c for c in candles if _session(c) == last_session]
    daily = candles if interval == "day" else (day_rows if candles else None)
    indicators, levels = await asyncio.to_thread(   # T-1675: CPU work off the loop (the server's other reads go on)
        lambda: (compute_indicators(candles, index=data["is_index"]), compute_levels(candles, daily or [], interval)))
    steps.lap("levels")
    return {**data, "candles": candles, "range": range_key, "from": from_dt.isoformat(), "to": to_dt.isoformat(),
            "count": len(candles), "has_more": bool(candles),
            "indicators": indicators,
            "levels": levels,
            "limits": {"kite_max_days": KITE_MAX_DAYS, "ranges": RANGE_DAYS, "range_intervals": RANGE_INTERVALS},
            "disclaimer": "Research only. Candles come from Zerodha Kite; levels and indicators are display aids, not signals."}
