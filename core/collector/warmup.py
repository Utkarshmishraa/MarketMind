"""Warm-up history (design 3.5): nightly minute-history files plus Kite REST for today's missing minutes.

``load_minute_history`` costs zero API calls. ``fetch_today_minutes`` performs ONE read-only historical GET
through the shared Insight data service; Kite credentials and the shared rate limiter stay inside that service.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional, Protocol

from shared.contracts.kite_session import response_session_expired

from .bars import IST, SEGMENT, in_session, to_ist
from .types import Bar
from .telemetry import emitter

log = logging.getLogger("collector.warmup")


_emit = emitter(log)


class HistoricalFetchError(RuntimeError):
    """A Kite historical call failed. ``status`` is the HTTP status or 0. ``session_invalid`` is True when the Kite
    session must be renewed: Kite's 401/403 or the shared gateway's TOKEN_EXPIRED answer (HTTP 503, T-763)."""

    def __init__(self, message: str, status: int = 0, *, session_invalid: bool | None = None):
        super().__init__(message)
        self.status = status
        self.session_invalid = status in (401, 403) if session_invalid is None else session_invalid


class Limiter(Protocol):
    async def acquire(self) -> None: ...


class RateLimiter:
    """Spaces the engine's own history requests at least ``1/calls_per_second`` apart (design: <= 2.5 calls/s).

    T-1520: it no longer also takes a slot of the shared Kite budget (kite_limiter). The engine asks the market-data
    service, which takes the one Kite slot for the call it makes; the engine's extra reservation took a SECOND
    historical slot for every engine read (and showed it twice in the 'Kite API use' card)."""

    def __init__(self, calls_per_second: float = 2.5, clock=time.monotonic, sleep=asyncio.sleep):
        self.interval = 1.0 / calls_per_second
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self.calls = 0

    async def acquire(self) -> None:
        now = self._clock()
        wait = self._next - now
        self._next = max(now, self._next) + self.interval
        self.calls += 1
        if wait > 0:
            await self._sleep(wait)


def parse_kite_ts(value) -> datetime:
    """Kite candle timestamp -> aware IST datetime. Accepts ``2026-10-01T09:15:00+0530``, ``+05:30``,
    ``2026-10-01 09:15:00`` (taken as IST) and epoch seconds."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, IST)
    s = str(value).strip().replace(" ", "T", 1)
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":" and s[-4:].isdigit():
        s = s[:-2] + ":" + s[-2:]
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)


def _candles_to_bars(symbol: str, candles, source: str, segment: str = SEGMENT) -> List[Bar]:
    out: List[Bar] = []
    for c in candles:
        try:
            ts = parse_kite_ts(c[0])
            if not in_session(ts, segment):
                continue
            out.append(Bar(symbol, "1m", ts, float(c[1]), float(c[2]), float(c[3]), float(c[4]),
                           int(c[5]) if len(c) > 5 and c[5] is not None else 0, source, 0))
        except (ValueError, TypeError, IndexError):
            continue
    out.sort(key=lambda b: b.ts_open)
    return out


def observe_last_session(candles, upto: date) -> Optional[dict]:
    """RAW (not session-filtered) last stored session before ``upto``: its date, the open time of its last 1m candle
    and the candle count. Input to the data-vs-schedule check (T-360): filtered bars could never show a bar AFTER
    the scheduled close. Scans from the end (Kite files are in time order)."""
    day, last, n = None, None, 0
    for c in reversed(candles or []):
        try:
            ts = parse_kite_ts(c[0])
        except (ValueError, TypeError, IndexError):
            continue
        d = ts.date()
        if d >= upto:
            continue
        if day is None:
            day, last = d, ts
        elif d != day:
            break
        last = max(last, ts)
        n += 1
    if day is None:
        return None
    return {"date": day, "last_bar_open": last.time().replace(second=0, microsecond=0), "bars": n}


# Live 19 Nov 2026 (the collector at its 1 GiB limit, warm-up past the open, stalls of 4-20 s): a warm-up, a gap refill
# or a first-bar read of ONE symbol parsed its whole history file (every session ever fetched; the index files hold
# years of 1-minute candles) into Python lists and Bars to keep the newest ``max_sessions`` sessions. The file's writer
# (backtest.tools.fetch_minute_history) puts the header first and ``"candles": [...]`` last, in time order, so the
# newest sessions are the file's tail: only that tail is read and parsed. Technical bounds, no trading value:
_CANDLES_KEY = b'"candles": ['
HEADER_SCAN_BYTES = 1 << 20        # the header (symbol, span, quality, asked days, readjusted) sits inside this
TAIL_CANDLE_BYTES = 96             # more than one stored candle's text; a tail that proves short is read wider
TAIL_SESSION_MINUTES = 400         # more than the minutes of one session (375 / 385)
TAIL_SPARE_SESSIONS = 3            # sessions read beyond those asked: today's, a cut oldest one, a margin


