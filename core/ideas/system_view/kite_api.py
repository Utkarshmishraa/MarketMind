"""T-3418 (owner 12 Nov 2026 22:40): the owner's Kite API list (System > Kite and accounts): every Kite Connect v3 API
as used / helpful / future / never, where MarketMind uses it, its rate class and source, the on / off switch of each
switchable read-only reader and its one-call Test. Owner only, twice: the front door (front-door-routes.json
private.refused; a tester or viewer gets 403) and here the marks only the web server sets (the owner-read mark on the
GET, the owner's write mark on the POST).

    GET  /api/ideas/system/kite-api              the list (core/config/kite_api_catalogue.yaml), counts and switches
    POST /api/ideas/system/kite-api/test/{id}    one read-only call through the existing reader (market-data
                                                 GET /api/kite/test/{id}): status, time taken, a short summary

The switches themselves are ideas.runtime_switches ``kite.<id>`` (POST /api/ideas/ui-prefs/switches/kite.<id>, owner
only, recorded with who, when and the value replaced). A ``future`` row (an order, GTT, alert or position change) shows
the catalogue's future line (T-3967: it says first that the call is not used) and has no switch, no test and no code path. An API the app depends on (``always_on``:
login, profile, margins, holdings, positions, order and trade reads, GTT list, quotes, instruments, history, the live
stream, the margin calculation) shows "Always on — the app needs it" and never a switch (owner 12 Nov 23:20). Each row
carries its documentation (owner 23:15): what it does, its inputs, the fields it returns, its rate limit, the official
docs page with its retrieved date and how MarketMind uses it. Nothing here places, modifies or cancels an
order."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, HTTPException, Request

from ideas import ask_contract, runtime_switches
from ideas.loopback_url import caller_headers, service_client, within
from shared.contracts import kite_api_catalogue, market_data_client
from shared.observability.service_token import from_this_pc, service_headers

ROUTE = "/api/ideas/system/kite-api"
OWNER_ONLY = "Only the owner's own browser can see the Kite API list."
STATUS_WORDS = {"used": "Used", "helpful": "Helpful, not used", "future": "Locked", "never": "Never"}
TEST_TIMEOUT_S = 30.0   # one Kite read behind the limiter's queue (technical bound)


def view(cfg: dict, switches: dict) -> dict:
    """The card's body: groups of rows in the catalogue's order, counts per status and the switch of each row."""
    rows_by_group: dict[str, list] = {g["id"]: [] for g in cfg.get("groups") or []}
    sources = {g["id"]: g.get("source") for g in cfg.get("groups") or []}
    limits = cfg.get("rate_limits") or {}
    counts = {s: 0 for s in kite_api_catalogue.STATUSES}
    for row in cfg.get("endpoints") or []:
        status = row["status"]
        counts[status] += 1
        always_on = bool(row.get("always_on"))   # owner 23:20: an API the app needs never gets a switch
        switch_id = None if always_on else row.get("switch_of") or (row["id"] if row.get("switch") else None)
        sw = switches.get(kite_api_catalogue.SWITCH_PREFIX + switch_id) if switch_id else None
        rows_by_group[row["group"]].append({
            "id": row["id"], "method": row.get("method"), "path": row.get("path") or "", "rate": row.get("rate"),
            "status": status, "status_word": STATUS_WORDS[status], "returns": row.get("returns") or "",
            "note": cfg.get("future_line") if status == "future" else (row.get("note") or ""),
            "where": list(row.get("where") or []),
            "always_on": always_on, "always_on_line": cfg.get("always_on_line") if always_on else "",
            # owner 23:15: each row's documentation, kept beside its switch and Test (Kite Connect v3 docs)
            "doc": {"does": row.get("returns") or "", "inputs": row.get("inputs") or "", "fields": row.get("fields") or "",
                    "rate_limit": limits.get(row.get("rate")) or "", "rate_source": limits.get("source"),
                    "url": sources.get(row["group"]), "retrieved": cfg.get("retrieved"),
                    "use": "; ".join(x for x in (row.get("note") or "", ", ".join(row.get("where") or [])) if x)
                    or ("Not used" if status != "used" else "")},
            "switch": None if status == "future" or not sw else {
                "name": kite_api_catalogue.SWITCH_PREFIX + switch_id, "on": sw.get("value") is not False,
                "own": switch_id == row["id"], "set_at": sw.get("set_at"), "set_by": sw.get("set_by"),
                "previous": sw.get("previous")},
            "test": bool(row.get("test")) and status != "future",
        })
    groups = [{**g, "rows": rows_by_group[g["id"]]} for g in cfg.get("groups") or []]
    return {"groups": groups, "counts": counts, "total": sum(counts.values()), "docs": cfg.get("docs"),
            "retrieved": cfg.get("retrieved"), "future_line": cfg.get("future_line")}


async def run_test_call(row_id: str, transport=None) -> dict:
    """One test read through market-data (status, ms, summary); a fixed status when market-data cannot answer."""
    url = f"{market_data_client.base_url()}/api/kite/test/{row_id}"
    try:
        async with service_client(TEST_TIMEOUT_S, transport=transport) as client:
            headers = {**service_headers(), **caller_headers("ideas-kite-api-test")}   # T-3511: the token, server-side
            response = await within(client.get(url, headers=headers), TEST_TIMEOUT_S)
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
        body = None
    if not isinstance(body, dict) or not {"status", "ms", "summary"} <= set(body):
        return {"row_id": row_id, "status": "UNREACHABLE", "ms": None, "summary": "market-data did not answer"}
    return {k: body.get(k) for k in ("row_id", "status", "ms", "summary", "tested_at")}


def build_router(transport=None) -> APIRouter:
    router = APIRouter()

    @router.get(ROUTE)
    async def kite_api(request: Request):
        """The owner's Kite API list (owner only)."""
        if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, OWNER_ONLY)
        await runtime_switches.refresh()
        cfg = await asyncio.to_thread(kite_api_catalogue.load)
        return view(cfg, await asyncio.to_thread(runtime_switches.view))

    @router.post(ROUTE + "/test/{row_id}")
    async def kite_api_test(row_id: str, request: Request):
        """One read-only test call of a switchable reader (owner only). No order."""
        if not from_this_pc(request.headers):
            raise HTTPException(403, OWNER_ONLY)
        if row_id not in await asyncio.to_thread(kite_api_catalogue.testable_ids):
            raise HTTPException(404, "no test for this Kite API")
        return await run_test_call(row_id, transport)

    return router
