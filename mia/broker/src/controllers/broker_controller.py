from __future__ import annotations

import httpx
from datetime import date
from datetime import timedelta as _td
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from src.dto.broker_dto import BrokerAccountCreateDTO

router = APIRouter()

@router.get('/broker/kite/dashboard/indices')
def dashboard_indices():
    """T-965: the index CATALOGUE (which NSE indices exist and which have a verified member list), returned as
    dashboard_market.catalogue builds it from Insight's instrument master. Not index levels: those come only from
    Insight's index-levels route, read through the Orchestrator's relay of it (verdict + age). The server serves
    no index-level route (guard: tests/test_t965_index_data_owner.py)."""
    from src.services.market_data.dashboard_market import catalogue
    try: return catalogue()
    except Exception as error: raise HTTPException(503, 'Index catalogue unavailable; check broker connection') from error


@router.get('/broker/kite/dashboard/members')
def dashboard_members(symbol: str = Query(min_length=1,max_length=80)):
    from src.services.market_data.dashboard_market import MembersUnavailable, members
    try: return members(symbol)
    except MembersUnavailable as error: raise HTTPException(503, f'Index members unavailable: {error}') from error
    except Exception as error: raise HTTPException(503, 'Index members unavailable from source') from error


@router.get('/broker/kite/dashboard/quotes')
def dashboard_quotes(symbols: list[str] = Query()):
    from src.services.market_data.dashboard_market import quotes
    try: return quotes(symbols)
    except ValueError as error:
        if str(error)=='Invalid quote selection': raise HTTPException(422, 'Invalid quote selection: use NSE:SYMBOL, at most 50') from error  # FT-34
        raise HTTPException(503, 'Quotes unavailable; check broker connection') from error
    except Exception as error: raise HTTPException(503, 'Quotes unavailable; check broker connection') from error

@router.get('/broker/kite/trade-journal')
def trade_journal(session_date: date | None = None):
    # T-1770 (review MM-04): a read serves the stored fills (with captured_at); it never calls Kite or writes
    from src.services.trade_journal import stored
    result = stored(session_date=session_date.isoformat() if session_date else None)
    result.pop('_account', None)
    return result


@router.post('/broker/kite/trade-journal/capture')
def trade_journal_capture(session_date: date | None = None):
    """T-1770: the explicit capture (Kite /trades + order book -> broker_fills); the trade_journal loop runs it too."""
    from src.services.trade_journal import capture
    result = capture(session_date=session_date.isoformat() if session_date else None)
    result.pop('_account', None)
    return result


from pydantic import BaseModel, Field

class TradeReview(BaseModel):
    session_date: date | None = None
    system_decision_id: str = Field(default='', max_length=120)
    liquid_observation: str = Field(default='', max_length=1000)
    lesson: str = Field(default='', max_length=1000)


@router.post('/broker/kite/trade-journal/{trade_id}/review')
def trade_review(trade_id: str, body: TradeReview):
    from src.services.trade_journal import save_note
    try:
        note=body.model_dump(exclude={'session_date'})
        save_note(trade_id, note, body.session_date.isoformat() if body.session_date else None)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {'status':'SAVED'}


def _facade():
    from src.controllers import news_controller

    return news_controller


def _is_stale_request_token_message(message: str) -> bool:
    msg = str(message or "").lower()
    return ("token is invalid or has expired" in msg) or ("request token is invalid or has expired" in msg)


def _live_machine_only() -> None:
    """T-490: save key/secret, open Kite login and the token exchange run only on the live machine (CLAUDE.md "No
    Kite on the dev machine": Kite allows one session per API key, so a dev login logs the live machine out).
    Unknown role fails closed. Disconnect and status stay available everywhere."""
    from src.services.machine_role import kite_login_refusal

    reason = kite_login_refusal()
    if reason:
        raise HTTPException(status_code=403, detail=reason)


_LIVE_ONLY = [Depends(_live_machine_only)]


@router.get("/broker/accounts")
def broker_list() -> list[dict]:
    return _facade().broker_config_service.list_accounts()


@router.post("/broker/accounts")
def broker_add(payload: BrokerAccountCreateDTO) -> dict:
    try:
        return _facade().broker_config_service.add_account(payload.nickname, payload.broker, payload.mcpServer)
    except ValueError as exc:
        raise HTTPException(status_code=422 if "mcpServer" in str(exc) else 400, detail=str(exc)) from exc