def _tail_candles(path: Path, upto: date, max_sessions: int) -> Optional[tuple]:
    """(header fields, the file's newest candles) holding at least ``max_sessions`` whole sessions before ``upto``, or
    the whole candle list when the file holds fewer; None when the file is not in the writer's layout (the caller then
    parses it whole, as before). The oldest session of a cut tail may be partial and is dropped. Raises OSError /
    ValueError like a whole read."""
    limit = upto.isoformat()
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(HEADER_SCAN_BYTES)
        at = head.find(_CANDLES_KEY)
        if at < 0:
            return None
        meta = json.loads(head[:at].decode("utf-8") + '"candles": []}')
        first = at + len(_CANDLES_KEY)
        want = (int(max_sessions) + TAIL_SPARE_SESSIONS) * TAIL_SESSION_MINUTES * TAIL_CANDLE_BYTES
        while True:
            start = max(first, size - want)
            fh.seek(start)
            tail = fh.read().rstrip()
            whole = start == first
            if not whole:
                cut = tail.find(b"], [")
                if cut < 0:
                    return None
                tail = tail[cut + 3:]
            if not tail.endswith(b"]}"):
                return None
            candles = json.loads(b"[" + tail[:-1])
            if not all(isinstance(c, list) and c and isinstance(c[0], str) for c in candles[:1] + candles[-1:]):
                return None                      # epoch stamps or another shape: the whole-file path knows them
            if whole:
                return meta, candles, True
            days = sorted({c[0][:10] for c in candles})
            candles = [c for c in candles if c[0][:10] != days[0]]      # the cut session
            if sum(1 for d in days[1:] if d < limit) >= max_sessions:
                return meta, candles, False
            want *= 4


def load_minute_history(path: Path, upto: date, max_sessions: Optional[int] = None,
                        store_root: Optional[Path] = None, observe: Optional[dict] = None) -> List[Bar]:
    """1m bars from a ``replay_lab/data/minute_history/minute/<SYMBOL>.json`` file (``candles`` =
    ``[[ts,o,h,l,c,v]]``), source ``HIST``. Only sessions strictly BEFORE ``upto`` are returned (today's
    minutes come from REST/spool); ``max_sessions`` keeps the newest N sessions (bounded memory). A missing
    or unreadable file returns ``[]`` and is reported once as ``warmup_history_missing``.

    ``store_root`` (T-302): the Parquet store, read through the DuckDB view over backfill + live partitions. It only
    supplies sessions the JSON file lacks AND that precede the file's newest session (gaps / older history), or all
    sessions when the file is missing; newer sessions stay with the REST/spool path (and ``_prev_extra``). The file wins
    for every session it holds. Any store problem is ignored (fail soft to the file-only behaviour)."""
    path = Path(path)
    symbol = path.stem
    readjusted = False   # T-820: set from the file header below
    meta, bars = None, []
    if max_sessions:
        try:   # the newest sessions from the file's tail; anything unexpected takes the whole-file path below
            got = _tail_candles(path, upto, int(max_sessions))
        except (OSError, ValueError):
            got = None
        if got is not None:
            meta, candles, complete = {**got[0], "candles": got[1]}, got[1], got[2]
            bars = [b for b in _candles_to_bars(str(meta.get("symbol") or path.stem), candles, "HIST")
                    if b.ts_open.date() < upto]
            if not complete and len({b.ts_open.date() for b in bars}) < max_sessions:
                meta = None                       # the tail's sessions held too few session bars: read it whole
    try:
        if meta is None:
            meta = json.loads(path.read_text(encoding="utf-8"))
            bars = None
        symbol = str(meta.get("symbol") or path.stem)
        candles = meta.get("candles") or []
        readjusted = bool(meta.get("readjusted"))
    except (OSError, ValueError) as exc:
        _emit("warmup_history_missing", file=path.name, error=type(exc).__name__)
        if store_root is None:
            return []
        candles, bars = [], None
    if observe is not None:                       # T-360: raw last-session facts for the schedule validation
        seen = observe_last_session(candles, upto)
        if seen:
            observe.update(seen)
    if bars is None:
        bars = [b for b in _candles_to_bars(symbol, candles, "HIST") if b.ts_open.date() < upto]
    if store_root is not None and readjusted:
        # T-820: Kite re-adjusted this symbol's history (corporate action; the file was refetched whole). The store's
        # live-recorded sessions are NEVER adjusted, so mixing them in would put pre-split prices beside adjusted ones
        # (EMA200 / ATR jump). The adjusted file alone is the series.
        _emit("warmup_store_skipped_readjusted", symbol=symbol)
    elif store_root is not None:
        bars = _fill_from_store(bars, Path(store_root), symbol, upto, max_sessions)
    if max_sessions is not None and bars:
        days = sorted({b.ts_open.date() for b in bars})[-max_sessions:]
        keep = set(days)
        bars = [b for b in bars if b.ts_open.date() in keep]
    return bars


