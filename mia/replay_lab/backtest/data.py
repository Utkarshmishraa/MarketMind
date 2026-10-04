"""Backtest data: read merged candle caches, and an incremental, resumable Kite historical fetch (read only).

Reading merges the backtest cache (``<root>/backtest/<interval>/<SYMBOL>.json``) with the existing replay caches
listed in ``config/backtest.yaml`` ``data.existing``; nothing existing is ever deleted or rewritten.

Fetching respects a configurable blackout (no Kite request between 08:45 and 15:45 IST on weekdays, because the
live scanner shares the key) and a configurable rate limit below Kite's 3 requests/second. Each file is written
atomically after its symbol completes, so a stopped run resumes where it left off. Credentials come from
``orchestrator.config.load_settings()`` (the same source as the other replay fetch tools) and are never printed.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import sqlite3
import time as clock
from bisect import bisect_left
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable

from orchestrator.ideas.options import Contract
from orchestrator.ideas.series import IST, Bar, bars_from_kite
from replay_lab.backtest import data_root, file_name, load_config

log = logging.getLogger("replay_lab.backtest")


class BlackoutReached(RuntimeError):
    """The Kite blackout window started; the run stops (resumable)."""


class SessionExpired(RuntimeError):
    """Kite answered 403 (session/token invalid); the run stops."""


# ── reading ───────────────────────────────────────────────────────────────────────────────────────────────────

def _read_candles(path: Path) -> list[list]:
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    except (OSError, ValueError):
        return []


def _read_meta(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in payload.items() if k != "candles"} | {"count": len(payload.get("candles") or []),
                                                                  "first": (payload.get("candles") or [[None]])[0][0],
                                                                  "last": (payload.get("candles") or [[None]])[-1][0]}


def merge_candles(*sources: list[list]) -> list[list]:
    """Union by candle timestamp (later sources win); sorted by time."""
    merged: dict[str, list] = {}
    for rows in sources:
        for row in rows or []:
            merged[str(row[0])] = row
    return [merged[key] for key in sorted(merged)]


class Cache:
    """Read-only merged view of the backtest cache and the existing replay caches under one data root."""

    def __init__(self, root: Path, config: dict) -> None:
        self.root, self.config = Path(root), config
        data = config.get("data") or {}
        self.own = self.root / data.get("cache_dir", "backtest")
        self.existing = data.get("existing") or {}
        self._contracts: dict[str, list[Contract]] | None = None

    def _paths(self, kind: str, symbol: str) -> list[Path]:
        own = self.own / kind / f"{file_name(symbol)}.json"
        rest = [self.root / p.format(symbol=symbol, file=file_name(symbol), name=symbol)
                for p in self.existing.get(kind) or []]
        return rest + [own]  # the backtest's own (newest) copy wins on duplicate timestamps

    def candles(self, kind: str, symbol: str) -> list[list]:
        return merge_candles(*(_read_candles(p) for p in self._paths(kind, symbol) if p.is_file()))

    def bars(self, kind: str, symbol: str) -> list[Bar]:
        return bars_from_kite(self.candles(kind, symbol))

    def daily(self, symbol: str) -> list[Bar]:
        return self.bars("day", symbol)

    def option_minutes(self, tradingsymbol: str) -> list[Bar]:
        return self.bars("options_minute", tradingsymbol)

    # Kite NFO catalogue cached by replay_lab.tools.catalogue (read from the data root, not the module folder).
    def contracts(self) -> dict[str, list[Contract]]:
        if self._contracts is None:
            grouped: dict[str, list[Contract]] = {}
            path = self.root / "catalogue" / "nfo_options.json"
            try:
                rows = json.loads(path.read_text(encoding="utf-8")).get("rows") or []
            except (OSError, ValueError):
                rows = []
            for r in rows:
                grouped.setdefault(r["name"], []).append(Contract(
                    r["tradingsymbol"], int(r["instrument_token"]), r["name"], date.fromisoformat(r["expiry"]),
                    float(r["strike"]), r["option_type"], int(r["lot_size"])))
            self._contracts = grouped
        return self._contracts

    def underlyings(self) -> list[str]:
        return sorted(self.contracts())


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
    fetch = config.get("fetch") or {}
    window = fetch.get("blackout_ist") or {}
    if not window:
        return False
    local = now.astimezone(IST)
    if local.weekday() not in set(fetch.get("blackout_weekdays", [0, 1, 2, 3, 4])):
        return False
    start, end = time.fromisoformat(window["start"]), time.fromisoformat(window["end"])
    return start <= local.time() < end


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
        if in_blackout(self.now(), self.config):
            raise BlackoutReached("Kite fetch blackout window reached")
        if clock.monotonic() > self.deadline:
            raise BlackoutReached("max_runtime_minutes reached")
        current = clock.monotonic()
        if current < self.next_at:
            await asyncio.sleep(self.next_at - current)
        self.next_at = max(current, self.next_at) + self.interval
        self.requests += 1


# ── fetching ──────────────────────────────────────────────────────────────────────────────────────────────────

async def _historical(client, base: str, headers: dict, pacer: Pacer, token: int, interval: str,
                      start: datetime, end: datetime, chunk_days: int, config: dict) -> list[list]:
    fetch = config.get("fetch") or {}
    rows, cursor = [], start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=chunk_days), end)
        response = None
        for attempt in range(int(fetch.get("retries", 3)) + 1):
            await pacer.wait()
            response = await client.get(f"{base}/instruments/historical/{token}/{interval}", headers=headers,
                                        params={"from": cursor.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                                                "to": chunk_end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")})
            if response.status_code == 403:
                raise SessionExpired("Kite answered 403: reconnect Zerodha in MIA Settings")
            if response.status_code not in (429, 500, 502, 503, 504):
                break
            await asyncio.sleep(float(fetch.get("retry_backoff_seconds", 2.0)) * (attempt + 1))
        response.raise_for_status()
        rows.extend((response.json().get("data") or {}).get("candles") or [])
        cursor = chunk_end + timedelta(seconds=1)
    return merge_candles(rows)


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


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


def _span_from_existing(cache: Cache, kind: str, symbol: str) -> dict:
    """Coverage already present in the existing caches (so they are not fetched again)."""
    rows = merge_candles(*(_read_candles(p) for p in cache._paths(kind, symbol)[:-1] if p.is_file()))
    if not rows:
        return {}
    parse = lambda s: bars_from_kite([[s, 0, 0, 0, 0, 0]])[0].ts
    return {"from": parse(rows[0][0]).isoformat(), "to": parse(rows[-1][0]).isoformat()}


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


async def fetch(config: dict | None = None, root: Path | None = None, symbols: list[str] | None = None,
                only: list[str] | None = None, now: Callable[[], datetime] | None = None,
                client_factory: Callable[[], Any] | None = None, settings: Any = None) -> dict:
    """Incremental fetch for the F&O universe. Returns a summary; stops cleanly at the blackout / runtime cap."""
    import httpx

    config = config or load_config()
    root = Path(root or data_root(config) or "")
    if not root.is_dir():
        raise SystemExit("no replay data root found (data.roots in config/backtest.yaml or MIA_BACKTEST_DATA_DIR)")
    cache = Cache(root, config)
    fetch_cfg = config.get("fetch") or {}
    pacer = Pacer(config, now)
    clock_now = pacer.now()
    if in_blackout(clock_now, config):
        return {"status": "BLACKOUT", "detail": "inside the Kite fetch blackout window; nothing fetched", "requests": 0}
    if settings is None:
        from orchestrator.config import load_settings
        settings = load_settings()
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured.")
    headers = {"X-Kite-Version": "3",
               "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    base = settings.zerodha_api_base_url
    progress_path = root / (config.get("data") or {}).get("progress_file", "backtest/fetch_progress.json")
    started = datetime.now(timezone.utc)
    summary: dict[str, Any] = {"status": "COMPLETE", "started_at": started.isoformat(), "written": {}, "skipped": {},
                               "failed": {}, "requests": 0, "data_root": str(root)}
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
            response = await client.get(f"{base}/instruments/NSE", headers=headers)
            if response.status_code == 403:
                raise SessionExpired("Kite answered 403: reconnect Zerodha in MIA Settings")
            response.raise_for_status()
            tokens: dict[str, int] = {}
            for r in csv.DictReader(io.StringIO(response.text)):
                if r.get("segment") in {"NSE", "INDICES"}:
                    tokens.setdefault(r["tradingsymbol"], int(r["instrument_token"]))
            for kind in order:
                written = skipped = failed = 0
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
                                                     int(opts.get("chunk_days", 55)), config)
                        except (httpx.HTTPError, ValueError, KeyError) as exc:
                            failed += 1
                            log.warning("backtest_fetch_failed", extra={"athena_event": "backtest_fetch_failed",
                                        "athena_fields": {"kind": kind, "error": type(exc).__name__}})
                            continue
                        rows = merge_candles(_read_candles(path) if path.is_file() else [], rows)
                        _write(path, {"symbol": contract.tradingsymbol, "kind": "OPTION", "interval": "minute",
                                      "instrument_token": contract.instrument_token, "underlying": contract.underlying,
                                      "expiry": contract.expiry.isoformat(), "strike": contract.strike,
                                      "option_type": contract.option_type, "lot_size": contract.lot_size,
                                      "source": "KITE_HISTORICAL", "from": (meta.get("from") or start.isoformat()),
                                      "to": end.isoformat(), "fetched_at": datetime.now(timezone.utc).isoformat(),
                                      "candles": rows})
                        written += 1
                    summary["written"][kind], summary["skipped"][kind], summary["failed"][kind] = written, skipped, failed
                    continue
                spec = (fetch_cfg.get("intervals") or {}).get(kind)
                if not spec:
                    continue
                want_start = end - timedelta(days=int(spec["days"]))
                for underlying in ordered:
                    symbol = nse_symbol(underlying, config)
                    token = tokens.get(symbol)
                    if token is None:
                        failed += 1
                        continue
                    path = cache.own / kind / f"{file_name(symbol)}.json"
                    meta = _read_meta(path) if path.is_file() else {}
                    covered = meta if meta.get("from") else _span_from_existing(cache, kind, symbol)
                    # Gaps shorter than fetch.min_gap_minutes are not worth a request (a re-run seconds later).
                    gap = timedelta(minutes=float(fetch_cfg.get("min_gap_minutes", 15)))
                    spans = [(a, b) for a, b in missing_spans(covered, want_start, end) if b - a >= gap]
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
                        log.warning("backtest_fetch_failed", extra={"athena_event": "backtest_fetch_failed",
                                    "athena_fields": {"kind": kind, "symbol": symbol, "error": type(exc).__name__}})
                        continue
                    rows = merge_candles(_read_candles(path) if path.is_file() else [], fresh)
                    # Requested coverage (with the existing caches): Kite has no bars before a listing date, so
                    # `from` records what was asked for, `candles` what exists.
                    span_from = min([want_start.isoformat()] + ([meta["from"]] if meta.get("from") else []),
                                    key=datetime.fromisoformat)
                    _write(path, {"symbol": symbol, "underlying": underlying, "kind": kind.upper(),
                                  "instrument_token": token, "interval": kind, "source": "KITE_HISTORICAL",
                                  "from": span_from,
                                  "to": end.isoformat(), "fetched_at": datetime.now(timezone.utc).isoformat(),
                                  "candles": rows})
                    written += 1
                    if written % 25 == 0:
                        print(f"{kind}: {written} written, {skipped} complete, {failed} failed, "
                              f"{pacer.requests} requests", flush=True)
                        _progress(progress_path, {"last_kind": kind, "last_symbol": symbol, "requests": pacer.requests,
                                                  "updated_at": datetime.now(timezone.utc).isoformat()})
                summary["written"][kind], summary["skipped"][kind], summary["failed"][kind] = written, skipped, failed
                print(f"{kind}: {written} written, {skipped} already complete, {failed} failed", flush=True)
    except BlackoutReached as exc:
        summary["status"], summary["detail"] = "STOPPED", str(exc)
    except SessionExpired as exc:
        summary["status"], summary["detail"] = "SESSION_EXPIRED", str(exc)
    summary["requests"] = pacer.requests
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    summary["elapsed_seconds"] = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    _progress(progress_path, {"last_run": summary})
    return summary
