"""Read-only Kite Connect client for the Insight data service (T-143).

Only market-data GETs: /quote, /instruments/{exchange}, /instruments/historical. No order endpoints exist here.
Credentials are read from Athena's Kite session file on every call (Athena replaces it atomically on login),
never logged, never returned to callers.
"""
from __future__ import annotations

import asyncio
import csv
import io
import os
import time
from datetime import date, datetime
from pathlib import Path

import httpx

KITE_BASE = os.getenv("ZERODHA_API_BASE_URL", "https://api.kite.trade").rstrip("/")
QUOTE_BATCH = 400          # Kite allows up to 500 instruments per /quote call
MIN_INTERVAL = 0.35        # seconds between Kite calls (~3/s, inside Kite's per-endpoint limits)


class KiteError(RuntimeError):
    def __init__(self, message: str, status: str = "ERROR"):
        super().__init__(message)
        self.status = status


def _kite_env_file() -> Path:
    default = Path(__file__).resolve().parent.parent / "athena" / "app" / "ai" / ".env.local"
    return Path(os.getenv("ATHENA_KITE_ENV_FILE", str(default)))


def credentials() -> tuple[str | None, str | None]:
    """(api_key, access_token) from one snapshot of Athena's session file, else the environment."""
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
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self._instruments: dict[str, tuple[str, list[dict]]] = {}
        self.last_error: str | None = None
        self.last_ok_at: float | None = None

    async def _get(self, path: str, params=None, *, raw: bool = False):
        api_key, token = credentials()
        if not api_key or not token:
            raise KiteError("Kite is not logged in (log in from MIA Settings)", "UNCONFIGURED")
        async with self._lock:
            wait = self._last_call + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()
            try:
                r = await self.client.get(f"{KITE_BASE}{path}", params=params,
                                          headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"})
            except httpx.HTTPError as exc:
                self.last_error = f"Kite request failed: {type(exc).__name__}"
                raise KiteError(self.last_error, "DISCONNECTED") from exc
        if r.status_code == 403:
            self.last_error = "Kite session expired: log in again from MIA Settings"
            raise KiteError(self.last_error, "TOKEN_EXPIRED")
        if r.status_code != 200:
            self.last_error = f"Kite returned HTTP {r.status_code}"
            raise KiteError(self.last_error)
        self.last_error, self.last_ok_at = None, time.time()
        if raw:
            return r.text
        body = r.json()
        if body.get("status") != "success":
            raise KiteError("Kite response was not successful")
        return body.get("data")

    async def quote(self, instruments: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for start in range(0, len(instruments), QUOTE_BATCH):
            batch = instruments[start:start + QUOTE_BATCH]
            data = await self._get("/quote", params=[("i", i) for i in batch]) or {}
            out.update(data)
        return out

    async def instruments(self, exchange: str = "NFO") -> list[dict]:
        """Instrument master for one exchange, downloaded once per day and cached on disk."""
        today = date.today().isoformat()
        cached = self._instruments.get(exchange)
        if cached and cached[0] == today:
            return cached[1]
        path = self.cache_dir / f"instruments-{exchange}-{today}.csv"
        if path.is_file():
            text = path.read_text(encoding="utf-8")
        else:
            text = await self._get(f"/instruments/{exchange}", raw=True)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            for old in self.cache_dir.glob(f"instruments-{exchange}-*.csv"):
                if old != path:
                    old.unlink(missing_ok=True)
        rows = list(csv.DictReader(io.StringIO(text)))
        self._instruments[exchange] = (today, rows)
        return rows

    async def historical(self, token: int | str, interval: str, start: datetime, end: datetime, oi: bool = True) -> list[list]:
        data = await self._get(f"/instruments/historical/{token}/{interval}", params={
            "from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"), "oi": int(oi)})
        return (data or {}).get("candles") or []