def _fill_from_store(bars: List[Bar], store_root: Path, symbol: str, upto: date,
                     max_sessions: Optional[int] = None) -> List[Bar]:
    """``max_sessions`` (19 Nov 2026): only the newest that many stored sessions before the file's newest one are read.
    A stored session can enter the newest ``max_sessions`` of the result only when fewer than that many sessions of the
    result are newer than it, and every stored session newer than it (before the file's newest) is in the result, so
    it is always among those read: the answer is the same as reading every stored session, which this used to do."""
    try:
        from .backfill import view_bars
        newest = max((b.ts_open.date() for b in bars), default=None)
        stored = view_bars(store_root, symbol, newest or upto, max_sessions) if max_sessions \
            else view_bars(store_root, symbol, upto)
    except Exception as exc:                                  # store/duckdb missing or unreadable: file-only history
        _emit("warmup_store_unavailable", symbol=symbol, error=type(exc).__name__)
        return bars
    have = {b.ts_open.date() for b in bars}
    newest = max(have) if have else None
    extra = [b for b in stored if b.ts_open.date() not in have and (newest is None or b.ts_open.date() < newest)]
    if not extra:
        return bars
    _emit("warmup_store_sessions", symbol=symbol, sessions=len({b.ts_open.date() for b in extra}))
    return sorted([*bars, *extra], key=lambda b: b.ts_open)


async def fetch_today_minutes(client, base: str, auth: str, token: int, symbol: str, start: datetime,
                              end: datetime, limiter: Optional[Limiter], segment: str = SEGMENT,
                              caller: str = "signal-engine", log_each: bool = True) -> List[Bar]:
    """GET ``{base}/api/market/historical/{token}/minute`` for ``[start, end]`` (source ``HIST``); bars outside the
    continuous session of ``segment`` are left out (T-1552: a leased option contract asks with ``FO``).
    ``caller``: the X-MarketMind-Caller tag, i.e. the lane (config/kite_limits.yaml; T-3593's first-bar read is normal).
    Raises ``HistoricalFetchError`` (status 403 means the session is invalid; never retried here)."""
    fmt = "%Y-%m-%d %H:%M:%S"
    try:
        resp = await client.get(f"{base.rstrip('/')}/api/market/historical/{int(token)}/minute",
                                params={"from": to_ist(start).strftime(fmt), "to": to_ist(end).strftime(fmt)},
                                headers={"X-MarketMind-Caller": caller})   # T-1313 caller tag
    except Exception as exc:                          # httpx.HTTPError and transport problems
        raise HistoricalFetchError(f"{symbol}: {type(exc).__name__}") from None
    if resp.status_code != 200:
        raise HistoricalFetchError(f"{symbol}: HTTP {resp.status_code}", resp.status_code,
                                   session_invalid=response_session_expired(resp))
    try:
        body = resp.json()
        if body.get("provider") != "KITE":
            raise ValueError("invalid provider")
        candles = body["candles"]
    except (ValueError, KeyError, TypeError):
        raise HistoricalFetchError(f"{symbol}: malformed response", resp.status_code) from None
    if log_each:   # T-3860: a caller that logs one line per pass (the first-bar read: 218 a pass) passes False
        _emit("warmup_rest_fetched", symbol=symbol, candles=len(candles))
    return _candles_to_bars(symbol, candles, "HIST", segment)
