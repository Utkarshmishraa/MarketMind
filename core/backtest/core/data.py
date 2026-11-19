"""Backtest data: read merged candle caches, and an incremental, resumable Kite historical fetch (read only).

Reading merges the backtest cache (``<root>/backtest/<interval>/<SYMBOL>.json``) with the existing replay caches
listed in ``config/backtest.yaml`` ``data.existing``; nothing existing is ever deleted or rewritten. With
``data.storage: gzip_yearly`` (T-225) the backtest's own cache is ``<interval>/<SYMBOL>/<YYYY>.json.gz`` plus a
``meta.json`` coverage record, written after every request chunk so a 10-year load resumes mid-symbol; a legacy
``<SYMBOL>.json`` file is still read and counts as coverage. T-2797: the coverage record is the exchange sessions the
own store asked of Kite (``asked``), never the existing caches' span; T-2798: a Kite re-adjustment (the shared
detector) refetches the whole stored span. ``plan()`` estimates a fetch without any request.

Fetching respects a configurable blackout (no request 08:45-15:45 IST on a day that is or may be a session) and pacing.
Market requests go through the Insight service's shared Kite client and limiter. Each file is written atomically
after its symbol completes, so a stopped run resumes where it left off.
"""
from __future__ import annotations

import asyncio
from bisect import bisect_right
import gzip
import json
import logging
import math
import sqlite3
import time as clock
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable

from shared.contracts.market_data_client import base_url, instruments as gateway_instruments
from shared.contracts.market_data_client import (history_mark, history_run, note_history_answer, note_history_no_answer,
                                                 note_history_retry, note_history_sent)
import shared.session
from shared.contracts import engine_bars
from shared.contracts.kite_session import LoginBackoff
from shared.contracts.kite_history import CONTINUOUS_SOURCE, READJUST_OVERLAP_DAYS, continuous_label, moved_closes
from shared.contracts.option_contract import Contract
from shared.session import IST
from shared.contracts.bar import Bar, bars_from_kite
from backtest.core import data_root, file_name, load_config, scheme_days
from backtest.kite_session import MESSAGE as KITE_SESSION_MESSAGE, KiteSessionInvalid, raise_if_session_invalid

log = logging.getLogger("backtest.core")


class BlackoutReached(RuntimeError):
    """The Kite blackout window started; the run stops (resumable)."""


class SessionExpired(RuntimeError):
    """The Kite login is not valid (Kite 401/403, market-data's TOKEN_EXPIRED or "not logged in" answer); the run stops
    at the first such answer (T-1739: it used to count every symbol as failed and end COMPLETE)."""


class SourceDown(RuntimeError):
    """T-1739: market-data cannot serve history at all (the connection fails, or it still answers 502/503/504 after the
    retries); the run stops instead of counting every remaining symbol as failed. ``error`` is the one line the batch
    runner classifies (a connection error naming market-data = DEPENDENCY_DOWN, retried in the night window)."""

    def __init__(self, error: str):
        super().__init__(error)
        self.error = error


def check_answer(response) -> None:
    """The universe fetch's login check (backtest.kite_session) plus market-data's "Kite is not logged in" answer
    (UNCONFIGURED, the same kite-login tag as TOKEN_EXPIRED): raise SessionExpired; any other answer passes. Reads
    only the answer already received, never another request."""
    try:
        raise_if_session_invalid(response)
    except KiteSessionInvalid as exc:
        raise SessionExpired(str(exc)) from exc
    if LoginBackoff().note(response):
        raise SessionExpired(f"{KITE_SESSION_MESSAGE} (HTTP {response.status_code}: Kite is not logged in)")


def unreachable(exc: BaseException) -> SourceDown:
    """A connection to market-data failed: the error line names the address (so the runner can tell which service)."""
    return SourceDown(f"httpx.{type(exc).__name__}: market-data not reachable at {base_url()} ({exc})")


async def _get(client, url: str, **kwargs):
    """One request to market-data; a failed connection is SourceDown (no symbol can be fetched without it)."""
    import httpx
    try:
        return await client.get(url, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise unreachable(exc) from exc


# ── reading ───────────────────────────────────────────────────────────────────────────────────────────────────

def _read_json(path: Path) -> dict:
    """A cache file: plain JSON, or gzip-compressed JSON when the name ends in .gz."""
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)
    return json.loads(path.read_text(encoding="utf-8"))


def _read_candles(path: Path) -> list[list]:
    try:
        return _read_json(path).get("candles") or []
    except (OSError, ValueError, EOFError):
        return []


def _read_meta(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in payload.items() if k != "candles"} | {"count": len(payload.get("candles") or []),
                                                                  "first": (payload.get("candles") or [[None]])[0][0],
                                                                  "last": (payload.get("candles") or [[None]])[-1][0]}


def _group_contracts(rows: list[dict], pool: dict | None = None) -> dict[str, list[Contract]]:
    """Contracts by underlying. ``pool`` (T-3480): one Contract object per distinct contract across every catalogue
    snapshot a Cache groups (a daily snapshot repeats almost all of the day before's ~90k contracts; each snapshot kept
    its own copies, so a worker grew by tens of MB with every snapshot it touched). Equal values, so equal results."""
    grouped: dict[str, list[Contract]] = {}
    for r in rows:
        fields = (r["tradingsymbol"], int(r["instrument_token"]), r["name"], date.fromisoformat(r["expiry"]),
                  float(r["strike"]), r["option_type"], int(r["lot_size"]),
                  float(r["tick_size"]) if r.get("tick_size") else None)   # T-4125: the master's tick, when kept
        if pool is None:
            contract = Contract(*fields)
        else:
            contract = pool.get(fields)
            if contract is None:
                contract = pool[fields] = Contract(*fields)
        grouped.setdefault(r["name"], []).append(contract)
    return grouped


