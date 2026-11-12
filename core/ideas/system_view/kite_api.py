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
the catalogue's future line and has no switch, no test and no code path. Nothing here places, modifies or cancels an
order."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter, HTTPException, Request

from ideas import ask_contract, runtime_switches
from shared.contracts import kite_api_catalogue, market_data_client
from shared.observability.service_token import from_this_pc

ROUTE = "/api/ideas/system/kite-api"
OWNER_ONLY = "Only the owner's own browser can see the Kite API list."
STATUS_WORDS = {"used": "Used", "helpful": "Helpful, not used", "future": "Future", "never": "Never"}
TEST_TIMEOUT_S = 30.0   # one Kite read behind the limiter's queue (technical bound)


def view(cfg: dict, switches: dict) -> dict:
    """The card's body: groups of rows in the catalogue's order, counts per status and the switch of each row."""
    rows_by_group: dict[str, list] = {g["id"]: [] for g in cfg.get("groups") or []}
    counts = {s: 0 for s in kite_api_catalogue.STATUSES}
    for row in cfg.get("endpoints") or []:
        status = row["status"]
        counts[status] += 1
        switch_id = row.get("switch_of") or (row["id"] if row.get("switch") else None)
        sw = switches.get(kite_api_catalogue.SWITCH_PREFIX + switch_id) if switch_id else None
        rows_by_group[row["group"]].append({
            "id": row["id"], "method": row.get("method"), "path": row.get("path") or "", "rate": row.get("rate"),
            "status": status, "status_word": STATUS_WORDS[status], "returns": row.get("returns") or "",
            "note": cfg.get("future_line") if status == "future" else (row.get("note") or ""),
            "where": list(row.get("where") or []),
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
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(TEST_TIMEOUT_S, connect=2.0)) as client:
            response = await client.get(url, headers={"X-MarketMind-Caller": "ideas-kite-api-test"})
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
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