@router.put("/broker/accounts/{account_id}/activate")
def broker_activate(account_id: str) -> dict:
    result = _facade().broker_config_service.set_active(account_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return result


@router.patch("/broker/accounts/{account_id}")
def broker_update(account_id: str, payload: dict) -> dict:
    try:
        result = _facade().broker_config_service.update_account(account_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return result


@router.delete("/broker/accounts/{account_id}")
def broker_remove(account_id: str) -> dict:
    if not _facade().broker_config_service.remove_account(account_id):
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return {"removed": account_id}


@router.get("/broker/active")
def broker_active() -> dict:
    facade = _facade()
    acc = facade.broker_config_service.get_active_account()
    return acc or {
        "id": None,
        "nickname": "No account connected",
        "broker": "zerodha",
        "mcpServer": "kite-mcp-server",
        "active": False,
        "addedAt": "",
    }


@router.get("/broker/kite/status")
def kite_status() -> dict:
    return _facade().kite_auth_service.get_status()


@router.post("/broker/kite/credentials", dependencies=_LIVE_ONLY)
def kite_save_credentials(payload: dict) -> dict:
    """T-083: store the Kite app key + secret server-side before the OAuth redirect (never echoed)."""
    try:
        return _facade().kite_auth_service.save_app_credentials(
            str(payload.get("api_key", "")), str(payload.get("api_secret", ""))
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/broker/kite/login", dependencies=_LIVE_ONLY)
def kite_login() -> RedirectResponse:
    """T-147: redirect the user-navigated browser to Kite login; the key never appears in a JSON body."""
    url = _facade().kite_auth_service.saved_login_url()
    if not url:
        raise HTTPException(status_code=409, detail="No saved Kite API key. Enter the API key and secret in Settings first.")
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/broker/kite/connect", dependencies=_LIVE_ONLY)
def kite_connect(payload: dict) -> dict:
    facade = _facade()
    api_key = str(payload.get("api_key", "")).strip()
    api_secret = str(payload.get("api_secret", "")).strip()
    request_token = str(payload.get("request_token", "")).strip()
    if not all([api_key, api_secret, request_token]):
        raise HTTPException(status_code=400, detail="api_key, api_secret and request_token are all required.")
    try:
        return facade.kite_auth_service.exchange_request_token(api_key, api_secret, request_token)
    except ValueError as exc:
        if _is_stale_request_token_message(str(exc)) and facade.kite_auth_service.get_status().get("connected"):
            status = facade.kite_auth_service.get_status()
            return {
                "connected": True,
                "already_connected": True,
                "user_id": "",
                "user_name": "",
                "apiKeyHint": status.get("apiKeyHint", ""),
                "message": "Kite is already connected; this request token was likely consumed earlier.",
            }
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/broker/kite/complete", dependencies=_LIVE_ONLY)
def kite_complete(payload: dict) -> dict:
    facade = _facade()
    request_token = str(payload.get("request_token", "")).strip()
    if not request_token:
        raise HTTPException(status_code=400, detail="request_token is required.")
    try:
        return facade.kite_auth_service.exchange_request_token_with_saved_secret(request_token)
    except ValueError as exc:
        if _is_stale_request_token_message(str(exc)) and facade.kite_auth_service.get_status().get("connected"):
            status = facade.kite_auth_service.get_status()
            return {
                "connected": True,
                "already_connected": True,
                "user_id": "",
                "user_name": "",
                "apiKeyHint": status.get("apiKeyHint", ""),
                "message": "Kite is already connected; this request token was likely consumed earlier.",
            }
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/broker/kite/disconnect")
def kite_disconnect() -> dict:
    _facade().kite_auth_service.disconnect()
    return {"disconnected": True}


@router.get("/broker/kite/diagnostics")
def kite_diagnostics() -> dict:
    facade = _facade()
    api_key = (
        facade.kite_auth_service._read_env("ZERODHA_API_KEY")
        or facade.kite_auth_service._read_env("KITE_API_KEY")
    ).strip()
    access_token = (
        facade.kite_auth_service._read_env("ZERODHA_ACCESS_TOKEN")
        or facade.kite_auth_service._read_env("KITE_ACCESS_TOKEN")
    ).strip()
    if not api_key or not access_token:
        return {
            "connected": False,
            "checks": [],
            "permissionIssueDetected": False,
            "message": "Kite API key/access token not configured.",
        }

    from shared.contracts import gateway_reads
    from src.services.market_state_service import ist_today
    if gateway_reads.on():   # T-1554: market-data runs the probe through its queues (default off until proven live)
        from src.services import insight_data_client as gw
        try:
            checks = gw.kite_diagnostics()
        except gw.GatewayReadError as exc:
            checks = [{"name": "gateway", "ok": False, "httpStatus": None, "errorType": exc.status, "message": str(exc)}]
    else:   # the direct probe, deleted once the gateway probe is proven live (T-1554)
        headers = {"Authorization": f"token {api_key}:{access_token}", "X-Kite-Version": "3"}
        _today = ist_today()   # the IST day (containers run on UTC)
        _hist_from = (_today - _td(days=30)).isoformat()
        _hist_to = (_today - _td(days=1)).isoformat()
        probes = [
            ("profile", "https://api.kite.trade/user/profile"),
            ("margins", "https://api.kite.trade/user/margins"),
            ("quoteLtp", "https://api.kite.trade/quote/ltp?i=NSE:SBIN"),
            ("quote", "https://api.kite.trade/quote?i=NSE:SBIN"),
            (
                "historical",
                f"https://api.kite.trade/instruments/historical/779521/day"
                f"?from={_hist_from}%2000:00:00&to={_hist_to}%2023:59:59",
            ),
        ]
        checks = []
        for name, url in probes:
            row = {"name": name, "ok": False, "httpStatus": None, "errorType": "", "message": ""}
            try:
                resp = httpx.get(url, headers=headers, timeout=8)
                row["httpStatus"] = int(resp.status_code)
                payload = resp.json() if resp.text else {}
                if resp.status_code == 200 and payload.get("status") == "success":
                    row["ok"] = True
                else:
                    row["errorType"] = str(payload.get("error_type", ""))
                    row["message"] = str(payload.get("message", ""))
            except Exception as exc:
                row["message"] = str(exc)
            checks.append(row)

    permission_issue = False
    scope_permission_issue = False
    token_issue = False
    for row in checks:
        if row.get("httpStatus") == 403:
            msg = str(row.get("message", ""))
            if "Insufficient permission" in msg:
                scope_permission_issue = True
                permission_issue = True
            if "token" in msg.lower() or "expired" in msg.lower() or not msg:
                token_issue = True
                permission_issue = True

    return {
        "connected": True,
        "apiKeyHint": facade.kite_auth_service.api_key_hint(api_key),
        "checks": checks,
        "permissionIssueDetected": permission_issue,
        "scopePermissionIssueDetected": scope_permission_issue,
        "tokenIssueDetected": token_issue,
        "message": (
            "Kite permissions issue detected (403 Insufficient permission). "
            "Enable Market Quotes + Historical Data access for this app in Kite developer settings, "
            "then reconnect."
            if scope_permission_issue
            else
            "Kite auth issue detected (403). Your access token may have expired — "
            "please reconnect via Settings. Kite tokens expire daily at midnight IST."
            if token_issue
            else
            "Kite API returned 403 on one or more probes. Verify app permissions in Kite developer settings and reconnect."
            if permission_issue
            else "Diagnostics completed."
        ),
    }


# ── Personal trades (source PERSONAL): the user's own positions and fills, read-only ────────────────────────────

def _personal_error(error: Exception) -> HTTPException:
    """T-1883: a Kite-login answer (session not valid, Kite not configured) is an expected state, tagged so the
    Operations 5xx figures count it as unavailable, not as a server fault; any other failure stays a plain 503."""
    from shared.contracts.kite_session import kite_login_headers
    from src.services import broker_positions as bp
    if isinstance(error, bp.KiteSessionInvalid):
        return HTTPException(503, bp.SESSION_INVALID, headers=kite_login_headers())
    if isinstance(error, bp.KiteUnconfigured):
        return HTTPException(503, "Kite is not configured on this machine", headers=kite_login_headers())
    return HTTPException(503, f"Broker positions unavailable ({error})")


@router.get('/broker/kite/positions')
def personal_positions():
    """Normalised open (net) and today's day positions; GET /portfolio/positions only."""
    from src.services import broker_positions as bp
    try:
        return bp.positions()
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/broker/kite/gtts')
def personal_gtts():
    """Read-only broker exit-trigger evidence; never create or change GTTs."""
    from src.services import broker_positions as bp
    try:
        return bp.gtts()
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/broker/kite/orders')
def personal_orders():
    """T-977: the day's order book, normalised (GET /orders only). Read by the Trade Tracker, never placed/changed."""
    from src.services import broker_positions as bp
    try:
        return bp.orders()
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/broker/kite/orders/history')
def personal_order_history(order_id: str = Query(min_length=1, max_length=32)):
    """T-977: one order's state changes, normalised (GET /orders/:order_id only). The id is a query parameter, not a
    path segment, so the request log (shared.observability RequestTelemetry records the path) never carries it."""
    from src.services import broker_positions as bp
    try:
        return bp.order_history(order_id)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/broker/kite/margins')
def kite_margins():
    """T-400.1: opening_balance, live_balance, collateral from GET /user/margins/equity; nothing else (M6).
    The application is reached through loopback or the authenticated private Tailscale Serve endpoint."""
    from fastapi.responses import JSONResponse
    from shared.contracts.kite_session import kite_login_headers
    from src.services import margins_service as ms
    no_store = {'Cache-Control': 'no-store'}
    try:
        return JSONResponse(ms.margins(), headers=no_store)
    except ms.MarginsError as error:
        # T-1883: a Kite-login answer is tagged unavailable (live 25 Oct: 63 of 485 server answers counted as 5xx)
        login = kite_login_headers() if error.code in (ms.SESSION_INVALID, ms.UNCONFIGURED) else {}
        return JSONResponse({'detail': error.code}, status_code=503, headers={**no_store, **login})


@router.get('/broker/kite/order-margin')
def kite_order_margin(exchange: str = Query(min_length=2, max_length=4),
                      tradingsymbol: str = Query(min_length=1, max_length=64),
                      side: str = Query(min_length=3, max_length=4), quantity: int = Query(gt=0, le=1_000_000),
                      product: str = Query(min_length=3, max_length=4), price: float | None = Query(default=None)):
    """T-2509 (owner 31 Oct 2026): the margin one order of a contract needs, from Kite's margin CALCULATION
    (order_margin_service.KITE_CALCULATION, the one approved calculation; no order is placed, modified or cancelled).
    total, span, exposure, option_premium, fetched_at, source; 503 with a fixed code when Kite cannot answer."""
    from fastapi.responses import JSONResponse
    from shared.contracts.kite_session import kite_login_headers
    from src.services import order_margin_service as oms
    no_store = {'Cache-Control': 'no-store'}
    try:
        order = oms.order_of(exchange, tradingsymbol, side, quantity, product, price)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    try:
        return JSONResponse(oms.order_margin(order), headers=no_store)
    except oms.OrderMarginError as error:
        login = kite_login_headers() if error.code in (oms.SESSION_INVALID, oms.UNCONFIGURED) else {}
        return JSONResponse({'detail': error.code}, status_code=503, headers={**no_store, **login})


@router.get('/broker/kite/trades/history')
def personal_trade_history(from_: date = Query(alias='from'), to: date = Query()):
    """Stored fills (daily capture + Console imports) with same-day FIFO closed pairs."""
    from src.services import broker_positions as bp
    try:
        account = bp.resolve_account()
        return bp.history(from_, to, account)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


from fastapi import File, UploadFile


@router.post('/broker/kite/tradebook/import')
async def personal_tradebook_import(file: UploadFile = File(...)):
    """Zerodha Console tradebook CSV -> broker_fills (dedup by trade_id). Cross-site guard applies (POST)."""
    import asyncio
    from src.services import broker_positions as bp
    limit = int(bp._env_float('TRADEBOOK_IMPORT_MAX_BYTES', 5 * 1024 * 1024))
    content = await file.read(limit + 1)
    try:
        account = await asyncio.to_thread(bp.resolve_account)
        return await asyncio.to_thread(bp.import_tradebook, content, account)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error
