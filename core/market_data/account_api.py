"""T-1554 / T-1555: the account reads and the Kite permission probe, served by the one Kite caller (market-data).

GET /api/account/{name} (holdings, trades, orders, profile, margins, auctions, alerts, mf_holdings, mf_sips:
shared.contracts.gateway_reads.ACCOUNT_PATHS), GET /api/account/alerts/{uuid}/history (T-3393: one Kite alert's trigger
history, read only) and
GET /api/diagnostics/kite go through this process's Kite client, so they share its endpoint-class queues, the shared
limiter and the rejected-token memory. Read only when the callers' switch ``MIA_KITE_GATEWAY_READS`` is on (default
off); the account bodies are passed through as Kite returned them and never logged. Nothing here orders anything.
T-3497: every route here needs the service token (X-MarketMind-Service-Token), also on GET."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Query

import shared.session
from market_data import kite_switches
from shared.contracts.gateway_reads import ACCOUNT_PATHS
from shared.contracts.kite_session import account_of
from shared.observability.service_token import require_service_token


# T-3497 (review 13 Nov 2026): the account bodies and the permission probe answered any container on the backend network
# (ai included) and the dev web on the market mirror; they now need the machine's service token, also on GET
TOKEN = [Depends(require_service_token())]
# T-3418: the account reads the owner can switch off (core/config/kite_api_catalogue.yaml rows with switch: true)
SWITCHED = frozenset({"auctions", "alerts"})
ALERT_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def probes(today: date) -> list[tuple[str, str, dict | None]]:
    """The user-run Kite permission probe (Settings, Kite diagnostics): (name, Kite path, query) per endpoint class, the
    same five the Server probed directly. The day-candle probe asks the 30 days before ``today`` (the IST day)."""
    since, until = (today - timedelta(days=30)).isoformat(), (today - timedelta(days=1)).isoformat()
    return [("profile", "/user/profile", None), ("margins", "/user/margins", None),
            ("quoteLtp", "/quote/ltp", {"i": "NSE:SBIN"}), ("quote", "/quote", {"i": "NSE:SBIN"}),
            ("historical", "/instruments/historical/779521/day",
             {"from": f"{since} 00:00:00", "to": f"{until} 23:59:59"})]


def install(app: FastAPI, data) -> None:
    @app.get("/api/account/{name}", dependencies=TOKEN)
    async def account_read(name: str, account: str | None = Query(default=None, max_length=16)):
        """T-3396: ``account`` (a registered Kite account id) reads that account's own book on its own key and budget
        (holdings and auctions per account); without it the read goes on the book's key, as before."""
        path = ACCOUNT_PATHS.get(name)
        if path is None:
            raise HTTPException(status_code=404, detail="unknown account read")
        if account is not None and account_of(account) is None:
            raise HTTPException(status_code=404, detail="unknown Kite account")
        if name in SWITCHED and await kite_switches.off(name):   # T-3418: the owner switched this read off
            return kite_switches.switched_off_answer()
        # a KiteError is the app's 503 / 502 answer with its status
        body = await (data.kite._get(path) if account is None else data.kite._get(path, account=account))
        return {"provider": "KITE", "read": name, "data": body,
                "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    @app.get("/api/account/alerts/{uuid}/history", dependencies=TOKEN)
    async def alert_history(uuid: str, account: str | None = Query(default=None, max_length=16)):
        """T-3393: Kite GET /alerts/{uuid}/history (the trigger history of one of the owner's Kite alerts), read only.
        T-3849: ``account`` = an alert of that registered account, read on its own key."""
        if not ALERT_UUID.fullmatch(uuid):
            raise HTTPException(status_code=422, detail="not a Kite alert id")
        if account is not None and account_of(account) is None:
            raise HTTPException(status_code=404, detail="unknown Kite account")
        if await kite_switches.off("alerts"):   # T-3418: switched with the alerts read
            return kite_switches.switched_off_answer()
        path = f"/alerts/{uuid}/history"
        body = await (data.kite._get(path) if account is None else data.kite._get(path, account=account))
        return {"provider": "KITE", "read": "alert_history", "data": body,
                "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    @app.get("/api/diagnostics/kite", dependencies=TOKEN)
    async def diagnostics():
        today = datetime.now(shared.session.IST).date()
        return {"provider": "KITE", "checks": [{"name": name, **await data.kite.probe(path, params)}
                                               for name, path, params in probes(today)]}