def _read_json_or_empty(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# T-971: index of catalogue snapshots, parsed once per file version (path, mtime, size) instead of once per lookup.
_SNAPSHOT_INDEX: dict[tuple[str, str], tuple[tuple, list[tuple[datetime, str, Path]]]] = {}
_PAYLOADS: dict[tuple, dict] = {}


def _snapshot_candidates(catalogue_dir: Path, name: str) -> tuple[list[Path], tuple]:
    paths = [*(catalogue_dir / "snapshots").glob(f"{name}_*.json"), catalogue_dir / f"{name}.json"]
    signature = []
    for path in paths:
        try:
            st = path.stat()
        except OSError:
            continue
        signature.append((str(path), st.st_mtime_ns, st.st_size))
    return paths, tuple(sorted(signature))


def snapshot_entries(catalogue_dir: Path, name: str = "nfo_options") -> list[tuple[datetime, str, Path]]:
    """Every readable catalogue of ``name`` with an aware ``fetched_at``: (fetched_at, file name, path)."""
    catalogue_dir = Path(catalogue_dir)
    key = (str(catalogue_dir), name)
    paths, signature = _snapshot_candidates(catalogue_dir, name)
    hit = _SNAPSHOT_INDEX.get(key)
    if hit is None or hit[0] != signature:
        entries = []
        for path in paths:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                fetched_at = datetime.fromisoformat(str(payload["fetched_at"]).replace("Z", "+00:00"))
                if fetched_at.tzinfo is not None:
                    entries.append((fetched_at, path.name, path))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        hit = (signature, entries)
        _SNAPSHOT_INDEX[key] = hit
    return hit[1]


def snapshot_path_as_of(as_of: datetime, catalogue_dir: Path, name: str = "nfo_options") -> Path | None:
    """The file ``backtest.tools.catalogue._snapshot_as_of`` would pick: the newest catalogue whose aware
    ``fetched_at`` is at or before ``as_of`` (ties broken by file name), never a later one. The index is rebuilt
    whenever a candidate file appears, disappears or changes (path, mtime, size)."""
    if as_of.tzinfo is None:
        raise ValueError("NFO catalogue replay cutoff must include a timezone")
    eligible = [e for e in snapshot_entries(catalogue_dir, name) if e[0] <= as_of]
    return max(eligible, key=lambda e: (e[0], e[1]))[2] if eligible else None


def _snapshot_payload(path: Path) -> dict:
    """Small catalogues (index members) are kept parsed per file version; the NFO catalogue is grouped by Cache."""
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in _PAYLOADS:
        if len(_PAYLOADS) > 16:
            _PAYLOADS.clear()
        _PAYLOADS[key] = _read_json_or_empty(path)
    return _PAYLOADS[key]


def merge_candles(*sources: list[list]) -> list[list]:
    """Union by candle timestamp (later sources win); sorted by time."""
    merged = CandleMerge()
    for rows in sources:
        merged.add(rows)
    return merged.rows()


class CandleMerge:
    """``merge_candles`` over sources added one at a time (T-3480). While every row so far has a later timestamp than
    the one before (yearly partitions in order: the common case) the sources are only chained, with no timestamp dict;
    from the first repeated or earlier timestamp on, a dict keyed by timestamp (later sources win), whose overwritten
    rows are freed as soon as their source is. Same rows in the same order as one dict over all sources."""

    def __init__(self) -> None:
        self.parts: list[list] = []
        self.last: str | None = None
        self.by_ts: dict[str, list] | None = None

    def add(self, rows: list[list] | None) -> None:
        if not rows:
            return
        if self.by_ts is None:
            last = self.last
            for row in rows:
                key = str(row[0])
                if last is not None and not key > last:
                    break
                last = key
            else:
                self.parts.append(rows)
                self.last = last
                return
            self.by_ts = {str(row[0]): row for part in self.parts for row in part}
            self.parts = []
        for row in rows:
            self.by_ts[str(row[0])] = row

    def rows(self) -> list[list]:
        if self.by_ts is None:
            return [row for part in self.parts for row in part]
        return [self.by_ts[key] for key in sorted(self.by_ts)]


def by_session(bars) -> dict[date, list[Bar]]:
    grouped: dict[date, list[Bar]] = {}
    for bar in bars:
        grouped.setdefault(bar.session, []).append(bar)
    return grouped


def resample(bars: list[Bar], minutes: int) -> list[Bar]:
    """Aggregate finer bars into ``minutes`` buckets aligned to the session clock (open + k*minutes; T-492: the open
    comes from config/session_schedule.yaml, 09:15 in every era so far; 00:00 IST on a date no era covers). Every bucket
    is returned, a forming last one too. T-2988: the arithmetic is shared.contracts.engine_bars.resample (FETCH_START)."""
    return [Bar(b.at.astimezone(IST), b.open, b.high, b.low, b.close, b.volume)
            for b in engine_bars.resample(bars, minutes, engine_bars.FETCH_START, open_of=_bar_ts)]


def _bar_ts(bar: Bar) -> datetime:
    return bar.ts


# T-1741 (docs/designs/backtest-data-freshness.md 2.4 / P4): labels of a session filled from Kite data already on disk
# when the backtest's own Kite cache lacks it (the night fetch failed). Both are Kite data with the same bar definition;
# the next Kite fetch replaces them (a session it brings is no longer filled). Own recordings (LIVE_RECORDED: the
# signal engine's bars_1m / ticks, the quote tapes) are never a fill source (T-1743).
KITE_RESAMPLED_1M, KITE_EVENING_CACHE = "KITE_RESAMPLED_1M", "KITE_EVENING_CACHE"
INTERVAL_MINUTES = {"minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15, "30minute": 30,
                    "60minute": 60}   # minutes per Kite intraday interval (unit conversion)


def _kite_ts(stamp: str) -> str:
    """'2026-10-23T00:00:00+05:30' (the VIX CSV) -> '2026-10-23T00:00:00+0530' (Kite candles), so both stores key
    one bar by the same timestamp."""
    return stamp[:-3] + stamp[-2:] if len(stamp) > 6 and stamp[-3] == ":" and stamp[-6] in "+-" else stamp


def full_session_bars(session: date, interval: str, index: bool = False) -> int | None:
    """Bars of one complete ``interval`` session on ``session``, from the session schedule (shared.session, the one
    owner of market hours), or None (no era for that day). ``day``: one bar. Stock candles span the CM_CAS continuous
    session (T-492); index candles run to the CM non-CAS close (Kite's index series, as the minute archive keeps them:
    data_quality.INDEX_BAR_END). Batch 2 review (24 Oct): the full count was the newest cached session's
    own count, so a short or special previous session (Muhurat) let an incomplete one pass as full."""
    if interval == "day":
        return 1
    step = INTERVAL_MINUTES.get(interval)
    minutes = shared.session.load().session_minutes(session, "CM_NONCAS" if index else "CM_CAS", any_day=True) if step else None
    return math.ceil(minutes / step) if minutes else None


def _is_index(config: dict, symbol: str) -> bool:
    fetch = config.get("fetch") or {}
    return symbol in set((fetch.get("index_symbols") or {}).values()) or symbol == fetch.get("vix_symbol")


# T-2799 (5 Nov coverage report): the merged series the replay reads used 453 invalid 5-minute bars (open 0 on
# 2018-12-14 ...) and 8 invalid daily bars, because only the minute archive ran the validity check. Every stock / index
# series is now checked by THE one check (data_quality.split_valid, the minute archive's; index bars to the CM_NONCAS
# close by data_quality.keep_index_tail) when it is read; option premiums are never checked by it (its docstring).
def valid_candles(rows: list[list], kind: str, index: bool) -> tuple[list[list], list[dict]]:
    """(rows kept, refused rows with reasons) of one ``kind`` (day / Kite intraday interval) series; any other kind
    (options_minute) is returned unchanged."""
    minutes = 1440 if kind == "day" else INTERVAL_MINUTES.get(kind)
    if minutes is None or not rows:
        return rows, []
    from data_quality import keep_index_tail, split_valid
    label = "INDEX" if index else "STOCK"
    kept, refused = split_valid(rows, kind=label, interval_minutes=minutes)
    if minutes < 1440:
        tail, refused = keep_index_tail(refused, label)
        if tail:
            kept = merge_candles(kept, tail)
    return kept, refused


# T-2799: bars from before a listing or under a reused instrument token (RAINBOW x680 after a 721-session hole,
# DELHIVERY x86, KFINTECH x27, IRFC x0.028, TARC, PTCIL, RATEGAIN, AARTIPHARM, BECTORFOOD in the 5 Nov report). The
# repository holds no listing date or token history for the backtest (Kite's instrument list has neither), so the
# evidence rule of the report decides: the bars before a hole of at least LISTING_GAP_SESSIONS exchange sessions that
# is followed by an open more than LISTING_JUMP times (or less than 1/LISTING_JUMP of) the last close before it are
# not this instrument's. HEURISTIC (UNCALIBRATED), not a market rule: a real gap or an unadjusted split of x10 after
# a month without trading is not seen in the data; a jump without such a hole (PRIVISCL, SUVEN) is not cut.
LISTING_GAP_SESSIONS = 20
LISTING_JUMP = 10.0


def listing_start(rows: list[list], index: bool) -> str | None:
    """The ISO session from which a stock series is the instrument's own (the latest such cut), or None (no cut;
    indices never). ``rows``: valid candles sorted by time."""
    if index or not rows:
        return None
    first_open: dict[str, float] = {}
    last_close: dict[str, float] = {}
    for row in rows:
        day = str(row[0])[:10]
        first_open.setdefault(day, float(row[1]))
        last_close[day] = float(row[4])
    held = list(first_open)
    schedule = shared.session.load()
    cut = None
    for a, b in zip(held, held[1:]):
        ratio = first_open[b] / last_close[a] if last_close[a] > 0 else 0.0
        if 1 / LISTING_JUMP <= ratio <= LISTING_JUMP:
            continue
        day, end, missing = date.fromisoformat(a) + timedelta(days=1), date.fromisoformat(b), 0
        while day < end and missing < LISTING_GAP_SESSIONS:
            missing += bool(schedule.may_be_session(day))
            day += timedelta(days=1)
        if missing >= LISTING_GAP_SESSIONS:
            cut = b
    return cut


# T-2811 (5 Nov 2026, the nightly volume copy): NIFTY NEXT 50's 5-minute store held another instrument's bars from its
# first session (17 Oct 2016) to Jan 2019 (closes about 2,100-2,600, then about 15,000, while its daily closes were
# 21,600-31,300), and PIIND's 5-minute bars of 19 sessions of Dec 2018 / Jan 2019 sat at about 1/9 of its daily close:
# token contamination. The per-bar check (split_valid) only refused the bars at a jump, so the rest of each such day
# was replayed. An intraday session is now refused whole when one of its prices lies outside its own daily bar's
# low..high by more than data_quality.MAX_JUMP_PCT (the one jump limit, settings registry data.candle_max_jump_pct): a
# real intraday close is always inside the session's range; a session without a daily bar is not judged here. On the
# same copy it also refuses 11 of the first 120 stock series' listing day (a 09:15 bar at a price far from the
# session's range, before the listing's first trade), never another session of theirs.
# T-2807 (5 Nov 2026): PIIND's 09:15 bar opened at 79.35 and closed at 852, and single-bar wicks a few thousand times
# (PRIVISCL) or a twentieth (SUVEN) of the day's level passed, because only the closes were judged: the same rule now
# judges every price of a bar (open, high, low, close; a real print is always inside the session's daily range).
PRICES = (("close", 4), ("open", 1), ("high", 2), ("low", 3))


def foreign_sessions(rows: list[list], bands: dict[str, tuple[float, float]]) -> dict[str, str]:
    """{ISO session: reason} of the intraday sessions in ``rows`` whose bars are not the instrument's (``bands``: the
    daily bar's (low, high) per session). Pure."""
    from data_quality.validate import MAX_JUMP_PCT
    factor = 1 + MAX_JUMP_PCT / 100
    out: dict[str, str] = {}
    for row in rows:
        day = str(row[0])[:10]
        band = bands.get(day)
        if day in out or band is None:
            continue
        low, high = band
        for name, i in PRICES:   # T-2807: every price of a bar, not only its close (a bad first-bar open / wick)
            price = float(row[i])
            if price < low / factor or price > high * factor:
                out[day] = f"{name} {price:g} at {str(row[0])[11:16]} outside the daily bar's range {low:g}..{high:g}"
                break
    return out


class Cache:
    """Read-only merged view of the backtest cache and the existing replay caches under one data root."""

    def __init__(self, root: Path, config: dict) -> None:
        self.root, self.config = Path(root), config
        data = config.get("data") or {}
        self.own = self.root / data.get("cache_dir", "backtest")
        self.existing = data.get("existing") or {}
        self._contracts: dict[str, dict[str, list[Contract]]] = {}
        self._by_file: dict[str, dict[str, list[Contract]]] = {}
        self.readjusted_symbols: dict[tuple[str, str], str] = {}   # T-820: (kind, symbol) -> when Kite re-adjusted it
        self._captured: dict[str, list[Contract]] | None = None     # T-1583: captured option contracts, read once
        self.fill = data.get("evening_fill") or {}                  # T-1741: Kite data on disk for a missed session
        self.filled: dict[tuple[str, str], dict[date, str]] = {}    # (kind, symbol) -> {session: fill source}
        self.refused: dict[tuple[str, str], dict] = {}             # T-2799: (kind, symbol) -> what the check dropped
        self._bands: dict[str, dict[str, tuple[float, float]]] = {}  # T-2811: symbol -> daily (low, high) per session
        self._contract_pool: dict[tuple, Contract] = {}             # T-3480: one object per contract, every snapshot

    def _paths(self, kind: str, symbol: str) -> list[Path]:
        own = self.own / kind / f"{file_name(symbol)}.json"
        rest = [self.root / p.format(symbol=symbol, file=file_name(symbol), name=symbol)
                for p in self.existing.get(kind) or []]
        parts = sorted(self.partition_dir(kind, symbol).glob("*.json.gz"))
        # the backtest's own (newest) copies win on duplicate timestamps; yearly partitions after the legacy file.
        # The last element is always own-cache data: callers that need "existing caches only" drop own paths.
        return rest + [own] + parts

    def existing_paths(self, kind: str, symbol: str) -> list[Path]:
        """Paths of the other replay caches only (never written by the backtest)."""
        return [self.root / p.format(symbol=symbol, file=file_name(symbol), name=symbol)
                for p in self.existing.get(kind) or []]

    def partition_dir(self, kind: str, symbol: str) -> Path:
        return self.own / kind / file_name(symbol)

    def own_meta(self, kind: str, symbol: str) -> dict:
        """Coverage of the backtest's own cache: the yearly partitions' meta.json, else the legacy file's meta."""
        meta_path = self.partition_dir(kind, symbol) / "meta.json"
        if meta_path.is_file():
            try:
                return json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
        legacy = self.own / kind / f"{file_name(symbol)}.json"
        return _read_meta(legacy) if legacy.is_file() else {}

    def payloads(self, kind: str, symbol: str) -> list[tuple[Path, dict]]:
        """(path, parsed file) of every readable cache file of one series, in merge order (``_paths``). T-2645: the
        coverage report reads each file once and passes them to ``candles``."""
        return list(self._each_payload(kind, symbol))

    def _each_payload(self, kind: str, symbol: str):
        """``payloads`` one file at a time (T-3480: ``candles`` merges each before the next is read)."""
        for p in self._paths(kind, symbol):
            if not p.is_file():
                continue
            try:
                payload = _read_json(p)
            except (OSError, ValueError, EOFError):
                continue
            yield p, payload

    def candles(self, kind: str, symbol: str, payloads: list[tuple[Path, dict]] | None = None) -> list[list]:
        # T-820: when Kite re-adjusted this symbol (corporate action), the refetched archive file carries a 'readjusted'
        # header and is the one consistent series. The backtest's own older copies hold UNADJUSTED candles and would win
        # on duplicate timestamps (pre-split prices beside adjusted ones), so they are not merged in. Each file is read once.
        # T-2798: the backtest's own yearly store refetched whole after a re-adjustment (its meta.json 'readjusted'
        # header) is such a consistent series too; the evening caches and older copies then never override it.
        # T-3480: files are read one at a time and merged as they come (CandleMerge), so a series never holds every
        # file's parsed rows plus a timestamp dict of them at once.
        existing = set(self.existing_paths(kind, symbol))
        partitions = self.partition_dir(kind, symbol)
        own_readjusted = (self.own_meta(kind, symbol).get("readjusted") if (partitions / "meta.json").is_file()
                          else None)
        series: CandleMerge | None = CandleMerge()
        adjusted: CandleMerge | None = None   # once a re-adjusted file is seen, only re-adjusted files count
        source = self._each_payload(kind, symbol) if payloads is None else payloads
        for p, payload in source:
            rows = payload.get("candles") or []
            if p in existing and payload.get("readjusted"):
                adjusted, series = adjusted or CandleMerge(), None
                adjusted.add(rows)
                self.readjusted_symbols[(kind, symbol)] = str((payload["readjusted"] or {}).get("detected_at", ""))
            elif own_readjusted and p.parent == partitions:
                adjusted, series = adjusted or CandleMerge(), None
                adjusted.add(rows)
                self.readjusted_symbols[(kind, symbol)] = str(own_readjusted.get("detected_at", ""))
            elif series is not None:
                series.add(rows)
            del payload, rows
        merged = (adjusted if adjusted is not None else series).rows()
        del source, series, adjusted
        return self._checked(kind, symbol, self._vix_fill(kind, symbol, merged))

    def _checked(self, kind: str, symbol: str, rows: list[list]) -> list[list]:
        """T-2799: the merged series without invalid bars (``valid_candles``) and without the bars from before the
        instrument's own series starts (``listing_start``; T-4134: or its latest recorded scheme-of-arrangement ex-date,
        ``scheme_days``) and (T-2811) without the intraday sessions whose bars are
        another instrument's (``foreign_sessions`` against the daily bars); what was dropped is kept in ``refused``
        (the coverage report prints it), never dropped silently."""
        index = _is_index(self.config, symbol)
        kept, refused = valid_candles(rows, kind, index)
        foreign = foreign_sessions(kept, self._day_bands(symbol)) if kind in INTERVAL_MINUTES and kept else {}
        in_range = [r for r in kept if str(r[0])[:10] in foreign] if foreign else []
        if in_range:
            kept = [r for r in kept if str(r[0])[:10] not in foreign]
        cut = listing_start(kept, index) if kind in INTERVAL_MINUTES or kind == "day" else None
        # T-4134: the stock's latest recorded scheme-of-arrangement (demerger) ex-date: the stored bars before it are
        # the company before the scheme, on another scale (HEG 728 -> 260 on 7 Sep 2026), so the series starts there
        scheme = (scheme_days.series_start(symbol)
                  if not index and (kind in INTERVAL_MINUTES or kind == "day") else None)
        if scheme and (cut is None or scheme > cut):
            cut = scheme
        else:
            scheme = None
        before = [r for r in kept if str(r[0])[:10] < cut] if cut else []
        if before:
            kept = kept[len(before):]
        if refused or before or in_range:
            self.refused[(kind, symbol)] = {"invalid": len(refused), "invalid_sample": refused[:3],
                                            "before_listing": len(before), "series_start": cut,
                                            **({"scheme_day": scheme} if scheme and before else {}),
                                            **({"foreign_sessions": len(foreign), "foreign_bars": len(in_range),
                                                "foreign_first": min(foreign), "foreign_last": max(foreign),
                                                "foreign_sample": foreign[min(foreign)]} if in_range else {})}
        else:
            self.refused.pop((kind, symbol), None)
        return kept

    def _day_bands(self, symbol: str) -> dict[str, tuple[float, float]]:
        """T-2811: the checked daily bars' (low, high) per ISO session of ``symbol``, read once per Cache."""
        if symbol not in self._bands:
            self._bands[symbol] = {str(r[0])[:10]: (float(r[3]), float(r[2])) for r in self.candles("day", symbol)}
        return self._bands[symbol]

    def _vix_fill(self, kind: str, symbol: str, rows: list[list]) -> list[list]:
        """T-1741: INDIA VIX sessions after the newest Kite-cached one, from the evening ``vix_history`` CSV (Kite,
        ``evening_fill.vix_csv``), only with a full bar count (day: one bar; 5-minute: the schedule's full index session,
        ``full_session_bars``). Never under a Kite-cached session; a later Kite fetch replaces them."""
        pattern = self.fill.get("vix_csv")
        if (not pattern or not rows or kind not in ("day", "5minute")
                or symbol != (self.config.get("fetch") or {}).get("vix_symbol")):
            return rows
        path = self.root / str(pattern).format(interval=kind)
        try:
            import csv
            with path.open(newline="", encoding="utf-8") as handle:
                stored = [[_kite_ts(r["ts_ist"]), float(r["open"]), float(r["high"]), float(r["low"]),
                           float(r["close"]), 0] for r in csv.DictReader(handle)]
        except (OSError, KeyError, ValueError):
            return rows
        newest = str(rows[-1][0])[:10]
        later: dict[str, list[list]] = {}
        for row in stored:
            if row[0][:10] > newest:
                later.setdefault(row[0][:10], []).append(row)
        extra = []
        for day, got in sorted(later.items()):
            session = date.fromisoformat(day)
            need = full_session_bars(session, kind, index=True)
            if need is not None and len(got) >= need:
                extra += got
                self.filled.setdefault((kind, symbol), {})[session] = KITE_EVENING_CACHE
        return merge_candles(rows, extra) if extra else rows

    def bars(self, kind: str, symbol: str) -> list[Bar]:
        return bars_from_kite(self.candles(kind, symbol), release=True)   # T-3480: the rows are this call's own

    def evening_bars(self, interval: str, symbol: str) -> list[Bar]:
        """T-1741: the evening Kite bars of ``interval`` for ``symbol`` (``evening_fill.stock_<interval>``, e.g. the
        replay universe's 15-minute file); [] when not configured. Read only by ``intraday_bars`` for a missed session."""
        pattern = self.fill.get(f"stock_{interval}")
        if not pattern:
            return []
        rows = _read_candles(self.root / str(pattern).format(symbol=symbol, file=file_name(symbol)))
        return bars_from_kite(valid_candles(rows, interval, _is_index(self.config, symbol))[0])   # T-2799

    def daily(self, symbol: str) -> list[Bar]:
        return self.bars("day", symbol)

    def continuous_futures(self, underlying: str, adjusted: bool = True, dated: dict | None = None) -> dict:
        """T-3393 / T-3423: Kite's continuous futures DAY series of an F&O underlying (``fetch`` kind CONTINUOUS_KIND), kept
        apart from every spot / per-contract series and never merged into them: {"bars", "segments" (split at F&O exit /
        re-entry holes: a rule runs per segment, no bar bridged), "gaps", "provenance" (the store's KITE_CONTINUOUS label
        plus "label" and "method"), "refused" (the day check's drops)}.

        ``adjusted`` (default): THE one adjusted series (backtest.core.continuous: rolls, splits / bonuses and hole links
        ratio back-adjusted against the underlying's cash / index day bars). With no cash day series to measure against it
        fails closed: no bars, the reason in provenance. ``adjusted=False``: the bars as Kite stitched them, labelled
        "raw: carry-cost reads only" (the roll cost a futures holder pays); never a rule's price series.
        ``dated`` (T-3411): {expiry: {session: bar}} of the underlying's NSE futures contracts (the F&O end-of-day store,
        ``fo_bhavcopy.Store.future_bars``, passed by the caller): the rolls are then measured on them where they match.
        Empty bars and provenance None when nothing is stored."""
        from backtest.core import continuous
        from shared.contracts.kite_names import index_spot_name
        directory = self.partition_dir(CONTINUOUS_KIND, underlying)
        meta = self.own_meta(CONTINUOUS_KIND, underlying)
        if meta.get("series") != CONTINUOUS_SOURCE:
            return {"bars": [], "provenance": None, "refused": []}
        rows = merge_candles(*(_read_candles(p) for p in sorted(directory.glob("*.json.gz"))))
        kept, refused = valid_candles(rows, "day", False)
        spot = index_spot_name(underlying)
        fut, cash = bars_from_kite(kept), self.daily(spot)
        if not adjusted:
            found = continuous.gaps(fut, cash)
            return {"bars": fut, "segments": continuous.segments(fut, found), "gaps": found, "refused": refused,
                    "provenance": {**meta, "label": continuous.RAW_LABEL, "method": continuous.RAW_METHOD,
                                   "gaps_measured": bool(cash)}}
        label = {"label": continuous.ADJUSTED_LABEL, "method": continuous.ADJUSTED_METHOD}
        if not cash:
            return {"bars": [], "segments": [], "gaps": [], "refused": refused,
                    "provenance": {**meta, **label, "adjustment": None,
                                   "unavailable": f"no cash day series {spot} to measure the steps against"}}
        reference = ("NSE_DATED_CONTRACTS where they match, else SPOT_REFERENCED" if dated
                     else "SPOT_REFERENCED (no NSE dated contracts passed)")
        out = continuous.adjust(underlying, fut, cash, (self.config.get("engine") or {}).get("modelled") or {}, dated=dated)
        return {"bars": out["bars"], "segments": out["segments"], "gaps": out["gaps"], "refused": refused,
                "provenance": {**meta, **label, "adjustment": out["adjustment"], "roll_reference": reference}}

    def option_minutes(self, tradingsymbol: str) -> list[Bar]:
        return self.bars("options_minute", tradingsymbol)

    # Kite NFO catalogue cached by backtest.tools.catalogue (read from the data root, not the module folder).
    def contracts(self, as_of: datetime | None = None) -> dict[str, list[Contract]]:
        """The catalogue in force at ``as_of`` (point in time), or the current one. T-971: the snapshot is chosen
        from an index parsed once (``snapshot_path_as_of``) and grouped once per snapshot file, not once per
        session: a 2-year replay asked for ~500 cutoffs and re-parsed every ~6 MB snapshot for each of them."""
        key = as_of.isoformat() if as_of is not None else "CURRENT"
        if key not in self._contracts:
            if as_of is not None:
                path = snapshot_path_as_of(as_of, self.root / "catalogue")
                file_key = str(path) if path is not None else "NONE"
                if file_key not in self._by_file:
                    payload = _read_json_or_empty(path) if path is not None else {}
                    self._by_file[file_key] = _group_contracts(payload.get("rows") or [], self._contract_pool)
                self._contracts[key] = self._by_file[file_key]
            else:
                path = self.root / "catalogue" / "nfo_options.json"
                try:
                    rows = json.loads(path.read_text(encoding="utf-8")).get("rows") or []
                except (OSError, ValueError):
                    rows = []
                self._contracts[key] = _group_contracts(rows, self._contract_pool)
        return self._contracts[key]

    def underlyings(self) -> list[str]:
        return sorted(self.contracts())

    def captured_contracts(self) -> dict[str, list[Contract]]:
        """T-1583: every option contract whose 1-minute bars the backtest captured (``options_minute`` files with their
        contract header), grouped by underlying. Which of them were listed on a session is decided from their bars
        (``engine.traded_catalogue``), never from a later catalogue."""
        if self._captured is None:
            grouped: dict[str, list[Contract]] = {}
            for path in sorted((self.own / "options_minute").glob("*.json")):
                h = _option_header(path)
                try:
                    contract = Contract(str(h["symbol"]), int(h["instrument_token"]), str(h["underlying"]),
                                        date.fromisoformat(str(h["expiry"])[:10]), float(h["strike"]),
                                        str(h["option_type"]), int(h["lot_size"]))
                except (KeyError, TypeError, ValueError):
                    continue      # no contract header: it cannot be placed in a catalogue
                grouped.setdefault(contract.underlying, []).append(contract)
            self._captured = grouped
        return self._captured


def _minute_bars_besides(cache, symbol: str, have: set[date]) -> list[Bar]:
    """The 1-minute bars of ``symbol`` on sessions outside ``have``: what ``intraday_bars`` reads of the archive.

    T-3480: on a Cache the archive's files are first only scanned for their sessions, one file at a time; when every one
    is in ``have`` (the 5-minute series is complete: the usual night) nothing more is read, since the check of the
    archive only ever drops rows. Otherwise the archive is read and checked whole as before and only the rows outside
    ``have`` become Bars (the whole archive was turned into ~1 M Bars to use a few sessions). A row stamped in IST names
    its session in its first 10 characters; any other stamp is parsed as a Bar would be."""
    if not isinstance(cache, Cache) or type(cache).bars is not Cache.bars:
        return cache.bars("minute", symbol)
    held = {d.isoformat() for d in have}

    def session_of(stamp) -> str:
        text = str(stamp)
        if len(text) >= 16 and text[10] == "T" and (text.endswith("+0530") or text.endswith("+05:30")):
            return text[:10]
        try:
            return bars_from_kite([[stamp, 0, 0, 0, 0, 0]])[0].session.isoformat()
        except (TypeError, ValueError):
            return "?"   # unreadable: never in ``have``, so the full read below decides
    if all(session_of(row[0]) in held for _, payload in cache._each_payload("minute", symbol)
           for row in payload.get("candles") or []):
        return []
    rows = cache.candles("minute", symbol)
    wanted = [row for row in rows if session_of(row[0]) not in held]
    del rows
    return bars_from_kite(wanted, release=True)


def intraday_bars(cache, interval: str, symbol: str, *,
                  coarse: str | None = None) -> tuple[list[Bar], dict[date, str]]:
    """The ``interval`` (5-minute) series a replay layer reads, and the sessions filled for it: the cached bars plus
    the sessions only the Kite 1-minute archive holds, resampled (the one copy of what modelled_trades and
    equity_trades each did inline). ``cache`` needs ``bars(kind, symbol)``; ``evening_bars`` is optional.

    T-1741: a session AFTER the newest cached ``interval`` session (the night fetch failed) joins only with a full bar
    count (its minutes cover the full session of its own day in the session schedule, ``full_session_bars``; 23 Oct
    NIFTY 1-minute had 360 of 375 and is refused) and is returned as filled (KITE_RESAMPLED_1M).
    ``coarse`` (the EQUITY layer: "15minute") also admits, for such a session the 1-minute archive lacks, the evening
    Kite bars of that interval (``Cache.evening_bars``) with the same full count (KITE_EVENING_CACHE); the caller
    resamples to ``coarse`` anyway. Sessions up to the newest cached one join as before, so results on days the Kite
    cache holds stay identical; a session the next Kite fetch brings is cached and no longer filled."""
    minutes = INTERVAL_MINUTES[interval]
    raw = cache.bars(interval, symbol)
    if minutes <= 1:
        return raw, {}
    have = {b.session for b in raw}
    newest = max(have) if have else None
    index = _is_index(getattr(cache, "config", None) or {}, symbol)
    filled: dict[date, str] = {}

    def full(session: date, covered: int) -> bool:   # covered: minutes; the full count is the session's own schedule
        bars = full_session_bars(session, interval, index)
        return bars is not None and covered >= bars * minutes

    extra: list[Bar] = []
    for session, rows in by_session(_minute_bars_besides(cache, symbol, have)).items():
        if session in have:
            continue
        if newest is not None and session > newest:
            if not full(session, len(rows)):
                continue
            filled[session] = KITE_RESAMPLED_1M
        extra += resample(rows, minutes)
    evening = getattr(cache, "evening_bars", None)
    if coarse and evening is not None and newest is not None:
        step = INTERVAL_MINUTES[coarse]
        for session, rows in by_session(evening(coarse, symbol)).items():
            if session > newest and session not in filled and full(session, len(rows) * step):
                filled[session] = KITE_EVENING_CACHE
                extra += rows
    return sorted(raw + extra, key=lambda b: b.ts), filled


def nse_symbol(underlying: str, config: dict) -> str:
    """NFO underlying name -> the NSE tradingsymbol whose candles describe it (indices map to their index name)."""
    return ((config.get("fetch") or {}).get("index_symbols") or {}).get(underlying, underlying)


def strike_step(contracts: list[Contract], near: float | None = None) -> float | None:
    """Median spacing of distinct strikes of the nearest expiry, around ``near`` when given."""
    if not contracts:
        return None
    expiry = min(c.expiry for c in contracts)
    strikes = sorted({c.strike for c in contracts if c.expiry == expiry})
    if len(strikes) < 2:
        return None
    if near is not None:
        i = bisect_left(strikes, near)
        strikes = strikes[max(0, i - 6):i + 6]
    gaps = [b - a for a, b in zip(strikes, strikes[1:]) if b > a]
    return float(median(gaps)) if gaps else None


def priority_symbols(root: Path, config: dict, today: date | None = None) -> list[str]:
    """Underlyings (and contract tradingsymbols, prefixed 'NFO:') of ideas in the last N sessions, newest first."""
    data, fetch = config.get("data") or {}, config.get("fetch") or {}
    sessions = int(fetch.get("priority_sessions", 10))
    seen: dict[str, str] = {}
    for rel in data.get("idea_databases") or []:
        path = (root / rel).resolve()
        if not path.is_file():
            continue
        try:  # read-only URI; never creates or modifies the database
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
            conn.execute("PRAGMA busy_timeout = 30000")
            try:
                rows = conn.execute("SELECT symbol, opened_session, payload_json FROM ideas "
                                    "ORDER BY opened_session DESC LIMIT 20000").fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            continue
        days = sorted({r[1] for r in rows if r[1]}, reverse=True)[:sessions]
        for symbol, session, payload in rows:
            if session not in days or not symbol:
                continue
            seen.setdefault(symbol, session)
            try:
                contract = (json.loads(payload) or {}).get("contract") or {}
            except ValueError:
                contract = {}
            if contract.get("tradingsymbol"):
                seen.setdefault(f"NFO:{contract['tradingsymbol']}", session)
    return [s for s, _ in sorted(seen.items(), key=lambda kv: kv[1], reverse=True)]


# ── blackout and pacing ───────────────────────────────────────────────────────────────────────────────────────

def in_blackout(now: datetime, config: dict) -> bool:
    """backtest.yaml fetch.blackout_ist through the one blackout rule (jobs.blackout, G8 #5): on any day
    that is or may be a session (UNKNOWN fails closed), bounds resolved in that day's schedule era."""
    from jobs import blackout
    window = (config.get("fetch") or {}).get("blackout_ist") or {}
    if not window:
        return False
    return blackout.active(now, window["start"], window["end"])


def fetch_refusal(now: datetime, config: dict) -> str | None:
    """Why a Kite fetch may not ask anything at ``now``, else None: the change freeze (shared.session.change_freeze,
    the one window of deploy/ops.conf; T-3225 follow-up, owner 8 Nov) or the fetch blackout (``in_blackout``)."""
    frozen = shared.session.change_freeze(now)
    if frozen["held"]:
        return f"change freeze {frozen['start']}-{frozen['end']} IST on {frozen['day']} ({frozen['clock']} now)"
    if in_blackout(now, config):
        return "inside the Kite fetch blackout window"
    return None


class Pacer:
    """Rate limit + blackout + runtime cap, checked before every request."""

    def __init__(self, config: dict, now: Callable[[], datetime] | None = None) -> None:
        fetch = config.get("fetch") or {}
        self.config = config
        self.interval = 1.0 / float(fetch.get("rate_limit_per_second", 2.0))
        self.deadline = clock.monotonic() + float(fetch.get("max_runtime_minutes", 300)) * 60
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.next_at, self.requests = 0.0, 0

    async def wait(self) -> None:
        refusal = fetch_refusal(self.now(), self.config)
        if refusal:
            raise BlackoutReached(f"reached: {refusal}")
        if clock.monotonic() > self.deadline:
            raise BlackoutReached("max_runtime_minutes reached")
        current = clock.monotonic()
        if current < self.next_at:
            await asyncio.sleep(self.next_at - current)
        self.next_at = max(current, self.next_at) + self.interval
        self.requests += 1
        # The Insight market-data service owns the shared Kite limiter.


# ── bar finality (T-1740) ─────────────────────────────────────────────────────────────────────────────────────

def coverage_end(now: datetime, kind: str, provisional: date | None = None) -> datetime:
    """The latest moment a fetch made at ``now`` may record as covered (``meta.json`` / file ``to``), so coverage is
    never sealed past bar finality (shared.session.bars_final_at: intraday bars at the F&O close + the settle, day bars
    at the end of the CM post-close session + the settle, ~16:05 IST in the CAS era):

    - bars final (or no session since): ``now``;
    - not final yet, or the calendar cannot say (fail closed): the open of the session that is not final, so the next
      run re-reads that whole session and Kite's final bars replace the early ones (later wins on equal timestamps);
    - day bars of ``provisional`` (T-2073: the chain's session, ``fetch --session``): at most that session's open, so
      the next night's chain re-reads its day bar once and a late correction replaces it (INDIA VIX closed 22 Oct at
      15.73 in the evening, 15.76 at 01:30; no Kite or NSE document says when a day close settles). One bar more in a
      window the next run requests anyway: no extra request."""
    final = shared.session.bars_final_at(now, day_bars=kind == "day")
    if final is not None and now >= final:
        end = now
    else:
        since = shared.session.quiet_since(now)
        end = shared.session.fetch_start(since.date() if since is not None else now.astimezone(IST).date())
    if provisional is not None and kind == "day":
        return min(end, shared.session.fetch_start(provisional))
    return end


# ── fetching ──────────────────────────────────────────────────────────────────────────────────────────────────

async def _historical(client, base: str, headers: dict, pacer: Pacer, token: int, interval: str,
                      start: datetime, end: datetime, chunk_days: int, config: dict,
                      continuous: bool = False, oi: bool = False, recheck: bool = False) -> list[list]:
    """Kite candles of one token through market-data, in ``chunk_days`` requests (``request_spans``). ``recheck``
    (owner 16 Nov 2026): the read is market-data's corporate-action re-read (T-2636: fresh from Kite once per token,
    interval and session for every caller; ideas reads the same names), so the backtest's overlap check no longer costs
    a Kite call of its own when the session's re-read was already made. T-3393 ``continuous``: Kite's
    continuous futures day series (market-data answers it labelled KITE_CONTINUOUS; anything else is refused).
    T-3250 ``oi``: Kite's ``oi=1`` (https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-14: "Pass 1 to get
    OI data"; each record then carries a 7th value, the open interest), asked for F&O contracts only; the store keeps
    the 7th column per bar as Kite sent it (rows are Kite lists; readers take the first six)."""
    fetch = config.get("fetch") or {}
    rows = []
    retries = int(fetch.get("retries", 3))
    for cursor, chunk_end in request_spans(interval, start, end, chunk_days):
        response = None
        for attempt in range(retries + 1):
            await pacer.wait()
            note_history_sent(token, interval, recheck)     # owner review brief: the run's history reads (history_run)
            try:
                response = await _get(client, f"{base_url()}/api/market/historical/{token}/{interval}",
                                      params={"from": cursor.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                                              "to": chunk_end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                                              **({"continuous": "true"} if continuous else {}),
                                              **({"recheck": "true"} if recheck else {}),
                                              **({"oi": "true"} if oi else {})},
                                      headers={"X-MarketMind-Caller": "backtest"})   # T-1313 caller tag
            except Exception:
                note_history_no_answer()
                raise
            if response.status_code != 200:
                note_history_answer(response)
                check_answer(response)   # T-1739: a dead login stops the run at once, never retried per symbol
            if response.status_code not in (429, 500, 502, 503, 504):
                break
            if attempt < retries:
                note_history_retry()
            await asyncio.sleep(float(fetch.get("retry_backoff_seconds", 2.0)) * (attempt + 1))
        if response.status_code in (502, 503, 504):   # the gateway (or its Kite link) is down for every symbol
            raise SourceDown(f"MarketDataUnavailableError: market-data answered HTTP {response.status_code} "
                             f"{_status_word(response)}after {int(fetch.get('retries', 3)) + 1} tries")
        response.raise_for_status()
        payload = response.json()
        note_history_answer(response, payload)
        if payload.get("provider") != "KITE" or not isinstance(payload.get("candles"), list):
            raise ValueError("Insight data returned an invalid historical response")
        if continuous and payload.get("series") != CONTINUOUS_SOURCE:
            raise ValueError("market-data did not label the continuous futures series")
        rows.extend(payload["candles"])
    return merge_candles(rows)


def request_spans(interval: str, start: datetime, end: datetime, chunk_days: int) -> list[tuple[datetime, datetime]]:
    """The (from, to) of each history request for [start, end], ``chunk_days`` apart. Day candles (owner 16 Nov
    2026) are asked in WHOLE days, midnight to 23:59:59 IST: a day candle opens at midnight, so the request selects the
    same candles, and market-data serves days it already holds (read by ideas or the replay tools) without a Kite call;
    a window ending at "now" or at a session's open is an exact window there, asked of Kite every time (audit 17 Nov:
    ~750 backtest day calls every evening for days already read). Intraday windows are unchanged."""
    if interval == "day":
        from shared.contracts import history_gaps
        # as many days per window as before (chunk_days + 1 calendar days)
        return history_gaps.windows(start.astimezone(IST).date(), end.astimezone(IST).date(), max(1, chunk_days) + 1)
    return chunks(start, end, chunk_days, backwards=False)


def _status_word(response) -> str:
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - a non-JSON answer: the status code is enough
        return ""
    word = body.get("status") if isinstance(body, dict) else None
    return f"({word}) " if isinstance(word, str) and word.isupper() else ""


async def _catalogue(client) -> list[dict]:
    """The NSE instrument list through market-data; a failed connection or a down/logged-out answer stops the run."""
    import httpx
    try:
        return await gateway_instruments(client, "NSE")
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise unreachable(exc) from exc
    except httpx.HTTPStatusError as exc:
        check_answer(exc.response)
        if exc.response.status_code in (502, 503, 504):   # the gateway (or its Kite link) is down for every symbol
            raise SourceDown(f"MarketDataUnavailableError: market-data answered HTTP {exc.response.status_code} "
                             f"{_status_word(exc.response)}for the instrument list") from exc
        raise


def missed_record(progress: dict, summary: dict, session: str | None) -> dict:
    """T-1739: the sessions a fetch could not bring (the scheduler retries the job; the Backtest page and the System
    page read the reason here). A stop for a dead login or a down market-data adds ``session``; a COMPLETE run clears
    every missed session up to its own."""
    missed = dict(progress.get("missed") or {})
    status = summary.get("status")
    if status in ("SESSION_EXPIRED", "SOURCE_DOWN") and session:
        first = (missed.get(session) or {}).get("first_failed_at") or summary.get("finished_at")
        missed[session] = {"status": status, "detail": summary.get("detail"), "first_failed_at": first,
                           "last_failed_at": summary.get("finished_at"), "requests": summary.get("requests")}
    elif status == "COMPLETE" and session:
        missed = {day: row for day, row in missed.items() if day > session}
    return missed


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def _row_year(row: list) -> str:
    return str(row[0])[:4]


def write_partitioned(directory: Path, rows: list[list], meta: dict) -> None:
    """Merge ``rows`` into ``<directory>/<YYYY>.json.gz`` (only the years touched), then write ``meta.json``.
    Each file is replaced atomically, partitions before the coverage record, so a stop between files never
    claims coverage that is not on disk."""
    directory.mkdir(parents=True, exist_ok=True)
    by_year: dict[str, list[list]] = {}
    for row in rows:
        by_year.setdefault(_row_year(row), []).append(row)
    for year, fresh in sorted(by_year.items()):
        path = directory / f"{year}.json.gz"
        merged = merge_candles(_read_candles(path) if path.is_file() else [], fresh)
        tmp = directory / f"{year}.json.gz.tmp"
        with gzip.open(tmp, "wt", encoding="utf-8") as handle:
            json.dump({"year": int(year), "candles": merged}, handle, separators=(",", ":"))
        tmp.replace(path)
    _write(directory / "meta.json", meta)


def storage_format(config: dict) -> str:
    return str((config.get("data") or {}).get("storage") or "json")


def total_market_symbols(root: Path, config: dict, *, as_of: datetime | None = None,
                         all_snapshots: bool = False) -> list[str]:
    """Point-in-time members of the replay universe; absent snapshots are never replaced by future membership."""
    rel = (config.get("fetch") or {}).get("total_market_catalogue")
    if not rel:
        return []
    root = Path(root)
    catalogue_path = root / rel
    if as_of is not None:
        path = snapshot_path_as_of(as_of, catalogue_path.parent, catalogue_path.stem)   # T-971: indexed lookup
        rows = (_snapshot_payload(path).get("rows") or []) if path is not None else []
        return [str(r["symbol"]).strip() for r in rows if r.get("symbol")]
    if all_snapshots:
        rows = []
        snapshot_dir = catalogue_path.parent / "snapshots"
        for path in snapshot_dir.glob(f"{catalogue_path.stem}_*.json"):
            try:
                rows.extend(json.loads(path.read_text(encoding="utf-8")).get("rows") or [])
            except (OSError, ValueError):
                continue
        try:
            rows.extend(json.loads(catalogue_path.read_text(encoding="utf-8")).get("rows") or [])
        except (OSError, ValueError):
            pass
        return sorted({str(r["symbol"]).strip() for r in rows if r.get("symbol")})
    try:
        rows = json.loads(catalogue_path.read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return []
    return [str(r["symbol"]).strip() for r in rows if r.get("symbol")]


class LiquidityUniverse:
    """T-1582: the point-in-time stock universe built by ``backtest.tools.cm_bhavcopy`` (house liquidity rule from
    NSE CM bhavcopy files, as of each session's open). ``defined(day)``: a membership exists for that session;
    ``member(symbol, day)``: the stock was in it. Stored as runs of day indexes per symbol (compact in every worker)."""

    def __init__(self, payload: dict, path: Path | None = None) -> None:
        self.path = path
        self.days = [date.fromisoformat(d) for d in payload.get("days") or []]
        self.index = {d: i for i, d in enumerate(self.days)}
        self.runs = {s: [tuple(r) for r in spans] for s, spans in (payload.get("runs") or {}).items()}
        self.rule = payload.get("rule") or {}
        # T-2756: a stored build holds look-back days before its first session; its digest names its content
        self.first = date.fromisoformat(payload["from"]) if payload.get("from") else None
        self.until = date.fromisoformat(payload["until"]) if payload.get("until") else None
        self.digest = payload.get("digest") or payload.get("built_at")

    def defined(self, day: date) -> bool:
        if (self.first is not None and day < self.first) or (self.until is not None and day > self.until):
            return False
        return day in self.index and self.index[day] > 0     # day 0 has no earlier session to judge it from

    def member(self, symbol: str, day: date) -> bool:
        k = self.index.get(day)
        return k is not None and any(a <= k <= b for a, b in self.runs.get(symbol, ()))

    def members(self, day: date) -> set[str]:
        return {s for s in self.runs if self.member(s, day)}

    def as_of(self, symbol: str, before: date) -> list[list[str]]:
        """T-2756 / T-971: all a stock's replay reads from this universe for the sessions before ``before``: which of
        them it decides and which of them hold the stock. Day k's members come from days before k, so a new session at
        the tail, or another stock's change in a rebuild, leaves this the same and the stock resumes."""
        decided = [d for d in self.days if d < before and self.defined(d)]
        return [[d.isoformat() for d in decided], [d.isoformat() for d in decided if self.member(symbol, d)]]


_LIQUIDITY: dict[str, tuple[tuple, LiquidityUniverse]] = {}


def _universe_file(root: Path, rel: str | None, kind: type = LiquidityUniverse) -> LiquidityUniverse | None:
    """A universe file under the data root (runs format), parsed once per file version as ``kind`` (T-4128:
    fo_eligibility.FoEligibility); None when not built."""
    if not rel:
        return None
    path = Path(root) / rel
    try:
        st = path.stat()
    except OSError:
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _LIQUIDITY.get(str(path))
    if hit is None or hit[0] != stamp or type(hit[1]) is not kind:
        try:
            payload = _read_json(path)
        except (OSError, ValueError, EOFError):
            return None
        hit = (stamp, kind(payload, path))
        _LIQUIDITY[str(path)] = hit
    return hit[1]


def liquidity_universe(root: Path, config: dict) -> LiquidityUniverse | None:
    """The NSE CM bhavcopy universe (backtest.yaml engine.equity.point_in_time_universe.file); None when not built."""
    return _universe_file(root, (((config.get("engine") or {}).get("equity") or {}).get("point_in_time_universe") or {}).get("file"))


def stored_universe(root: Path, config: dict) -> LiquidityUniverse | None:
    """T-2756: the survivors-only universe built from stored daily bars (engine.equity.stored_universe.file)."""
    return _universe_file(root, (((config.get("engine") or {}).get("equity") or {}).get("stored_universe") or {}).get("file"))


class FoMonthlyList:
    """T-2756: backtest/data/fo_list_monthly.json (backtest.tools.fo_monthly_list): the F&O stock list per NSE file date,
    every symbol under the name it carries today (the file's ``renames``, each from NSE's circular)."""

    def __init__(self, payload: dict) -> None:
        renamed = self.renamed = {r["old"]: r["new"] for r in payload.get("renames") or []}
        rows = sorted((payload.get("lists") or {}).items())
        self.days = [date.fromisoformat(day) for day, _ in rows]
        self.lists = [frozenset(renamed.get(s, s) for s in symbols) for _, symbols in rows]
        # T-3448: the point-in-time membership history built from the same files (backtest.core.fo_history); None when
        # the file has none, and research then has no point-in-time stock list (it fails closed)
        from backtest.core.fo_history import History
        self.history = History(payload["history"]) if payload.get("history") else None

    def in_force(self, session: date) -> frozenset | None:
        """The latest list dated at or before ``session`` (never a later one); None before the first."""
        k = bisect_right(self.days, session) - 1
        return self.lists[k] if k >= 0 else None

    def history_on(self, session: date) -> tuple[frozenset, frozenset] | None:
        """T-3455: (stocks surely in F&O, stocks inside an uncertain bracket) on ``session`` from the dated history (``fo_history.History``,
        tradable basis: an excluded stock's open contracts trade to their last expiry), under today's names (``renames``); None when the
        file has no history or no file covers the day (a month with no file is UNKNOWN, never bridged)."""
        if self.history is None:
            return None
        sure = self.history.members_on(session)
        if sure is None:
            return None
        maybe = self.history.uncertain_on(session) or frozenset()
        return (frozenset(self.renamed.get(s, s) for s in sure), frozenset(self.renamed.get(s, s) for s in maybe))


_FO_LISTS: dict[str, tuple[tuple, FoMonthlyList]] = {}


def fo_monthly_list(spec: dict | None) -> FoMonthlyList | None:
    """The configured list (``fo_membership.monthly_list.file``, under backtest/); None when not configured or unreadable,
    so its sessions stay NOT_EVALUATED."""
    rel = (spec or {}).get("file")
    if not rel:
        return None
    path = Path(__file__).resolve().parents[1] / str(rel)
    try:
        st = path.stat()
        hit = _FO_LISTS.get(str(path))
        if hit is None or hit[0] != (st.st_mtime_ns, st.st_size):
            hit = ((st.st_mtime_ns, st.st_size), FoMonthlyList(json.loads(path.read_text(encoding="utf-8"))))
            _FO_LISTS[str(path)] = hit
    except (OSError, ValueError):
        return None
    return hit[1]


def fo_list_span(monthly: dict, first_tested: date) -> tuple["FoMonthlyList | None", list[date]]:
    """(the configured F&O list, its tested sessions: ``first_tested`` (history_from) to ``monthly["until"]``) or
    (None, []) when no list is configured or readable."""
    fo_list = fo_monthly_list(monthly)
    if fo_list is None or not fo_list.days:
        return None, []
    return fo_list, Sessions().between(max(fo_list.days[0], first_tested), date.fromisoformat(str(monthly["until"])))


def exited_fo_stocks(cache: "Cache", monthly: dict, first_tested: date) -> list[str]:
    """T-3127 / T-3806: the stocks on an NSE F&O list in force on a tested session that are no longer in today's NFO
    catalogue. The one rule: the MODELLED replay counts and replays them (engine.exited_fo_members) and the night fetch
    asks Kite for their bars (fetch universe ``fo_exited``, ``kind_symbols``)."""
    fo_list, span = fo_list_span(monthly, first_tested)
    if fo_list is None or not span:
        return []
    today = cache.contracts()
    names: set[str] = set()
    for members in {fo_list.in_force(s) for s in span} - {None}:
        names |= members
    return sorted(n for n in names if n not in today)


LOT_EXACT, LOT_NEAREST = "NSE_FO_BHAVCOPY_LOT", "NSE_FO_BHAVCOPY_LOT_NEAREST_EXPIRY"
# T-3806: a lot derived from a legacy file's open interest and traded value (backtest.tools.fo_monthly_list.derive_lots)
LOT_DERIVED, LOT_DERIVED_NEAREST = "NSE_FO_BHAVCOPY_LOT_DERIVED", "NSE_FO_BHAVCOPY_LOT_DERIVED_NEAREST_EXPIRY"


class FoLots:
    """T-3127: backtest/data/fo_lots.json (backtest.tools.fo_monthly_list --lots): the lot NSE printed for each stock
    contract on each UDiFF F&O bhavcopy day (from 8 Jul 2024), as change points [expiry, first file day, lot]."""

    def __init__(self, payload: dict) -> None:
        firsts = [payload.get("first"), (payload.get("derived") or {}).get("first")]
        firsts = [date.fromisoformat(f) for f in firsts if f]
        self.first = min(firsts) if firsts else None
        # T-3806: a 4th element "DERIVED" marks a lot derived from a legacy file; lot 0 = UNKNOWN from that day
        self.rows = {s: [(date.fromisoformat(r[0]), date.fromisoformat(r[1]), int(r[2]), len(r) > 3) for r in rows]
                     for s, rows in (payload.get("lots") or {}).items()}

    def lot(self, symbol: str, session: date, expiry: date) -> tuple[int, str] | None:
        """(lot, basis) of ``symbol``'s contract expiring ``expiry``, as printed (or, before 8 Jul 2024, derived) on the
        latest file day at or before ``session`` (never a later one). No such contract: the lot of the live contract
        (listed by then, not expired) whose expiry is nearest ``expiry``, labelled NEAREST_EXPIRY. A derived lot says so
        in its basis (NSE_FO_BHAVCOPY_LOT_DERIVED...). None: no file gave one (before the first file, a stock with no
        contract live then, or a lot the day's figures no longer allow)."""
        if self.first is None or session < self.first:
            return None
        live: dict[date, tuple[int, bool]] = {}
        for e, f, n, derived in self.rows.get(symbol) or ():
            if f <= session <= e:
                live[e] = (n, derived)   # rows are in file-day order: a later revision of the same contract wins
        if expiry in live and live[expiry][0] <= 0:
            return None   # T-3806 review S2: the contract's own lot is UNKNOWN; never another expiry's (a revision month)
        live = {e: v for e, v in live.items() if v[0] > 0}
        if not live:
            return None
        if expiry in live:
            n, derived = live[expiry]
            return n, LOT_DERIVED if derived else LOT_EXACT
        near = min(live, key=lambda e: (abs((e - expiry).days), e))
        n, derived = live[near]
        return n, LOT_DERIVED_NEAREST if derived else LOT_NEAREST

    def inputs(self, symbol: str) -> list:
        """The rows of ``symbol`` (an incremental unit's input: a revised lot recomputes that stock only)."""
        return [[e.isoformat(), f.isoformat(), n] + (["DERIVED"] if derived else [])
                for e, f, n, derived in self.rows.get(symbol) or ()]


_FO_LOTS: dict[str, tuple[tuple, FoLots]] = {}


def fo_lots(spec: dict | None) -> FoLots | None:
    """The configured lots file (``fo_membership.lots.file``, under backtest/); None when not configured or unreadable,
    so an exited stock's sessions stay NOT_EVALUATED (LOT_NOT_KNOWN)."""
    rel = (spec or {}).get("file")
    if not rel:
        return None
    path = Path(__file__).resolve().parents[1] / str(rel)
    try:
        st = path.stat()
        hit = _FO_LOTS.get(str(path))
        if hit is None or hit[0] != (st.st_mtime_ns, st.st_size):
            hit = ((st.st_mtime_ns, st.st_size), FoLots(json.loads(path.read_text(encoding="utf-8"))))
            _FO_LOTS[str(path)] = hit
    except (OSError, ValueError, KeyError):
        return None
    return hit[1]


_OPTION_HEADER_KEYS = ("symbol", "instrument_token", "underlying", "expiry", "strike", "option_type", "lot_size")


def _option_header(path: Path) -> dict:
    """The contract fields an options_minute cache file carries before its candles (written by ``fetch``), read
    without parsing the candles; the whole file is parsed only when the header is not in front."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(4096).decode("utf-8", "ignore")
        cut = head.find(',"candles"')
        payload = json.loads(head[:cut] + "}") if cut > 0 else _read_json(path)
    except (OSError, ValueError, EOFError):
        return {}
    return {k: payload.get(k) for k in _OPTION_HEADER_KEYS}


def kind_symbols(root: Path, config: dict, kind: str, underlyings: list[str],
                 restrict: list[str] | None = None, sources: list[str] | None = None) -> list[tuple[str, str]]:
    """(NSE symbol, underlying label) pairs one interval fetches, in order, without duplicates.

    ``fetch.universes[kind]`` names the sources (fo, total_market, vix); without it only the F&O underlyings are
    fetched (the T-190 behaviour). ``sources`` replaces them (T-3806: the backfill lane's ``fetch.backfill.universes``,
    e.g. fo_exited). ``restrict`` (CLI --symbols) keeps only the named symbols/underlyings."""
    fetch_cfg = config.get("fetch") or {}
    sources = sources if sources is not None else ((fetch_cfg.get("universes") or {}).get(kind) or ["fo"])
    out: dict[str, str] = {}
    for source in sources:
        if source == "fo":
            for underlying in underlyings:
                out.setdefault(nse_symbol(underlying, config), underlying)
        elif source == "total_market":
            for symbol in total_market_symbols(root, config):
                out.setdefault(symbol, symbol)
        elif source == "fo_exited":   # T-3806: F&O stocks of a tested session that have left the catalogue
            from backtest.core import history_from
            monthly = (((config.get("engine") or {}).get("modelled") or {}).get("fo_membership") or {}).get("monthly_list")
            for symbol in exited_fo_stocks(Cache(root, config), monthly or {}, history_from(config)):
                out.setdefault(symbol, symbol)
        elif source == "vix" and fetch_cfg.get("vix") and fetch_cfg.get("vix_symbol"):
            out.setdefault(str(fetch_cfg["vix_symbol"]), str(fetch_cfg["vix_symbol"]))
    pairs = list(out.items())
    if restrict:
        wanted = set(restrict)
        pairs = [(s, u) for s, u in pairs if s in wanted or u in wanted]
    return pairs


def chunks(start: datetime, end: datetime, chunk_days: int, backwards: bool) -> list[tuple[datetime, datetime]]:
    """Request windows covering [start, end] as ``_historical`` walks intraday ones (``chunk_days`` each, the next
    window starting one second after the previous one). ``backwards`` lists them newest first, so coverage
    recorded after each chunk stays contiguous with the data already cached."""
    out, cursor = [], start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=chunk_days), end)
        out.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(seconds=1)
    return out[::-1] if backwards else out


def missing_spans(meta: dict, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Ranges of [start, end] not covered by a cached file's from/to (both ISO datetimes)."""
    if not meta.get("from") or not meta.get("to"):
        return [(start, end)]
    have_from, have_to = datetime.fromisoformat(meta["from"]), datetime.fromisoformat(meta["to"])
    spans = []
    if start < have_from:
        spans.append((start, have_from))
    if end > have_to:
        spans.append((max(start, have_to), end))
    return spans


# ── own-store coverage by exchange session (T-2797) ───────────────────────────────────────────────────────────────
# 5 Nov coverage report: the night fetch took the EVENING caches' span as its own coverage when its meta.json was new
# (``_span_from_existing``) and recorded one from/to range, so its own store never fetched what only the evening
# caches held: 2025-07-22 missing in 680 of 750 daily series (own store to 2025-07-21, the evening cache's rolling
# window from 2025-07-23) and the yearly files lacking 2025-07-22..2026-10-13 while meta.json claimed 2016..2026-11-04.
# Now meta.json records ``asked``: the exchange sessions (shared.session) this store asked of Kite and stored the
# answer for (an empty answer counts: before a listing, a suspension), as ranges of consecutive sessions. A fetch
# asks exactly the sessions not in it, in request windows no wider than the Kite per-request cap
# (shared.contracts.kite_history HISTORY_MAX_DAYS), and records them after every window (resumable).
COVERAGE_BASIS = "exchange sessions asked of Kite and stored by this store (T-2797)"
READJUST_DIR = "_readjust"   # T-2798: a whole-span refetch is staged here until complete, then swapped in


class Sessions:
    """Days that are or may be exchange sessions (shared.session ``may_be_session``: weekends and verified closed days
    skipped, an UNKNOWN weekday counts, so a fetch asks rather than assumes), memoised per day for one run."""

    def __init__(self) -> None:
        self.schedule = shared.session.load()
        self.memo: dict[date, bool] = {}

    def between(self, first: date, last: date) -> list[date]:
        out, day = [], first
        while day <= last:
            if day not in self.memo:
                self.memo[day] = bool(self.schedule.may_be_session(day))
            if self.memo[day]:
                out.append(day)
            day += timedelta(days=1)
        return out

    def final_through(self, cap: datetime) -> date:
        """The newest day whose bars a fetch capped at ``cap`` (``coverage_end``) may record: fetch_start(day) < cap."""
        day = cap.astimezone(IST).date()
        while shared.session.fetch_start(day) >= cap:
            day -= timedelta(days=1)
        return day


def _ranges(days: set[date], sessions: list[date]) -> list[list[str]]:
    """``days`` as [first, last] ISO ranges of consecutive entries of ``sessions`` (non-session days never split)."""
    out: list[list[str]] = []
    run_start = prev = None
    for day in sessions:
        if day in days:
            if run_start is None:
                run_start = day
            prev = day
        elif run_start is not None:
            out.append([run_start.isoformat(), prev.isoformat()])
            run_start = None
    if run_start is not None:
        out.append([run_start.isoformat(), prev.isoformat()])
    return out


def _in_ranges(ranges: list, sessions: list[date]) -> set[date]:
    spans = sorted((date.fromisoformat(a), date.fromisoformat(b)) for a, b in ranges or [])
    out: set[date] = set()
    for a, b in spans:
        out.update(sessions[bisect_left(sessions, a):bisect_left(sessions, b + timedelta(days=1))])
    return out


def _partition_rows(directory: Path, years: set[str] | None = None) -> list[list]:
    """Candles of a yearly-partition store (every year, or only ``years``)."""
    paths = sorted(directory.glob("*.json.gz")) if directory.is_dir() else []
    return merge_candles(*(_read_candles(p) for p in paths if years is None or p.name[:4] in years))


def migrated_asked(directory: Path, meta: dict) -> tuple[list[list[str]], str | None]:
    """(asked ranges, newest held session) for a meta.json written before T-2797 (one from/to range, possibly taken
    from the evening caches): only what the partitions really hold counts, plus the sessions between the recorded
    ``from`` and the first held one (the oldest request window was asked of Kite and answered nothing: before a
    listing). Reads the partitions once; the result is written with the next window."""
    held = sorted({date.fromisoformat(str(r[0])[:10]) for r in _partition_rows(directory)})
    if not held:
        return [], None
    first = held[0]
    if meta.get("from"):
        first = min(first, datetime.fromisoformat(str(meta["from"])).astimezone(IST).date())
    sessions = Sessions().between(first, held[-1])
    days = set(held) | {d for d in sessions if d <= held[0]}
    return _ranges(days, sessions), held[-1].isoformat()


def request_windows(days: list[date], chunk_days: int) -> list[tuple[date, date]]:
    """Sorted ``days`` grouped into request windows of at most ``chunk_days`` calendar days (first to last day)."""
    out: list[tuple[date, date]] = []
    for day in days:
        if out and (day - out[-1][0]).days < chunk_days:
            out[-1] = (out[-1][0], day)
        else:
            out.append((day, day))
    return out


def chunk_cap(kind: str, spec: dict) -> int:
    """Calendar days one request window may span: the interval's chunk_days, never past the Kite per-request cap
    (shared.contracts.kite_history HISTORY_MAX_DAYS) less one day (a window runs from a session's open to a later close)."""
    from shared.contracts.kite_history import HISTORY_MAX_DAYS
    return max(1, min(int(spec["chunk_days"]), int(HISTORY_MAX_DAYS.get(kind, spec["chunk_days"])) - 1))


def _window_bounds(a: date, b: date, end: datetime) -> tuple[datetime, datetime]:
    """A request window: the open of ``a`` (shared.session) to the end of ``b``'s whole day (23:59:59 IST,
    shared.contracts.history_gaps.window), never past ``end``; the window holding ``end``'s own day runs to ``end`` (a
    session not final yet is read, not recorded). Owner 16 Nov 2026 (audit 17 Nov): an intraday window ended at
    ``fetch_end`` (15:40), a bar open, so market-data took it as an exact window and asked Kite every time, also for
    days it already held; a ``to`` strictly inside a bar is split into held days. Same bars: none opens after the
    session's trading end."""
    from shared.contracts import history_gaps
    hi = end if b >= end.astimezone(IST).date() else min(history_gaps.window(a, b)[1], end)
    return shared.session.fetch_start(a), hi


def _progress(path: Path, update: dict) -> None:
    try:
        current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except ValueError:
        current = {}
    current.update(update)
    _write(path, current)


def option_jobs(cache: Cache, config: dict, underlyings: list[str], wanted: list[str], today: date) -> list[Contract]:
    """Live contracts to fetch: those named by recent ideas first, then N expiries x strikes around the last close."""
    opts = (config.get("fetch") or {}).get("options") or {}
    catalogue = cache.contracts()
    by_name = {c.tradingsymbol: c for rows in catalogue.values() for c in rows}
    jobs: dict[str, Contract] = {}
    for name in wanted:
        contract = by_name.get(name)
        if contract and contract.expiry >= today:
            jobs.setdefault(name, contract)
    for underlying in underlyings:
        rows = [c for c in catalogue.get(underlying, []) if c.expiry >= today]
        daily = cache.daily(nse_symbol(underlying, config))
        if not rows or not daily:
            continue
        spot = daily[-1].close
        for expiry in sorted({c.expiry for c in rows})[:int(opts.get("expiries", 2))]:
            for side in ("CE", "PE"):
                chain = sorted((c for c in rows if c.expiry == expiry and c.option_type == side), key=lambda c: c.strike)
                if not chain:
                    continue
                i = bisect_left([c.strike for c in chain], spot)
                k = int(opts.get("strikes_each_side", 3))
                for c in chain[max(0, i - k):i + k]:
                    jobs.setdefault(c.tradingsymbol, c)
    return list(jobs.values())


def _later(a: str | None, b: datetime, pick) -> str:
    return pick([b] + ([datetime.fromisoformat(a)] if a else [])).isoformat()


def own_coverage(cache: Cache, kind: str, symbol: str, want_start: datetime, end: datetime, cap: datetime,
                 sessions: Sessions, meta: dict | None = None) -> dict:
    """T-2797: what one own store holds and what a fetch at ``end`` must ask: ``asked`` (set of sessions), ``held_to``
    (newest stored session), ``sessions`` (every session from the oldest asked one to ``end``), ``through`` (the
    newest session the fetch may record, ``cap``) and ``wanted``: the sessions from ``want_start`` not asked yet plus
    those not final yet up to ``end`` (read tonight, recorded by a later fetch). Never the evening caches' span."""
    meta = cache.own_meta(kind, symbol) if meta is None else meta
    if "asked" in meta:
        ranges, held_to = meta.get("asked") or [], meta.get("held_to")
    else:
        ranges, held_to = migrated_asked(cache.partition_dir(kind, symbol), meta)
    start = want_start.astimezone(IST).date()
    # up to the newest day already opened at ``end`` (a session that has not opened yet has nothing to ask)
    days = sessions.between(min([start] + [date.fromisoformat(r[0]) for r in ranges]), sessions.final_through(end))
    asked = _in_ranges(ranges, days)
    through = sessions.final_through(cap)
    wanted = [d for d in days if d >= start and (d > through or d not in asked)]
    return {"asked": asked, "held_to": held_to, "sessions": days, "through": through, "wanted": wanted,
            "migrated": "asked" not in meta, "to": meta.get("to") if "asked" in meta else None}


def _record(base: dict, state: dict, extra: dict | None = None) -> dict:
    """meta.json from a coverage state: ``asked`` ranges and ``held_to``; from / to (the first asked session's open,
    the newest recorded moment) kept for readers of the earlier format."""
    ranges = _ranges(state["asked"], state["sessions"])
    return {**base, "coverage_basis": COVERAGE_BASIS, "asked": ranges, "held_to": state.get("held_to"),
            "from": shared.session.fetch_start(date.fromisoformat(ranges[0][0])).isoformat() if ranges else None,
            "to": state.get("to"), "fetched_at": datetime.now(timezone.utc).isoformat(), **(extra or {})}


async def _ask(client, base: str, headers: dict, pacer: Pacer, token: int, kind: str, directory: Path,
               record_base: dict, state: dict, days: list[date], end: datetime, cap: datetime, chunk: int,
               config: dict, extra: dict | None = None, recheck: bool = False) -> list[list]:
    """Ask Kite for ``days`` window by window, merging each answer into ``directory`` and recording the window's final
    sessions as asked right after it (a stop mid-way resumes at the next window). Returns every row received."""
    received: list[list] = []
    for a, b in request_windows(days, chunk):
        lo, hi = _window_bounds(a, b, end)
        rows = await _historical(client, base, headers, pacer, token, kind, lo, hi, chunk, config, recheck=recheck)
        received += rows
        state["asked"].update(d for d in state["sessions"] if a <= d <= min(b, state["through"]))
        newest = max((str(r[0])[:10] for r in rows), default=None)
        if newest and (state.get("held_to") is None or newest > state["held_to"]):
            state["held_to"] = newest
        state["to"] = _later(state.get("to"), min(hi, cap), max)
        write_partitioned(directory, rows, _record(record_base, state, extra))
    return received


READJUST_BASIS = ("Kite re-adjusts past candles on a corporate-action ex-date (shared.contracts.kite_history); "
                  "the whole stored span was refetched and replaced")


def _readjust_paths(cache: Cache, kind: str, symbol: str) -> tuple[Path, Path]:
    """(staging store, swapped-out old store) of a whole-span refetch (T-2798)."""
    base = cache.own / READJUST_DIR / kind
    return base / file_name(symbol), base / f"{file_name(symbol)}.old"


CONTAMINATION_BASIS = ("the stored span held another instrument's bars (backtest coverage report); the whole span was "
                       "refetched by the series' own token and replaced")


def stage_whole_refetch(cache: Cache, kind: str, symbol: str, now: datetime) -> bool:
    """T-2969 (``fetch --refetch-whole``): stage a whole-span refetch of one own store, the T-2798 path a moved close
    starts: the next fetch of the series asks every session of its span again into the staging store and swaps it in
    when complete (the old store is the one read until then; resumable). The span starts at the store's oldest asked
    session. Returns False when a refetch is already staged (it is continued, not restarted). No Kite call here."""
    staging, _ = _readjust_paths(cache, kind, symbol)
    if (staging / "meta.json").is_file():
        return False
    meta = cache.own_meta(kind, symbol)
    firsts = sorted(str(r[0]) for r in meta.get("asked") or [] if r)
    span_from = firsts[0] if firsts else meta.get("from")
    record = {"symbol": symbol, "interval": kind, "source": "KITE_HISTORICAL", "format": "gzip_yearly", "asked": [],
              "readjusted": {"detected_at": now.astimezone(IST).isoformat(timespec="seconds"), "moved": [],
                             "basis": CONTAMINATION_BASIS}}
    if span_from:
        record["span_from"] = str(span_from)[:10]
    _write(staging / "meta.json", record)
    return True


def _swap_in(cache: Cache, kind: str, symbol: str) -> None:
    """Replace the store by its completed refetch: old store aside, staging in, old deleted. A stop between the two
    renames is finished by the next run (the staging store is complete; the store is missing)."""
    import shutil
    staging, old = _readjust_paths(cache, kind, symbol)
    target = cache.partition_dir(kind, symbol)
    if target.exists():
        if old.exists():
            shutil.rmtree(old)
        target.replace(old)
    staging.replace(target)
    if old.exists():
        shutil.rmtree(old)


def store_conflicts(cache: Cache, kind: str, symbol: str, own_rows: list[list],
                    checked: dict | None = None) -> list[tuple[str, str]]:
    """T-2798: (candle timestamp, store) where the own store and an existing (evening) store both hold the candle and
    its close differs (the shared re-adjust detector): one of them was read before a Kite re-adjustment. Which one is
    stale is decided by asking Kite for that session again, never assumed. ``checked``: store -> the newest candle
    Kite already confirmed the own store at (that store is stale up to there). Sorted; no request here."""
    out: list[tuple[str, str]] = []
    for path in cache.existing_paths(kind, symbol):
        if path.is_file():
            store = path.relative_to(cache.root).as_posix()
            out += [(ts, store) for ts in (m.split(" ")[0] for m in moved_closes(own_rows, _read_candles(path)))
                    if ts > str((checked or {}).get(store, ""))]
    return sorted(out)


HOLE_KEYS = ("hole_answers", "hole_days", "holes_checked_to")   # T-3806: a day store's hole record in meta.json


def day_holes(directory: Path, meta: dict, state: dict, now: datetime) -> tuple[list[date], dict]:
    """T-3806 (lead 17 Nov 2026; PREVIOUS_SESSION_MISSING, T-2797): the sessions inside a day store's held span (after
    its first bar, before its newest) that were asked and hold no bar, still to ask Kite at ``now`` by the one rule
    (shared.contracts.history_gaps.still_missing on the store's ``hole_answers``): a hole Kite answered with nothing
    after the day settled (a suspension) is never asked again. Returns (days to ask, the meta keys to keep:
    ``hole_days`` still open, ``hole_answers``, ``holes_checked_to``). Only the years from the last scan mark are read
    again, so a held series costs one small read a night and no request."""
    from shared.contracts import history_gaps
    held_to = state.get("held_to")
    answers = dict(meta.get("hole_answers") or {})
    pending = {d for d in meta.get("hole_days") or [] if (answers.get(d) or {}).get("state") != history_gaps.BARS}
    keep = {"hole_answers": answers, "holes_checked_to": meta.get("holes_checked_to")}
    if not held_to:
        return [], {**keep, "hole_days": sorted(pending)}
    mark = meta.get("holes_checked_to")
    years = None if not mark else {str(y) for y in range(int(mark[:4]), int(held_to[:4]) + 1)}
    held = {date.fromisoformat(str(r[0])[:10]) for r in _partition_rows(directory, years)}
    if held:
        low = date.fromisoformat(mark) if mark else min(held)
        top = date.fromisoformat(held_to)
        pending |= {d.isoformat() for d in state["sessions"] if low < d < top and d in state["asked"] and d not in held}
    due = history_gaps.still_missing("day", [date.fromisoformat(d) for d in sorted(pending)], set(), answers, now)
    return due, {**keep, "hole_days": sorted(pending), "holes_checked_to": held_to}


async def _fetch_partitioned(client, base: str, headers: dict, pacer: Pacer, cache: Cache, kind: str, symbol: str,
                             underlying: str, token: int, want_start: datetime, end: datetime, spec: dict,
                             gap: timedelta, config: dict, cap: datetime | None = None,
                             sessions: Sessions | None = None, holes: bool = False, holes_only: bool = False) -> str:
    """gzip_yearly storage. T-2797: asks Kite for exactly the sessions this store has not asked (``own_coverage``),
    window by window, recording them after each window (resumable). T-1740: nothing past ``cap`` (``coverage_end``)
    is recorded. T-2798 (stocks): the request also re-reads READJUST_OVERLAP_DAYS of stored sessions before the
    newest one, and asks again (once) the newest candle where the own store and an evening store disagree; a moved
    close (the shared detector) means Kite re-adjusted the history: the whole stored span is refetched into a staging
    store and swapped in when complete, with a ``readjusted`` header (the merge then prefers it, ``Cache.candles``).
    T-3806: ``holes`` (the backfill lane only, ``_backfill``) also asks a day store's holes again (``day_holes``);
    ``holes_only``: nothing else (a series the regular pass already asked tonight).
    Returns 'written', 'skipped' or 'failed'; BlackoutReached / SessionExpired / SourceDown propagate."""
    import httpx

    cap = cap or end
    sessions = sessions or Sessions()
    chunk = chunk_cap(kind, spec)
    record_base = {"symbol": symbol, "underlying": underlying, "kind": kind.upper(), "instrument_token": token,
                   "interval": kind, "source": "KITE_HISTORICAL", "format": "gzip_yearly"}
    directory = cache.partition_dir(kind, symbol)
    staging, _ = _readjust_paths(cache, kind, symbol)
    try:
        if staging.is_dir():                     # a whole-span refetch in progress (or swapped half-way): finish it
            return await _refetch_whole(client, base, headers, pacer, cache, kind, symbol, token, want_start, end,
                                        cap, sessions, chunk, config, record_base)
        meta = cache.own_meta(kind, symbol)
        record_base.update({k: meta[k] for k in HOLE_KEYS if k in meta})   # every write keeps the hole record
        state = own_coverage(cache, kind, symbol, want_start, end, cap, sessions, meta)
        wanted = state["wanted"]
        if wanted and all(d > state["through"] for d in wanted) and end - shared.session.fetch_start(wanted[0]) < gap:
            wanted = []                          # only a session not final yet, read moments ago
        if holes_only:
            wanted = []
        regular = list(wanted)
        found_holes: list[date] = []
        if holes and kind == "day":              # T-3806: a held day series' holes are asked again (history_gaps)
            found_holes, hole_meta = day_holes(directory, meta, state, end)
            record_base.update(hole_meta)
            if not found_holes and not wanted and hole_meta.get("holes_checked_to") != meta.get("holes_checked_to"):
                write_partitioned(directory, [], {**meta, **hole_meta})   # the scan mark only: no request
            wanted = sorted(set(wanted) | set(found_holes))
        probe: tuple[str, str] | None = None
        check: list[list] = []
        checked = dict(meta.get("store_checked") or {})
        if regular and state["held_to"] and not _is_index(config, symbol):   # holes alone never add the overlap
            held_to = date.fromisoformat(state["held_to"])
            overlap = {d for d in state["asked"] if held_to - timedelta(days=READJUST_OVERLAP_DAYS) <= d < held_to}
            check = _partition_rows(directory, {str(d.year) for d in overlap} | {str(held_to.year)})
            conflicts = store_conflicts(cache, kind, symbol, check, checked)
            probe = conflicts[-1] if conflicts else None   # the newest disagreeing candle is asked of Kite again
            wanted = sorted(set(wanted) | overlap | ({date.fromisoformat(probe[0][:10])} if probe else set()))
        if not wanted:
            if state["migrated"]:                # the corrected coverage is recorded even when nothing is asked
                write_partitioned(directory, [], _record(record_base, state))
            return "skipped"
        if probe:                                # if Kite confirms the own store, that store is stale up to here
            checked[probe[1]] = probe[0]
        fresh = await _ask(client, base, headers, pacer, token, kind, directory, record_base, state, wanted, end, cap,
                           chunk, config, {"store_checked": checked} if checked else None, recheck=bool(check))
        if found_holes:   # each hole's answer, so a day Kite has no bar for is asked at most once after it settled
            from shared.contracts import history_gaps
            got = {date.fromisoformat(str(r[0])[:10]) for r in fresh}
            answers = {**record_base.get("hole_answers", {}), **history_gaps.note_answers("day", found_holes, got, end)}
            record_base["hole_answers"] = answers
            record_base["hole_days"] = [d for d in record_base.get("hole_days", [])
                                        if (answers.get(d) or {}).get("state") != history_gaps.BARS]
            write_partitioned(directory, [], _record(record_base, state, {"store_checked": checked} if checked else None))
        moved = moved_closes(check, fresh) if check else []
        if moved:
            log.warning("backtest_history_readjusted", extra={"log_event": "backtest_history_readjusted",
                        "log_fields": {"kind": kind, "symbol": symbol, "moved": moved[:3]}})
            print(f"{kind} {symbol}: history re-adjusted by Kite ({moved[0]}); whole span refetched", flush=True)
            first = min([want_start.astimezone(IST).date()] + sorted(state["asked"])[:1])
            _write(staging / "meta.json", {**record_base, "asked": [], "span_from": first.isoformat(),
                                            "readjusted": {"detected_at": datetime.now(IST).isoformat(timespec="seconds"),
                                                           "moved": moved[:3], "basis": READJUST_BASIS}})
            return await _refetch_whole(client, base, headers, pacer, cache, kind, symbol, token, want_start, end,
                                        cap, sessions, chunk, config, record_base)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("backtest_fetch_failed", extra={"log_event": "backtest_fetch_failed",
                    "log_fields": {"kind": kind, "symbol": symbol, "error": type(exc).__name__}})
        return "failed"
    return "written"


async def _refetch_whole(client, base: str, headers: dict, pacer: Pacer, cache: Cache, kind: str, symbol: str,
                         token: int, want_start: datetime, end: datetime, cap: datetime, sessions: Sessions,
                         chunk: int, config: dict, record_base: dict) -> str:
    """T-2798: continue the staged whole-span refetch (resumable: its own ``asked``); swap it in once every session
    of the span is asked. The old store stays the one read until then."""
    staging, _ = _readjust_paths(cache, kind, symbol)
    meta = _read_json_or_empty(staging / "meta.json")
    span_from = date.fromisoformat(meta.get("span_from") or want_start.astimezone(IST).date().isoformat())
    days = sessions.between(span_from, sessions.final_through(end))
    state = {"asked": _in_ranges(meta.get("asked") or [], days), "held_to": meta.get("held_to"), "sessions": days,
             "through": sessions.final_through(cap), "to": meta.get("to")}
    wanted = [d for d in days if d > state["through"] or d not in state["asked"]]
    extra = {"span_from": span_from.isoformat(), "readjusted": meta.get("readjusted") or {}}
    if wanted:
        await _ask(client, base, headers, pacer, token, kind, staging, record_base, state, wanted, end, cap, chunk,
                   config, extra)
    _swap_in(cache, kind, symbol)
    final = _read_json_or_empty(cache.partition_dir(kind, symbol) / "meta.json")
    final.pop("span_from", None)
    _write(cache.partition_dir(kind, symbol) / "meta.json", final)
    return "written"


# ── plan (no network) ─────────────────────────────────────────────────────────────────────────────────────────

def bars_per_session(kind: str, plan_cfg: dict, day: date) -> float:
    """Bars of one session for the ``fetch --plan`` estimate. A number in backtest.yaml fetch.plan.bars_per_session
    wins; intraday kinds without one come from the session schedule (T-492: CM_CAS continuous minutes, 375 before
    3 Aug 2026 and 360 from then on, NSE/CMTR/74466), so the estimate follows the era of ``day``."""
    configured = (plan_cfg.get("bars_per_session") or {}).get(kind)
    if configured is not None:
        return float(configured)
    bars = full_session_bars(day, kind) if kind in INTERVAL_MINUTES else None
    return float(bars) if bars else 1.0


def want_start(end: datetime, spec: dict, since: date | None = None) -> datetime:
    """The oldest moment one interval's fetch asks for: the open of ``since`` (``fetch --from``, T-3225 follow-up:
    a one-off span such as NIFTY 50 1-minute bars from Jan 2020), else ``spec["days"]`` calendar days before ``end``.
    Sessions already asked (``own_coverage``) are never asked again, so a span is resumable like the night fetch."""
    return shared.session.fetch_start(since) if since else end - timedelta(days=int(spec["days"]))


def plan(config: dict | None = None, root: Path | None = None, now: datetime | None = None,
         symbols: list[str] | None = None, only: list[str] | None = None, since: date | None = None) -> dict:
    """Estimate a fetch without making any request and without credentials: requests, Kite time at the configured
    rate, bars and disk per interval, from the cached catalogues and the coverage already on disk. Bars and disk
    are upper bounds (symbols listed later than the requested start have fewer bars; Kite still answers each
    request window)."""
    config = config or load_config()
    root = Path(root or data_root(config) or "")
    if not root.is_dir():
        raise SystemExit("no replay data root found (data.roots in config/backtest.yaml or MIA_BACKTEST_DATA_DIR)")
    cache = Cache(root, config)
    fetch_cfg = config.get("fetch") or {}
    plan_cfg = fetch_cfg.get("plan") or {}
    rate = float(fetch_cfg.get("rate_limit_per_second", 2.0))
    per_year = float(plan_cfg.get("sessions_per_year", 248))
    fmt = storage_format(config)
    bytes_per_bar = float((plan_cfg.get("bytes_per_bar") or {}).get(fmt, 60))
    end = (now or datetime.now(timezone.utc)).astimezone(IST)
    gap = timedelta(minutes=float(fetch_cfg.get("min_gap_minutes", 15)))
    sessions = Sessions()
    through = sessions.final_through(end)
    underlyings = cache.underlyings()
    if symbols:
        underlyings = [s for s in underlyings if s in set(symbols)] + [s for s in symbols if s not in set(underlyings)]
    rows, total_requests, total_bytes = [], 0, 0.0

    def interval_row(kind: str, pairs: list[tuple[str, str]]) -> dict:
        spec = fetch_cfg["intervals"][kind]
        start = want_start(end, spec, since)
        requests = complete = 0
        missing_days = 0.0
        for symbol, _ in pairs:
            if fmt == "gzip_yearly":   # T-2797: the sessions the store has not asked (re-adjust probes not counted)
                wanted = [d for d in own_coverage(cache, kind, symbol, start, end, end, sessions)["wanted"]
                          if d <= through]
                complete += not wanted
                requests += len(request_windows(wanted, chunk_cap(kind, spec)))
                missing_days += len(wanted) * 365.25 / per_year
                continue
            spans = [(a, b) for a, b in missing_spans(cache.own_meta(kind, symbol), start, end) if b - a >= gap]
            if not spans:
                complete += 1
            for a, b in spans:
                requests += len(chunks(a, b, int(spec["chunk_days"]), False))
                missing_days += (b - a).total_seconds() / 86400
        bars = missing_days / 365.25 * per_year * bars_per_session(kind, plan_cfg, end.date())
        return {"kind": kind, "symbols": len(pairs), "already_complete": complete, "requests": requests,
                "days_back": (end - start).days, "chunk_days": int(spec["chunk_days"]), "bars": round(bars),
                "bytes": round(bars * bytes_per_bar)}

    for kind in fetch_cfg.get("order", ["day", "5minute", "minute", "options"]):
        if only and kind not in only:
            continue
        if kind == "options":
            opts = fetch_cfg.get("options") or {}
            if not opts.get("enabled", True):
                continue
            per_contract = math.ceil(int(opts.get("days", 100)) / int(opts.get("chunk_days", 55)))
            cap = int(opts.get("max_contracts_per_run", 600))
            requests = cap * per_contract
            rows.append({"kind": kind, "symbols": cap, "requests": requests, "bars": None, "bytes": None,
                         "note": f"at most {cap} live contracts per run (upper bound)"})
            total_requests += requests
            continue
        if kind == CONTINUOUS_KIND:
            spec = fetch_cfg.get(CONTINUOUS_KIND) or {}
            if not spec.get("enabled", False):
                continue
            stored = sum(cache.own_meta(kind, name).get("series") == CONTINUOUS_SOURCE for name in underlyings)
            requests = len(underlyings) + (len(underlyings) - stored) * (
                math.ceil(int(spec.get("days", 3800)) / int(spec.get("chunk_days", 1900))) - 1)
            rows.append({"kind": kind, "symbols": len(underlyings), "already_complete": None, "requests": requests,
                         "bars": None, "bytes": None, "note": f"Kite continuous futures day series, {stored} stored"})
            total_requests += requests
            continue
        spec = (fetch_cfg.get("intervals") or {}).get(kind)
        if not spec:
            continue
        row = interval_row(kind, kind_symbols(root, config, kind, underlyings, symbols))
        rows.append(row)
        total_requests += row["requests"]
        total_bytes += row["bytes"]
    lane = fetch_cfg.get("backfill") or {}
    if lane.get("enabled", False) and fmt == "gzip_yearly" and (not only or BACKFILL_KIND in only):
        # T-3806 review: the backfill lane's own series (its holes re-asks are not counted: a hole is found on a read)
        for kind, sources in (lane.get("universes") or {}).items():
            spec = (fetch_cfg.get("intervals") or {}).get(kind)
            if spec and sources:
                row = interval_row(kind, kind_symbols(root, config, kind, underlyings, symbols, sources=sources))
                rows.append({**row, "kind": f"{BACKFILL_KIND} {kind}", "lane": BACKFILL_KIND})
                total_requests += row["requests"]
                total_bytes += row["bytes"]
    seconds = total_requests / rate if rate > 0 else None
    runtime = float(fetch_cfg.get("max_runtime_minutes", 300)) * 60
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "data_root": str(root), "storage": fmt,
            "rate_limit_per_second": rate, "rows": rows, "requests": total_requests,
            "backfill_budget_minutes": float(lane.get("budget_minutes", 0)) if lane.get("enabled", False) else None,
            "kite_seconds": round(seconds) if seconds is not None else None,
            "runs_needed": math.ceil(seconds / runtime) if seconds and runtime > 0 else 0,
            "max_runtime_minutes": runtime / 60, "bytes": round(total_bytes),
            "blackout_ist": fetch_cfg.get("blackout_ist"), "network": "none (estimate only)"}


def format_plan(result: dict) -> str:
    def size(n):
        if n is None:
            return "-"
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or unit == "TB":
                return f"{n:,.1f} {unit}"
            n /= 1024

    def dur(s):
        return f"{s // 3600:.0f} h {s % 3600 // 60:02.0f} min" if s is not None else "-"
    rate = result["rate_limit_per_second"]
    lines = [f"Fetch plan (no request made) - data root {result['data_root']}, storage {result['storage']}, "
             f"{rate:g} requests/s, blackout {result['blackout_ist']} on session days",
             f"  {'interval':<10} {'symbols':>8} {'complete':>9} {'days back':>10} {'requests':>9} {'Kite time':>14} "
             f"{'bars (max)':>14} {'disk (max)':>12}"]
    for r in result["rows"]:
        lines.append(f"  {r['kind']:<10} {r['symbols']:>8} {r.get('already_complete', '-')!s:>9} "
                     f"{r.get('days_back', '-')!s:>10} {r['requests']:>9,} {dur(r['requests'] / rate):>14} "
                     f"{(format(r['bars'], ',') if r['bars'] is not None else '-'):>14} {size(r['bytes']):>12}"
                     + (f"  ({r['note']})" if r.get("note") else ""))
    lines.append(f"  {'total':<10} {'':>8} {'':>9} {'':>10} {result['requests']:>9,} "
                 f"{dur(result['kite_seconds']):>14} {'':>14} {size(result['bytes']):>12}")
    lines.append(f"  = {result['runs_needed']} run(s) of at most {result['max_runtime_minutes']:g} min "
                 f"(fetch.max_runtime_minutes), each resumable; only outside the blackout.")
    return "\n".join(lines)


# T-3393 (owner 12 Nov 2026): the backtest lacked futures day history of expired contracts (Kite's instrument list has
# live contracts only). Kite's continuous futures day series (shared.contracts.kite_history CONTINUOUS_*) is stored
# under its own kind, <own>/futures_continuous/<UNDERLYING>/<YYYY>.json.gz + meta.json carrying the KITE_CONTINUOUS
# label (live token, roll basis, docs source): never under ``day`` and never merged with a spot or per-contract series.
CONTINUOUS_KIND = "futures_continuous"


def live_futures(rows: list[dict], today: date) -> dict[str, dict]:
    """underlying -> the NFO future that expires first on or after ``today`` (Kite instrument list rows): the token
    Kite's continuous read is asked with (its docs: a live contract's instrument_token)."""
    out: dict[str, dict] = {}
    for r in rows:
        if r.get("segment") != "NFO-FUT" or r.get("instrument_type") != "FUT" or not r.get("expiry"):
            continue
        try:
            expiry = date.fromisoformat(str(r["expiry"])[:10])
            token = int(r["instrument_token"])
        except (KeyError, TypeError, ValueError):
            continue
        name = str(r.get("name") or "").upper()
        if name and expiry >= today and (name not in out or expiry < out[name]["expiry"]):
            out[name] = {"token": token, "tradingsymbol": r.get("tradingsymbol"), "expiry": expiry}
    return out


async def _fetch_continuous(client, base: str, headers: dict, pacer: Pacer, cache: Cache, config: dict,
                            underlyings: list[str], end: datetime, cap: datetime, since: date | None,
                            summary: dict) -> tuple[int, int, int]:
    """(written, skipped, failed): each F&O underlying's continuous futures day series, asked from the stored end
    minus READJUST_OVERLAP_DAYS (a re-stitched close is recorded in the meta, the fresh read wins), else
    ``futures_continuous.days`` back. A series whose coverage already reaches ``cap`` is skipped."""
    import httpx
    spec = (config.get("fetch") or {}).get(CONTINUOUS_KIND) or {}
    try:
        rows = await gateway_instruments(client, "NFO")
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise unreachable(exc) from exc
    except httpx.HTTPStatusError as exc:
        check_answer(exc.response)
        raise SourceDown(f"MarketDataUnavailableError: market-data answered HTTP {exc.response.status_code} "
                         f"{_status_word(exc.response)}for the NFO instrument list") from exc
    live = live_futures(rows, end.date())
    written = skipped = failed = 0
    for name in underlyings:
        future = live.get(name.upper())
        if future is None:
            summary["not_listed"].setdefault(CONTINUOUS_KIND, []).append(name)
            continue
        meta = cache.own_meta(CONTINUOUS_KIND, name)
        ours = meta.get("series") == CONTINUOUS_SOURCE and meta.get("to")
        held_to = datetime.fromisoformat(meta["to"]) if ours else None
        if held_to is not None and held_to >= cap:
            skipped += 1
            continue
        start = want_start(end, spec, since)
        if held_to is not None:
            start = max(start, held_to - timedelta(days=READJUST_OVERLAP_DAYS))
        try:
            fresh = await _historical(client, base, headers, pacer, future["token"], "day", start, end,
                                      int(spec.get("chunk_days", 1900)), config, continuous=True)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            failed += 1
            log.warning("backtest_fetch_failed", extra={"log_event": "backtest_fetch_failed", "log_fields": {
                "kind": CONTINUOUS_KIND, "symbol": name, "error": type(exc).__name__}})
            continue
        directory = cache.partition_dir(CONTINUOUS_KIND, name)
        stored = merge_candles(*(_read_candles(p) for p in sorted(directory.glob("*.json.gz")))) if ours else []
        moved = moved_closes(stored, fresh)
        tokens = list(dict.fromkeys([*(meta.get("live_tokens_seen") or []), future["token"]]))
        span_from = min([start.isoformat()] + ([meta["from"]] if ours and meta.get("from") else []),
                        key=datetime.fromisoformat)
        now_utc = datetime.now(timezone.utc).isoformat()
        write_partitioned(directory, fresh, {
            **continuous_label(future["token"], future["tradingsymbol"]), "underlying": name, "kind": CONTINUOUS_KIND,
            "live_expiry": future["expiry"].isoformat(), "live_tokens_seen": tokens, "from": span_from,
            "to": _later(meta.get("to") if ours else None, cap, max), "fetched_at": now_utc,
            "restitched": ({"at": now_utc, "closes": len(moved), "sample": moved[:3]} if moved
                           else meta.get("restitched"))})
        written += 1
    return written, skipped, failed


BACKFILL_KIND = "backfill"   # T-3806: ``fetch --only backfill`` runs the lane alone


async def _backfill(client, base: str, headers: dict, pacer: Pacer, cache: Cache, config: dict, root: Path,
                    ordered: list[str], symbols: list[str] | None, tokens: dict[str, int], end: datetime,
                    provisional: date | None, since: date | None) -> dict:
    """T-3806 review B1: the night's backfill lane (backtest.yaml ``fetch.backfill``), run only AFTER the regular kinds,
    option contracts included, so a big backfill can never cost a contract that expires today its only fetch (Kite keeps
    no bars of expired contracts). Its own budget: ``budget_minutes`` from its start, never past the run's own deadline;
    when it is spent the lane stops (resumable: the next night continues) and the night is still COMPLETE. It asks
    ``universes`` (e.g. fo_exited: the F&O stocks of a tested session that left the catalogue) and, with ``holes``, a day
    store's holes once more (``day_holes``: the history_gaps rule)."""
    spec = config.get("fetch") or {}
    lane = spec.get("backfill") or {}
    out: dict[str, Any] = {"status": "OFF"}
    if not lane.get("enabled", False):
        return out
    pacer.deadline = min(pacer.deadline, clock.monotonic() + float(lane.get("budget_minutes", 30)) * 60)
    out = {"status": "COMPLETE", "written": {}, "skipped": {}, "failed": {}, "requests_before": pacer.requests}
    gap = timedelta(minutes=float(spec.get("min_gap_minutes", 15)))
    sessions = Sessions()
    universes = lane.get("universes") or {}
    try:
        for kind in [k for k in spec.get("order", []) if k in (spec.get("intervals") or {})]:
            interval = spec["intervals"][kind]
            holes = bool(lane.get("holes", False)) and kind == "day"
            pairs = kind_symbols(root, config, kind, ordered, symbols, sources=universes.get(kind) or [])
            lane_symbols = {s for s, _ in pairs}
            if holes:   # the regular day series too, for their holes only (their regular sessions are asked already)
                pairs = list(dict(kind_symbols(root, config, kind, ordered, symbols) + pairs).items())
            counts = [0, 0, 0]
            for symbol, underlying in pairs:
                token = tokens.get(symbol)
                if token is None:
                    continue
                status = await _fetch_partitioned(client, base, headers, pacer, cache, kind, symbol, underlying, token,
                                                  want_start(end, interval, since), end, interval, gap, config,
                                                  cap=coverage_end(end, kind, provisional), sessions=sessions,
                                                  holes=holes, holes_only=symbol not in lane_symbols)
                counts[("written", "skipped", "failed").index(status)] += 1
            out["written"][kind], out["skipped"][kind], out["failed"][kind] = counts
            print(f"backfill {kind}: {counts[0]} written, {counts[1]} complete, {counts[2]} failed", flush=True)
    except BlackoutReached as exc:   # the lane's budget (or the run's deadline): the next night continues
        out["status"], out["detail"] = "STOPPED", str(exc)
    out["requests"] = pacer.requests - out.pop("requests_before")
    return out


async def fetch(config: dict | None = None, root: Path | None = None, symbols: list[str] | None = None,
                only: list[str] | None = None, now: Callable[[], datetime] | None = None,
                client_factory: Callable[[], Any] | None = None, settings: Any = None,
                session: str | None = None, since: date | None = None) -> dict:
    """``_fetch`` counted (owner review brief): the summary's ``history_reads`` and one plain line in the jobs log say
    what the night's history reads cost; series already complete count as skipped."""
    with history_run("backtest night fetch") as run:
        summary = await _fetch(config, root, symbols, only, now, client_factory, settings, session, since)
        run.skip(sum(summary.get("skipped", {}).values())
                 + sum(((summary.get("backfill") or {}).get("skipped") or {}).values()))
    return {**summary, "history_reads": run.result()}


async def _fetch(config: dict | None = None, root: Path | None = None, symbols: list[str] | None = None,
                 only: list[str] | None = None, now: Callable[[], datetime] | None = None,
                 client_factory: Callable[[], Any] | None = None, settings: Any = None,
                 session: str | None = None, since: date | None = None) -> dict:
    """Incremental fetch for the F&O universe. Returns a summary; stops cleanly at the blackout / runtime cap, and at
    once (T-1739) with SESSION_EXPIRED for a dead Kite login or SOURCE_DOWN when market-data cannot serve history.
    ``session`` (the batch session, YYYY-MM-DD) is recorded as missed when the run stops for either reason.
    T-1740: coverage is recorded only up to bar finality (``coverage_end``); T-2073: the day bars of ``session`` only
    to its open (provisional: the next night's chain re-reads them). ``since`` (``fetch --from``): the first session
    every interval asks for instead of its configured ``days`` back (``want_start``)."""
    import httpx

    config = config or load_config()
    root = Path(root or data_root(config) or "")
    if not root.is_dir():
        raise SystemExit("no replay data root found (data.roots in config/backtest.yaml or MIA_BACKTEST_DATA_DIR)")
    cache = Cache(root, config)
    fetch_cfg = config.get("fetch") or {}
    pacer = Pacer(config, now)
    provisional = date.fromisoformat(session) if session else None
    clock_now = pacer.now()
    refusal = fetch_refusal(clock_now, config)
    if refusal:
        return {"status": "BLACKOUT", "detail": f"{refusal}; nothing fetched", "requests": 0}
    headers = {}
    base = base_url()
    progress_path = root / (config.get("data") or {}).get("progress_file", "backtest/fetch_progress.json")
    started = datetime.now(timezone.utc)
    summary: dict[str, Any] = {"status": "COMPLETE", "started_at": started.isoformat(), "written": {}, "skipped": {},
                               "failed": {}, "not_listed": {}, "requests": 0, "data_root": str(root)}
    priority = priority_symbols(root, config)
    universe = cache.underlyings()
    if symbols:
        universe = [s for s in universe if s in set(symbols)] + [s for s in symbols if s not in set(universe)]
    first = [s for s in priority if not s.startswith("NFO:") and s in set(universe)]
    ordered = first + [s for s in universe if s not in set(first)]
    wanted_contracts = [s[4:] for s in priority if s.startswith("NFO:")]
    end = clock_now.astimezone(IST)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=float(fetch_cfg.get("request_timeout_seconds", 60))))
    order = [k for k in fetch_cfg.get("order", ["day", "5minute", "minute", "options"]) if not only or k in only]
    try:
        async with factory() as client:
            await pacer.wait()
            history_mark("catalogue")
            catalogue_rows = await _catalogue(client)
            tokens: dict[str, int] = {}
            for r in catalogue_rows:
                if r.get("segment") in {"NSE", "INDICES"}:
                    tokens.setdefault(r["tradingsymbol"], int(r["instrument_token"]))
            for kind in order:
                history_mark(kind)
                written = skipped = failed = 0
                cap = coverage_end(end, kind, provisional)
                if kind == "options":
                    opts = fetch_cfg.get("options") or {}
                    if not opts.get("enabled", True):
                        continue
                    contracts = option_jobs(cache, config, ordered, wanted_contracts, end.date())
                    for contract in contracts[:int(opts.get("max_contracts_per_run", 600))]:
                        path = cache.own / "options_minute" / f"{file_name(contract.tradingsymbol)}.json"
                        meta = _read_meta(path) if path.is_file() else {}
                        fetched = meta.get("fetched_at")
                        if fetched and datetime.now(timezone.utc) - datetime.fromisoformat(fetched) < timedelta(
                                days=float(opts.get("refresh_after_days", 1))):
                            skipped += 1
                            continue
                        start = end - timedelta(days=int(opts.get("days", 100)))
                        if meta.get("to"):
                            start = max(start, datetime.fromisoformat(meta["to"]) - timedelta(days=1))
                        try:
                            rows = await _historical(client, base, headers, pacer, contract.instrument_token,
                                                     opts.get("interval", "minute"), start, end,
                                                     int(opts.get("chunk_days", 55)), config, oi=True)
                        except (httpx.HTTPError, ValueError, KeyError) as exc:
                            failed += 1
                            log.warning("backtest_fetch_failed", extra={"log_event": "backtest_fetch_failed",
                                        "log_fields": {"kind": kind, "error": type(exc).__name__}})
                            continue
                        rows = merge_candles(_read_candles(path) if path.is_file() else [], rows)
                        _write(path, {"symbol": contract.tradingsymbol, "kind": "OPTION", "interval": "minute",
                                      "instrument_token": contract.instrument_token, "underlying": contract.underlying,
                                      "expiry": contract.expiry.isoformat(), "strike": contract.strike,
                                      "option_type": contract.option_type, "lot_size": contract.lot_size,
                                      "source": "KITE_HISTORICAL", "from": (meta.get("from") or start.isoformat()),
                                      "to": _later(meta.get("to"), cap, max),
                                      "fetched_at": datetime.now(timezone.utc).isoformat(), "candles": rows})
                        written += 1
                    summary["written"][kind], summary["skipped"][kind], summary["failed"][kind] = written, skipped, failed
                    continue
                if kind == CONTINUOUS_KIND:
                    if not (fetch_cfg.get(CONTINUOUS_KIND) or {}).get("enabled", False):
                        continue
                    counts = await _fetch_continuous(client, base, headers, pacer, cache, config, ordered, end,
                                                     coverage_end(end, "day", provisional), since, summary)
                    summary["written"][kind], summary["skipped"][kind], summary["failed"][kind] = counts
                    print(f"{kind}: {counts[0]} written, {counts[1]} already complete, {counts[2]} failed", flush=True)
                    continue
                spec = (fetch_cfg.get("intervals") or {}).get(kind)
                if not spec:
                    continue
                start = want_start(end, spec, since)
                gap = timedelta(minutes=float(fetch_cfg.get("min_gap_minutes", 15)))
                sessions = Sessions()
                for symbol, underlying in kind_symbols(root, config, kind, ordered, symbols):
                    token = tokens.get(symbol)
                    if token is None:
                        # T-2058: not in Kite's NSE / INDICES instrument list (NSE index lists carry DUMMY* test
                        # symbols, REITs and renamed names): nothing to request. Named in the summary, never a
                        # silent "failed" (16 a night on 26 Oct while no request had failed).
                        summary["not_listed"].setdefault(kind, []).append(symbol)
                        continue
                    if storage_format(config) == "gzip_yearly":
                        status = await _fetch_partitioned(client, base, headers, pacer, cache, kind, symbol,
                                                          underlying, token, start, end, spec, gap, config,
                                                          cap=cap, sessions=sessions)
                        if status == "skipped":
                            skipped += 1
                            continue
                        if status == "failed":
                            failed += 1
                            continue
                        written += 1
                        if written % 25 == 0:
                            print(f"{kind}: {written} written, {skipped} complete, {failed} failed, "
                                  f"{pacer.requests} requests", flush=True)
                            _progress(progress_path, {"last_kind": kind, "last_symbol": symbol,
                                                      "requests": pacer.requests,
                                                      "updated_at": datetime.now(timezone.utc).isoformat()})
                        continue
                    path = cache.own / kind / f"{file_name(symbol)}.json"
                    meta = _read_meta(path) if path.is_file() else {}
                    # Gaps shorter than fetch.min_gap_minutes are not worth a request (a re-run seconds later).
                    # T-2797: coverage is this file's own record only, never the evening caches' span.
                    covered = meta
                    spans = [(a, b) for a, b in missing_spans(covered, start, end) if b - a >= gap]
                    if not spans:
                        skipped += 1
                        continue
                    try:
                        fresh: list[list] = []
                        for a, b in spans:
                            fresh += await _historical(client, base, headers, pacer, token, kind, a, b,
                                                       int(spec["chunk_days"]), config)
                    except (httpx.HTTPError, ValueError, KeyError) as exc:
                        failed += 1
                        log.warning("backtest_fetch_failed", extra={"log_event": "backtest_fetch_failed",
                                    "log_fields": {"kind": kind, "symbol": symbol, "error": type(exc).__name__}})
                        continue
                    rows = merge_candles(_read_candles(path) if path.is_file() else [], fresh)
                    # Requested coverage (with the existing caches): Kite has no bars before a listing date, so
                    # `from` records what was asked for, `candles` what exists.
                    span_from = min([start.isoformat()] + ([meta["from"]] if meta.get("from") else []),
                                    key=datetime.fromisoformat)
                    _write(path, {"symbol": symbol, "underlying": underlying, "kind": kind.upper(),
                                  "instrument_token": token, "interval": kind, "source": "KITE_HISTORICAL",
                                  "from": span_from, "to": _later(meta.get("to"), cap, max),
                                  "fetched_at": datetime.now(timezone.utc).isoformat(), "candles": rows})
                    written += 1
                    if written % 25 == 0:
                        print(f"{kind}: {written} written, {skipped} complete, {failed} failed, "
                              f"{pacer.requests} requests", flush=True)
                        _progress(progress_path, {"last_kind": kind, "last_symbol": symbol, "requests": pacer.requests,
                                                  "updated_at": datetime.now(timezone.utc).isoformat()})
                summary["written"][kind], summary["skipped"][kind], summary["failed"][kind] = written, skipped, failed
                absent = summary["not_listed"].get(kind) or []
                print(f"{kind}: {written} written, {skipped} already complete, {failed} failed"
                      + (f", {len(absent)} not in Kite's instrument list ({', '.join(absent)})" if absent else ""),
                      flush=True)
            # T-3806 review B1: the backfill lane runs only here, after every regular kind (option contracts included)
            # finished; a regular pass stopped by its budget never reaches it
            if storage_format(config) == "gzip_yearly" and (not only or BACKFILL_KIND in only):
                history_mark("backfill")
                summary["backfill"] = await _backfill(client, base, headers, pacer, cache, config, root, ordered, symbols,
                                                      tokens, end, provisional, since)
    except BlackoutReached as exc:
        summary["status"], summary["detail"] = "STOPPED", str(exc)
    except SessionExpired as exc:
        summary["status"], summary["detail"] = "SESSION_EXPIRED", str(exc)
    except SourceDown as exc:
        summary["status"], summary["detail"] = "SOURCE_DOWN", exc.error
    summary["requests"] = pacer.requests
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    summary["elapsed_seconds"] = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    summary["session"] = session
    previous = _read_json_or_empty(progress_path)
    summary["missed"] = missed_record(previous, summary, session)
    _progress(progress_path, {"last_run": summary, "missed": summary["missed"]})
    return summary
