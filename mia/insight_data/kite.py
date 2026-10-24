"""Read-only Kite Connect client for the Insight data service (T-143).

Only market-data GETs: /quote, /instruments/{exchange}, /instruments/historical. No order endpoints exist here.
Credentials are read from the server's Kite session file on every call (the server replaces it atomically on login),
never logged, never returned to callers.
"""
from __future__ import annotations

import asyncio
import contextvars
import csv
import hashlib
import io
import os
import re
import time
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

import httpx

KITE_BASE = os.getenv("ZERODHA_API_BASE_URL", "https://api.kite.trade").rstrip("/")
QUOTE_BATCH = 400          # Kite allows up to 500 instruments per /quote call
QUOTE_CACHE_TTL = 1.5      # collapse Dashboard / Insight overlap at the shared quote budget (T-1104)
IST = timezone(timedelta(hours=5, minutes=30))
INSTRUMENTS_READY = dtime(8, 35)  # Kite's daily instrument dump is available by ~08:30 IST
# Live 24 Oct (Saturday, Kite logged out): every market-data read still sent the rejected token to Kite - 338 calls in
# 34 min, each answered 403 after a 2-5 s wait for its limiter slot, so ~80 % of market-data's answers were slow 503s.
# A token Kite rejected (403 TokenException) is not sent again: the same token is answered TOKEN_EXPIRED at once, with
# no Kite call and no limiter slot. A new token (the server writes it on login) is tried at once; the same token is
# re-tried at most once per this many seconds (a rejected Kite token never becomes valid again; this only bounds a
# wrong reading).
REJECTED_TOKEN_RECHECK_S = float(os.getenv("KITE_REJECTED_TOKEN_RECHECK_SECONDS", "") or 300)
SESSION_EXPIRED = "Kite session expired: log in again from MIA Settings"

# T-1313: which MIA service asked. Each service's market-data client sends CALLER_HEADER; the app's middleware sets
# CALLER for the request, and every kite_market_request event and the candle cache counters carry it. A shared
# (coalesced) Kite call runs in the context of the request that started it.
CALLER_HEADER = "X-MarketMind-Caller"
CALLER: contextvars.ContextVar[str] = contextvars.ContextVar("marketmind_caller", default="unknown")
_CALLER_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")


def caller_tag(value: str | None) -> str:
    """A header value as a caller tag: lower-case [a-z0-9._-], at most 40 chars; anything else is "unknown"."""
    tag = (value or "").strip().lower()
    return tag if _CALLER_RE.fullmatch(tag) else "unknown"


def _error_type(response) -> str | None:
    """Kite's ``error_type`` of an error answer (TokenException, PermissionException, ...), None when unreadable."""
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("error_type") if isinstance(body, dict) else None


class KiteError(RuntimeError):
    def __init__(self, message: str, status: str = "ERROR"):
        super().__init__(message)
        self.status = status


def _kite_env_file() -> Path:
    default = Path(__file__).resolve().parent.parent / "server" / ".env.local"
    return Path(os.getenv("SERVER_KITE_ENV_FILE", str(default)))


def credentials() -> tuple[str | None, str | None]:
    """(api_key, access_token) from one snapshot of the server's session file, else the environment."""
    path = _kite_env_file()
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep:
                values[key.strip().removeprefix("export ").strip()] = value.strip().strip("\"'")
    else:
        values = dict(os.environ)
    api_key = values.get("ZERODHA_API_KEY") or values.get("KITE_API_KEY") or None
    token = values.get("ZERODHA_ACCESS_TOKEN") or values.get("KITE_ACCESS_TOKEN") or None
    return api_key, token


