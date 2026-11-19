from __future__ import annotations

import httpx
from datetime import date
from datetime import timedelta as _td
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from src.dto.broker_dto import BrokerAccountCreateDTO

router = APIRouter()


def _kite_account(account: str | None) -> str | None:
    """T-3313: a ``?account=`` / body ``account`` of a registered second Kite account (kite_limits.yaml accounts), or
    None for the primary account (every route answers for it exactly as before). An unknown id is a 404."""
    from src.services import kite_auth_service
    if not account or account == kite_auth_service.PRIMARY_ACCOUNT:
        return None
    try:
        return kite_auth_service.known_account(account)
    except kite_auth_service.UnknownAccount as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

def _one_kite_account(choice: str | None) -> str | None:
    """T-3854: the ONE Kite account a fills read or a Console import is for: the page's choice (a, b or a registered
    id; none: the main book's, kite_session.account_scope), as ``_kite_account`` names it (None = the primary account).
    Both, or anything else, is a 422: a fill belongs to one account."""
    from shared.contracts import kite_session
    try:
        ids = kite_session.account_scope(choice)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if len(ids) != 1:
        raise HTTPException(422, "pick one Kite account: a fill belongs to one account")
    return _kite_account(ids[0])


@router.get('/kite/dashboard/indices')
def dashboard_indices():
    """T-965: the index CATALOGUE (which NSE indices exist and which have a verified member list), returned as
    dashboard_market.catalogue builds it from Insight's instrument master. Not index levels: those come only from
    Insight's index-levels route, read through the Orchestrator's relay of it (verdict + age). The server serves
    no index-level route (guard: tests/test_t965_index_data_owner.py)."""
    from src.services.market_data.dashboard_market import catalogue
    try: return catalogue()
    except Exception as error: raise HTTPException(503, 'Index catalogue unavailable; check broker connection') from error


@router.get('/kite/dashboard/members')
def dashboard_members(symbol: str = Query(min_length=1,max_length=80)):
    from src.services.market_data.dashboard_market import MembersUnavailable, members
    try: return members(symbol)
    except MembersUnavailable as error: raise HTTPException(503, f'Index members unavailable: {error}') from error
    except Exception as error: raise HTTPException(503, 'Index members unavailable from source') from error


@router.get('/kite/dashboard/universe')
def dashboard_universe(symbol: str = Query(min_length=1,max_length=80)):
    """T-3268: the member list and every member's quote in one read (the Dashboard waited for members, then quotes)."""
    from src.services.market_data.dashboard_market import MembersUnavailable
    from src.services.market_data.dashboard_universe import universe
    try: return universe(symbol)
    except MembersUnavailable as error: raise HTTPException(503, f'Index members unavailable: {error}') from error
    except Exception as error: raise HTTPException(503, 'Index members unavailable from source') from error


@router.get('/kite/trade-journal')
def trade_journal(session_date: date | None = None, account: str | None = Query(default=None, max_length=16)):
    # T-1770 (review MM-04): a read serves the stored fills (with captured_at); it never calls Kite or writes
    from src.services.trade_journal import stored
    which = _kite_account(account)
    if which is None:
        result = stored(session_date=session_date.isoformat() if session_date else None)
    else:   # T-3313: that account's own stored fills
        result = stored(session_date=session_date.isoformat() if session_date else None, account=which)
        result['account'] = which
    result.pop('_account', None)
    return result


@router.post('/kite/trade-journal/capture')
def trade_journal_capture(session_date: date | None = None):
    """T-1770: the explicit capture (Kite /trades + order book -> broker_fills); the trade_journal loop runs it too."""
    from src.services.trade_journal import capture
    result = capture(session_date=session_date.isoformat() if session_date else None)
    result.pop('_account', None)
    return result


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
    from src.services.kite_login import kite_login_refusal

    reason = kite_login_refusal()
    if reason:
        raise HTTPException(status_code=403, detail=reason)


_LIVE_ONLY = [Depends(_live_machine_only)]


@router.get("/accounts")
def broker_list() -> list[dict]:
    return _facade().broker_config_service.list_accounts()


@router.post("/accounts")
def broker_add(payload: BrokerAccountCreateDTO) -> dict:
    try:
        return _facade().broker_config_service.add_account(payload.nickname, payload.broker, payload.mcpServer)
    except ValueError as exc:
        raise HTTPException(status_code=422 if "mcpServer" in str(exc) else 400, detail=str(exc)) from exc


