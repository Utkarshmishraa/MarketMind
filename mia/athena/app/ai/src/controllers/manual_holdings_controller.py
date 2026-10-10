"""T-503: manual holdings API (server-side store replacing the browser's localStorage list).

GET  /zerodha/holdings/manual          stored rows; SQLite only, never a Kite/MCP call. A LAN/phone request (marked by
                                       client/scripts/lan-gateway.mjs with x-mia-lan-gateway) gets quantity and %
                                       fields only, no rupee values (D-31).
PUT  /zerodha/holdings/manual          replace the whole list (the page saves the full list on every edit). PC only.
POST /zerodha/holdings/manual/import   one-time, idempotent migration of the browser's localStorage rows. PC only.

Writes are refused over the LAN: the phone only ever holds the rupee-free view, so a write from it would erase the
rupee fields, and the LAN gateway is read-only by default anyway.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from src.services import manual_holdings_store as store

router = APIRouter()

LAN_GATEWAY_HEADER = "x-mia-lan-gateway"
_NO_STORE = {"Cache-Control": "no-store"}


def _is_lan(request: Request) -> bool:
    return request.headers.get(LAN_GATEWAY_HEADER) is not None


def _refuse_lan() -> JSONResponse:
    return JSONResponse({"detail": "LAN_ACCESS_REFUSED"}, status_code=403, headers=_NO_STORE)


async def _rows_from(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return None
    return body.get("rows") if isinstance(body, dict) else None


@router.get("/zerodha/holdings/manual")
def manual_holdings(request: Request) -> JSONResponse:
    payload = store.read_rows()
    payload = store.lan_view(payload) if _is_lan(request) else {**payload, "rupees": True}
    return JSONResponse(payload, headers=_NO_STORE)


@router.put("/zerodha/holdings/manual")
async def replace_manual_holdings(request: Request) -> JSONResponse:
    if _is_lan(request):
        return _refuse_lan()
    try:
        payload = store.replace_rows(await _rows_from(request))
    except store.ManualHoldingsError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers=_NO_STORE)
    return JSONResponse({**payload, "rupees": True}, headers=_NO_STORE)


@router.post("/zerodha/holdings/manual/import")
async def import_manual_holdings(request: Request) -> JSONResponse:
    if _is_lan(request):
        return _refuse_lan()
    try:
        payload = store.import_rows(await _rows_from(request))
    except store.ManualHoldingsError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers=_NO_STORE)
    return JSONResponse({**payload, "rupees": True}, headers=_NO_STORE)