class KiteClient:
    def __init__(self, cache_dir: Path, client: httpx.AsyncClient | None = None):
        self.cache_dir = cache_dir
        self.client = client or httpx.AsyncClient(timeout=15.0)
        # T-951: one queue per Kite endpoint family, not one for the whole process. With a single lock, a quote call
        # waiting ~1.25 s for its shared-limiter slot held every historical call behind it (15-16 Oct: historical
        # requests queued p50 2.6 s / p90 4.9 s while the historical budget was 35 % used; the orchestrator's 5 s
        # candle reads timed out). Kite's limits are per family; the shared limiter (kite_limiter) still spaces each.
        self._locks: dict[str, asyncio.Lock] = {}
        self.queue_granted: dict[str, int] = {}     # T-1520: Kite calls granted per endpoint class since start
        self._quote_lock = asyncio.Lock()
        self._quote_cache: dict[str, tuple[float, dict]] = {}
        self._instruments: dict[str, tuple[str, list[dict], bool]] = {}
        self._master = None                 # DF-1 versioned instrument master (created on first complete list)
        self.master_error: str | None = None
        self.instruments_fetched_at: str | None = None
        self.last_error: str | None = None
        self.last_ok_at: float | None = None
        self._rejected: tuple[str, float] | None = None   # (token fingerprint, monotonic time Kite rejected it)
        self.rejected_skips = 0                           # reads answered TOKEN_EXPIRED without calling Kite
        from insight_data.history_days import HistoryDays
        # T-1520: history held by (token, interval, day): completed days kept on disk, today's completed bars only,
        # one Kite call per missing range, identical misses in flight share it.
        self.candle_cache = HistoryDays(cache_dir / "history_days.sqlite3")
        # Optional, deliberately metadata-only observer installed by the service app.
        self.request_observer = None

    def _observe_request(self, family: str, status: int, duration_ms: float) -> None:
        observer = self.request_observer
        if observer is None:
            return
        try:
            observer(family=family, status=status, duration_ms=round(duration_ms, 2), caller=CALLER.get())
        except Exception:
            # Telemetry must never make a read-only market-data request fail.
            pass

    async def _get(self, path: str, params=None, *, raw: bool = False):
        api_key, token = credentials()
        if not api_key or not token:
            raise KiteError("Kite is not logged in (log in from MIA Settings)", "UNCONFIGURED")
        fingerprint = hashlib.sha256(token.encode()).hexdigest()[:16]   # compared in memory only, never logged
        rejected = self._rejected
        if rejected and rejected[0] == fingerprint and time.monotonic() - rejected[1] < REJECTED_TOKEN_RECHECK_S:
            self.rejected_skips += 1
            self.last_error = SESSION_EXPIRED
            raise KiteError(SESSION_EXPIRED, "TOKEN_EXPIRED")
        import kite_limiter     # T-374: shared per-key budget by endpoint family (limits: mia/config/kite_limits.yaml)
        family = kite_limiter.family_for_path(path)
        # T-1520: one queue per endpoint class; the queue covers the slot grant only. Spacing is the shared limiter's
        # alone (the per-process MIN_INTERVAL second limiter is gone), and the HTTP call runs after the grant, so a slow
        # Kite answer no longer stretches the spacing of the calls queued behind it.
        async with self._locks.setdefault(family, asyncio.Lock()):
            await kite_limiter.acquire(family)
            self.queue_granted[family] = self.queue_granted.get(family, 0) + 1
        started = time.perf_counter()
        try:
            r = await self.client.get(f"{KITE_BASE}{path}", params=params,
                                      headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"})
        except httpx.HTTPError as exc:
            self._observe_request(family, 0, (time.perf_counter() - started) * 1000)
            self.last_error = f"Kite request failed: {type(exc).__name__}"
            raise KiteError(self.last_error, "DISCONNECTED") from exc
        self._observe_request(family, r.status_code, (time.perf_counter() - started) * 1000)
        if r.status_code == 403:
            self.last_error = SESSION_EXPIRED
            if _error_type(r) == "TokenException":   # the token itself (a PermissionException is one endpoint's refusal)
                self._rejected = (fingerprint, time.monotonic())
            raise KiteError(self.last_error, "TOKEN_EXPIRED")
        if r.status_code != 200:
            self.last_error = f"Kite returned HTTP {r.status_code}"
            raise KiteError(self.last_error)
        self.last_error, self.last_ok_at, self._rejected = None, time.time(), None
        if raw:
            return r.text
        body = r.json()
        if body.get("status") != "success":
            raise KiteError("Kite response was not successful")
        return body.get("data")

    async def quote(self, instruments: list[str]) -> dict[str, dict]:
        # Dashboard and Insight can request overlapping symbol sets in the same poll window. Hold only the quote
        # family lock while resolving misses: identical requests coalesce, and partial overlaps fetch only uncached
        # symbols. The cache is intentionally short and successful values only; a failure is retried by the next poll.
        async with self._quote_lock:
            now = time.monotonic()
            requested = list(dict.fromkeys(instruments))
            cached: dict[str, dict] = {}
            for symbol in requested:
                entry = self._quote_cache.get(symbol)
                if entry is not None and now - entry[0] < QUOTE_CACHE_TTL:
                    cached[symbol] = entry[1]
            missing = [symbol for symbol in requested if symbol not in cached]
            fetched: dict[str, dict] = {}
            for start in range(0, len(missing), QUOTE_BATCH):
                batch = missing[start:start + QUOTE_BATCH]
                fetched.update(await self._get("/quote", params=[("i", i) for i in batch]) or {})
            stored_at = time.monotonic()
            for symbol, value in fetched.items():
                self._quote_cache[symbol] = (stored_at, value)
            # Bound memory if callers ask for a changing universe of symbols.
            if len(self._quote_cache) > 2_000:
                self._quote_cache = {symbol: entry for symbol, entry in self._quote_cache.items()
                                     if stored_at - entry[0] < QUOTE_CACHE_TTL}
            return {**cached, **fetched}

    async def instruments(self, exchange: str = "NFO") -> list[dict]:
        """Kite instrument master (lots, strikes, expiries) — the source of truth for contract facts (R-068).
        Kite publishes the day's list early morning; a copy fetched before INSTRUMENTS_READY on a trading day
        is replaced once that time passes, and a new IST day always refetches."""
        now = datetime.now(IST)
        today = now.date().isoformat()
        ready = now.time() >= INSTRUMENTS_READY
        cached = self._instruments.get(exchange)
        if cached and cached[0] == today and (cached[2] or not ready):
            return cached[1]
        final = self.cache_dir / f"instruments-{exchange}-{today}.csv"
        early = self.cache_dir / f"instruments-{exchange}-{today}-early.csv"
        if final.is_file():
            text, complete = final.read_text(encoding="utf-8"), True
        elif early.is_file() and not ready:
            text, complete = early.read_text(encoding="utf-8"), False
        else:
            text, complete = await self._get(f"/instruments/{exchange}", raw=True), ready
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (final if complete else early).write_text(text, encoding="utf-8")
            keep = final if complete else early
            # DF-1: complete days are kept (compressed), never deleted: point-in-time contract identity.
            from insight_data.instrument_master import compress_old_dumps
            compress_old_dumps(self.cache_dir, exchange, keep)
        rows = list(csv.DictReader(io.StringIO(text)))
        if complete:
            await self._fold_into_master(exchange, now, rows)
        self.instruments_fetched_at = now.isoformat()
        self._instruments[exchange] = (today, rows, complete)
        return rows

    async def _fold_into_master(self, exchange: str, now: datetime, rows: list[dict]) -> None:
        """DF-1: fold the day's complete list into the versioned master; a failure is recorded, never raised."""
        try:
            from insight_data.instrument_master import InstrumentMaster
            if self._master is None:
                self._master = InstrumentMaster(self.cache_dir / "instrument_master.sqlite3")
            await asyncio.to_thread(self._master.ingest, exchange, now.date(), rows, now.isoformat())
            self.master_error = None
        except Exception as exc:
            self.master_error = f"{type(exc).__name__}: {exc}"[:200]

    async def historical(self, token: int | str, interval: str, start: datetime, end: datetime, oi: bool = True) -> list[list]:
        """Kite candles through the T-1520 day-piece cache (``history_days``): held days are served without a Kite
        call, and the one Kite call of a miss asks only for the range not held (never wider than the caller's)."""
        async def fetch(span_from: datetime, span_to: datetime):
            params = {"from": span_from.strftime("%Y-%m-%d %H:%M:%S"), "to": span_to.strftime("%Y-%m-%d %H:%M:%S"),
                      "oi": int(oi)}
            data = await self._get(f"/instruments/historical/{token}/{interval}", params=params)
            return (data or {}).get("candles") or []
        return await self.candle_cache.get(token, interval, start, end, oi, fetch, caller=CALLER.get())