@router.put("/accounts/{account_id}/activate")
def broker_activate(account_id: str) -> dict:
    result = _facade().broker_config_service.set_active(account_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return result


@router.patch("/accounts/{account_id}")
def broker_update(account_id: str, payload: dict) -> dict:
    try:
        result = _facade().broker_config_service.update_account(account_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return result


@router.delete("/accounts/{account_id}")
def broker_remove(account_id: str) -> dict:
    if not _facade().broker_config_service.remove_account(account_id):
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return {"removed": account_id}


@router.get("/active")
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


@router.get("/kite/status")
def kite_status(account: str | None = Query(default=None, max_length=16)) -> dict:
    which = _kite_account(account)
    service = _facade().kite_auth_service
    return service.get_status() if which is None else service.get_status(which)


@router.get('/kite/accounts')
def kite_accounts() -> dict:
    """T-3313: every registered Kite account's login state (id, label, connected); never a key, secret or token."""
    rows = _facade().kite_auth_service.accounts_status()
    return {"accounts": rows, "multiple": len(rows) > 1}


@router.post("/kite/credentials", dependencies=_LIVE_ONLY)
def kite_save_credentials(payload: dict, request: Request) -> dict:
    """T-083: store the Kite app key + secret server-side before the OAuth redirect (never echoed). Committee review
    13 Nov 2026 (security P1): only the owner's save counts - the web server's owner mark (T-1768 ``from_this_pc``, set
    by the credentials route only after its owner check) is required beside the service token."""
    from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc
    if not from_this_pc(request.headers):
        raise HTTPException(status_code=403, detail=VIEW_ONLY_REFUSAL)
    which = _kite_account(str(payload.get("account") or "") or None)
    service = _facade().kite_auth_service
    try:
        if which is None:
            return service.save_app_credentials(str(payload.get("api_key", "")), str(payload.get("api_secret", "")))
        return service.save_app_credentials(str(payload.get("api_key", "")), str(payload.get("api_secret", "")),
                                            account=which)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/kite/login", dependencies=_LIVE_ONLY)
def kite_login(account: str | None = Query(default=None, max_length=16)) -> RedirectResponse:
    """T-147: redirect the user-navigated browser to Kite login; the key never appears in a JSON body. T-3313:
    ``?account=`` logs in that account's own app (its id comes back to the callback in redirect_params)."""
    which = _kite_account(account)
    service = _facade().kite_auth_service
    url = service.saved_login_url() if which is None else service.saved_login_url(which)
    if not url:
        raise HTTPException(status_code=409, detail="No saved Kite API key. Enter the API key and secret in Settings first.")
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/kite/connect", dependencies=_LIVE_ONLY)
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


@router.post("/kite/complete", dependencies=_LIVE_ONLY)
def kite_complete(payload: dict) -> dict:
    facade = _facade()
    request_token = str(payload.get("request_token", "")).strip()
    if not request_token:
        raise HTTPException(status_code=400, detail="request_token is required.")
    which = _kite_account(str(payload.get("account") or "") or None)   # T-3313: the account the callback names
    if which is not None:
        try:
            return facade.kite_auth_service.exchange_request_token_with_saved_secret(request_token, account=which)
        except ValueError as exc:
            if _is_stale_request_token_message(str(exc)) and facade.kite_auth_service.get_status(which).get("connected"):
                return {"connected": True, "already_connected": True, "user_id": "", "user_name": "",
                        "account": which, "message": "Kite is already connected; this request token was likely "
                                                     "consumed earlier."}
            raise HTTPException(status_code=422, detail=str(exc)) from exc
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


@router.post("/kite/disconnect")
def kite_disconnect(account: str | None = Query(default=None, max_length=16)) -> dict:
    which = _kite_account(account)
    if which is None:
        _facade().kite_auth_service.disconnect()
        return {"disconnected": True}
    _facade().kite_auth_service.disconnect(which)   # T-3313: that account's own file only
    return {"disconnected": True, "account": which}


@router.get("/kite/diagnostics")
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
        from src.services.broker_positions import _family, _kite_wait
        for name, url in probes:
            row = {"name": name, "ok": False, "httpStatus": None, "errorType": "", "message": ""}
            try:
                # T-3408: the probe spends the primary key's shared budget like every other read (two quote probes back
                # to back used to bypass it: Kite allows 1 quote a second per key)
                _kite_wait(_family(url))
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


@router.get('/kite/positions')
def personal_positions(account: str | None = Query(default=None, max_length=16)):
    """Normalised open (net) and today's day positions; GET /portfolio/positions only. T-3313: ``?account=`` reads that
    registered account's own book (rows carry its account_id)."""
    from src.services import broker_positions as bp
    which = _kite_account(account)
    try:
        return bp.positions() if which is None else {**bp.positions(account=which), "account": which}
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/kite/gtts')
def personal_gtts(account: str | None = Query(default=None, max_length=16)):
    """Read-only broker exit-trigger evidence; never create or change GTTs. T-3846: ``?account=`` reads that registered
    account's own triggers (items carry its account_id)."""
    from src.services import broker_positions as bp
    which = _kite_account(account)
    try:
        return bp.gtts() if which is None else {**bp.gtts(account=which), "account": which}
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/kite/orders')
def personal_orders(account: str | None = Query(default=None, max_length=16)):
    """T-977: the day's order book, normalised (GET /orders only). Read by the Trade Tracker, never placed/changed.
    T-3845: ``?account=`` reads that registered account's own order book (rows carry its account_id)."""
    from src.services import broker_positions as bp
    which = _kite_account(account)
    try:
        return bp.orders() if which is None else {**bp.orders(account=which), "account": which}
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/kite/orders/history')
def personal_order_history(order_id: str = Query(min_length=1, max_length=32),
                           account: str | None = Query(default=None, max_length=16)):
    """T-977: one order's state changes, normalised (GET /orders/:order_id only). The id is a query parameter, not a
    path segment, so the request log (shared.observability RequestTelemetry records the path) never carries it.
    T-3845: ``?account=``: an order of that registered account, read on its own key."""
    from src.services import broker_positions as bp
    which = _kite_account(account)
    try:
        return bp.order_history(order_id) if which is None \
            else {**bp.order_history(order_id, account=which), "account": which}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


@router.get('/kite/margins')
def kite_margins(account: str | None = Query(default=None, max_length=16)):
    """T-400.1: opening_balance, live_balance, collateral from GET /user/margins/equity; nothing else (M6).
    The application is reached through loopback or the authenticated private Tailscale Serve endpoint.
    T-3850: the main book's funds (none asked) or ``?account=``'s, on that account's own key; the answer names the
    account, and a failure says in plain words which account was not read (never another account's money instead)."""
    from fastapi.responses import JSONResponse
    from shared.contracts.kite_session import kite_login_headers
    from src.services import kite_auth_service
    from src.services import margins_service as ms
    no_store = {'Cache-Control': 'no-store'}
    try:
        which = kite_auth_service.known_account(account) if account else None
    except kite_auth_service.UnknownAccount as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        return JSONResponse(ms.margins(account=which), headers=no_store)
    except ms.MarginsError as error:
        # T-1883: a Kite-login answer is tagged unavailable (live 25 Oct: 63 of 485 server answers counted as 5xx)
        login = kite_login_headers() if error.code in (ms.SESSION_INVALID, ms.UNCONFIGURED) else {}
        asked = ms.funds_account(which)
        return JSONResponse({'detail': error.code, 'account': ms.account_label(asked),
                             'reason': ms.failure_words(error.code, asked)},
                            status_code=503, headers={**no_store, **login})


@router.get('/kite/trades/history')
def personal_trade_history(from_: date = Query(alias='from'), to: date = Query(),
                           account: str | None = Query(default=None, max_length=16)):
    """Stored fills (daily capture + Console imports) with same-day FIFO closed pairs. T-3854: of ``?account=`` (a, b
    or a registered id; none: the main book's), read under that account's own identity; the answer names it."""
    from src.services import broker_positions as bp, tradebook_import
    which = _one_kite_account(account)
    try:
        return {**tradebook_import.history(from_, to, bp.resolve_account(account=which)),
                "account": which or bp.kite_auth_service.PRIMARY_ACCOUNT}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error


from fastapi import File, UploadFile


@router.post('/kite/tradebook/import')
async def personal_tradebook_import(file: UploadFile = File(...), account: str | None = Query(default=None, max_length=16)):
    """Zerodha Console tradebook CSV -> broker_fills (dedup by trade_id). Cross-site guard applies (POST). T-3854: the
    file is filed under ``?account=`` (a, b or a registered id; none: the main book's), that account's own identity;
    the answer names it."""
    import asyncio
    from src.services import broker_positions as bp, tradebook_import
    which = _one_kite_account(account)
    limit = int(bp._env_float('TRADEBOOK_IMPORT_MAX_BYTES', 5 * 1024 * 1024))
    content = await file.read(limit + 1)
    try:
        owner = await asyncio.to_thread(lambda: bp.resolve_account(account=which))
        return {**await asyncio.to_thread(tradebook_import.import_tradebook, content, owner),
                "account": which or bp.kite_auth_service.PRIMARY_ACCOUNT}
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except (bp.KiteSessionInvalid, bp.KiteUnconfigured, bp.KiteUnavailable) as error:
        raise _personal_error(error) from error
