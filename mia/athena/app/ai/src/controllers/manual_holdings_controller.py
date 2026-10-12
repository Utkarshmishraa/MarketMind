"""T-503: manual holdings API (server-side store replacing the browser's localStorage list).

GET  /zerodha/holdings/manual          stored rows; SQLite only, never a Kite/MCP call.
PUT  /zerodha/holdings/manual          replace the whole list (the page saves the full list on every edit). PC only.
POST /zerodha/holdings/manual/import   one-time, idempotent migration of the browser's localStorage rows. PC only.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from src.services import manual_holdings_store as store

router = APIRouter()

_NO_STORE = {"Cache-Control": "no-store"}


async def _rows_from(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return None
    return body.get("rows") if isinstance(body, dict) else None


@router.get("/zerodha/holdings/manual")
def manual_holdings() -> JSONResponse:
    payload = store.read_rows()
    return JSONResponse({**payload, "rupees": True}, headers=_NO_STORE)


@router.put("/zerodha/holdings/manual")
async def replace_manual_holdings(request: Request) -> JSONResponse:
    try:
        payload = store.replace_rows(await _rows_from(request))
    except store.ManualHoldingsError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers=_NO_STORE)
    return JSONResponse({**payload, "rupees": True}, headers=_NO_STORE)


@router.post("/zerodha/holdings/manual/import")
async def import_manual_holdings(request: Request) -> JSONResponse:
    try:
        payload = store.import_rows(await _rows_from(request))
    except store.ManualHoldingsError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers=_NO_STORE)
    return JSONResponse({**payload, "rupees": True}, headers=_NO_STORE)
