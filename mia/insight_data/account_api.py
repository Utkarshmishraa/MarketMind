"""T-1554 / T-1555: the account reads and the Kite permission probe, served by the one Kite caller (market-data).

GET /api/account/{name} (holdings, trades, orders, profile, margins: market_contracts.gateway_reads.ACCOUNT_PATHS) and
GET /api/diagnostics/kite go through this process's Kite client, so they share its endpoint-class queues, the shared
limiter and the rejected-token memory. Read only when the callers' switch ``MIA_KITE_GATEWAY_READS`` is on (default
off); the account bodies are passed through as Kite returned them and never logged. Nothing here orders anything."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException

import market_schedule
from market_contracts.gateway_reads import ACCOUNT_PATHS


def probes(today: date) -> list[tuple[str, str, dict | None]]:
    """The user-run Kite permission probe (Settings, Kite diagnostics): (name, Kite path, query) per endpoint class, the
    same five the Server probed directly. The day-candle probe asks the 30 days before ``today`` (the IST day)."""
    since, until = (today - timedelta(days=30)).isoformat(), (today - timedelta(days=1)).isoformat()
    return [("profile", "/user/profile", None), ("margins", "/user/margins", None),
            ("quoteLtp", "/quote/ltp", {"i": "NSE:SBIN"}), ("quote", "/quote", {"i": "NSE:SBIN"}),
            ("historical", "/instruments/historical/779521/day",
             {"from": f"{since} 00:00:00", "to": f"{until} 23:59:59"})]


def install(app: FastAPI, data) -> None:
    @app.get("/api/account/{name}")
    async def account(name: str):
        path = ACCOUNT_PATHS.get(name)
        if path is None:
            raise HTTPException(status_code=404, detail="unknown account read")
        body = await data.kite._get(path)          # a KiteError is the app's 503 / 502 answer with its status
        return {"provider": "KITE", "read": name, "data": body,
                "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    @app.get("/api/diagnostics/kite")
    async def diagnostics():
        today = datetime.now(market_schedule.IST).date()
        return {"provider": "KITE", "checks": [{"name": name, **await data.kite.probe(path, params)}
                                               for name, path, params in probes(today)]}
