from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, Response

from src.dto.zerodha_dto import HoldingDTO, PortfolioAnalysisDTO

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/zerodha/holdings", response_model=list[HoldingDTO])
def zerodha_holdings(response: Response, portfolio: str = Query(default="utkarsh"),
                     account: str | None = Query(default=None, max_length=16)) -> list[HoldingDTO]:
    """Kite holdings, read-only. T-3396: ``account`` (a registered Kite account id) reads that account's holdings on
    its own session and budget; each row then carries the account's id, label and role and whether Kite lists it in a
    running exchange auction (X-Holdings-Auctions: read / unread). Without it: the primary account, as before.
    T-3419: ``account`` may also be the page selector's letter (a, b: kite_session.account_scope); the selector's
    "both" is two reads, one per account, each on its own login (a list answer cannot keep two accounts apart)."""
    from shared.contracts.kite_session import (BOTH, PRIMARY_ACCOUNT as _PRIMARY, account_of, account_scope,
                                               kite_login_headers)
    from src.services.zerodha_service import KiteAccountNotLoggedIn, KiteReauthRequiredError

    if account is not None and account.strip().lower() == BOTH:
        raise HTTPException(status_code=422, detail="holdings are read one account at a time (a or b)")
    try:
        which = account_of(account_scope(account)[0]) if account is not None else None
    except ValueError:
        which = None
    if account is not None and which is None:
        raise HTTPException(status_code=404, detail="unknown Kite account")
    other = which.id if which is not None and which.id != _PRIMARY else None
    try:
        holdings, source, reauth_required = (_facade().get_holdings_readonly(portfolio_id=portfolio) if other is None
                                             else _facade().get_holdings_readonly(portfolio_id=portfolio,
                                                                                  kite_account=other))
    except KiteAccountNotLoggedIn as exc:   # T-3396: that account has no session here (a Kite-login answer)
        raise HTTPException(status_code=503, detail=str(exc),
                            headers={"X-Kite-Account-State": "not-logged-in", **kite_login_headers()}) from exc
    except KiteReauthRequiredError as exc:   # T-1883: a Kite-login answer, tagged unavailable (not a server fault)
        raise HTTPException(status_code=503, detail=str(exc),
                            headers={"X-Kite-Reauth-Required": "1", **kite_login_headers()}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    status = _facade().holdings_sync_status() if other is None else _facade().holdings_sync_status(other)
    synced_at = status.get("syncedAt") or ""
    response.headers["X-Holdings-Source"] = source
    response.headers["X-Holdings-Synced-At"] = synced_at
    if reauth_required:
        response.headers["X-Kite-Reauth-Required"] = "1"
    if which is None:
        return [HoldingDTO(**h) for h in holdings]
    from src.services.holdings_sync_service import auctions
    in_auction = auctions(which.id)
    response.headers["X-Holdings-Auctions"] = "unread" if in_auction is None else "read"
    return [HoldingDTO(**{**h, "accountId": which.id, "accountLabel": which.label, "accountRole": which.role,
                          "inAuction": None if in_auction is None else str(h.get("symbol") or "").upper() in in_auction})
            for h in holdings]


@router.get("/zerodha/portfolio-analysis", response_model=PortfolioAnalysisDTO)
def zerodha_portfolio_analysis(
    response: Response,
    portfolio: str = Query(default="utkarsh"),
) -> PortfolioAnalysisDTO:
    try:
        payload, reauth_required = _facade().get_portfolio_analysis(portfolio_id=portfolio)
    except ValueError as exc:
        headers = {"X-Kite-Reauth-Required": "1"} if "expired" in str(exc).lower() else {}
        raise HTTPException(status_code=503, detail=str(exc), headers=headers) from exc
    if reauth_required:
        response.headers["X-Kite-Reauth-Required"] = "1"
    return PortfolioAnalysisDTO(**payload)


@router.get("/zerodha/portfolios")
def zerodha_list_portfolios() -> list[dict]:
    return _facade().list_portfolios()


@router.post("/zerodha/portfolio/{portfolio_id}/import-csv")
async def zerodha_import_csv(
    portfolio_id: str,
    request: Request,
) -> dict:
    content_type = request.headers.get("content-type", "")

    if "multipart/form-data" in content_type:
        form = await request.form()
        file_obj = form.get("file")
        portfolio_name = str(form.get("name", portfolio_id.capitalize()))
        if not file_obj:
            raise HTTPException(status_code=422, detail="No file field in form data")
        csv_bytes = await file_obj.read()
        csv_text = csv_bytes.decode("utf-8-sig", errors="replace")
    else:
        raw = await request.body()
        if not raw:
            raise HTTPException(status_code=422, detail="Empty request body")
        try:
            import json as _json

            body = _json.loads(raw)
        except Exception:
            raise HTTPException(status_code=422, detail="Invalid JSON body")
        csv_text = body.get("csv", "")
        portfolio_name = body.get("name", portfolio_id.capitalize())

    if not csv_text.strip():
        raise HTTPException(status_code=422, detail="Empty CSV data")

    try:
        result = _facade().import_csv_holdings(portfolio_id, csv_text, portfolio_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return result


@router.delete("/zerodha/portfolio/{portfolio_id}")
def zerodha_delete_portfolio(portfolio_id: str) -> dict:
    try:
        deleted = _facade().delete_portfolio(portfolio_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Portfolio '{portfolio_id}' not found")
    return {"deleted": True, "portfolio_id": portfolio_id}


@router.post("/zerodha/candles/sync")
def candle_sync_all() -> dict:
    from src.services.candle_sync import sync_all_holdings

    results = sync_all_holdings()
    return {"synced": results, "count": len(results)}


@router.post("/zerodha/candles/sync/{symbol}")
def candle_sync_symbol(symbol: str) -> dict:
    from src.services.candle_sync import sync_symbol

    return sync_symbol(symbol.upper())


@router.get("/zerodha/candles/history")
async def candle_history(
    symbol: str = Query(default="NIFTY", max_length=40, pattern=r"^[A-Za-z0-9&\-_. ]+$"),
    interval: str = Query(default="5minute"),
    range: str | None = Query(default="1D"),
    before: int | None = Query(default=None, ge=0),
    days: int | None = Query(default=None, ge=1, le=7305),
    exchange: str | None = Query(default=None, pattern=r"^(NSE|BSE|NFO|BFO)$"),
    *,
    response: Response,
) -> dict:
    """Live chart history: paged Kite candles with indicators and key levels.

    range: 1D 5D 1M 3M 6M 1Y 5Y MAX; before: epoch seconds, returns the window ending there (scroll-back).
    exchange (optional): NFO/BFO for an option or future tradingsymbol (resolved from Kite's instrument dump).
    T-1928: the answer's Server-Timing names its steps (chart_history_service.chart_history), recorded per request.
    """
    from shared.observability.step_timing import SERVER_TIMING, StepTimer
    from src.services import chart_history_service as svc

    steps = StepTimer()
    try:
        body = await svc.chart_history(symbol, interval, range, before=before, days=days, exchange=exchange or "", steps=steps)
    except svc.KiteHistoryError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc), headers={SERVER_TIMING: steps.header()}) from exc
    response.headers[SERVER_TIMING] = steps.header()
    return body


# T-3383: the web front door's owner-read mark (core/web/lib/owner-private.mjs OWNER_READ_HEADER; a browser's own copy
# is always removed there)
OWNER_READ_HEADER = "x-marketmind-owner-read"
OWNER_ONLY_LINE = "Trade ideas, AI notes and sizing are for the account owner only."


def withhold_ideas(body: dict) -> dict:
    """The chart view without its ideas part (a new dict; the prepared view is not changed)."""
    return {**body, "alerts": {"status": "PRIVATE", "reason": OWNER_ONLY_LINE, "items": []}}


_CHART_SYMBOL = r"^[A-Za-z0-9&\-_. ]+$"
_CHART_EXCHANGE = r"^(NSE|BSE|NFO|BFO)?$"


async def _chart_view(response: Response, *, mine: bool, **query) -> dict:
    from shared.observability.step_timing import SERVER_TIMING, StepTimer
    from src.services import chart_history_service as history
    from src.services.chart_view import chart_view

    steps = StepTimer()
    try:
        body = await chart_view(mine=mine, steps=steps, **query)
    except history.KiteHistoryError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc), headers={SERVER_TIMING: steps.header()}) from exc
    response.headers[SERVER_TIMING] = steps.header()
    return body


@router.get("/zerodha/chart/view")
async def chart_view_read(
    symbol: str = Query(default="NIFTY", max_length=40, pattern=_CHART_SYMBOL),
    interval: str = Query(default="15minute"),
    range: str = Query(default="5D"),
    exchange: str = Query(default="", pattern=_CHART_EXCHANGE),
    underlying: str = Query(default="", max_length=40, pattern=r"^[A-Za-z0-9&\-_. ]*$"),
    underlying_exchange: str = Query(default="", pattern=_CHART_EXCHANGE),
    oi: str = Query(default="", max_length=20, pattern=r"^[A-Za-z0-9 ]*$"),
    *,
    request: Request,
    response: Response,
) -> dict:
    """Owner 8 Nov 2026 (Charts rebuild): the Charts page's ONE read per chart view (services/chart_view.py): candles,
    indicators and levels, the pair's underlying candles, the ideas priced on this chart, the OI figures when asked.
    Prepared once per key and served from memory; a failed part names its reason. T-3383 (compliance): the ideas part
    (entry, stop, targets) only on a marked request (the web front door's owner-read mark, set for the owner and, owner
    16 Nov 2026, a tester);
    anyone else gets the chart and its data with the ideas part withheld (fail closed: no mark, no ideas)."""
    body = await _chart_view(response, mine=False, symbol=symbol, interval=interval, range_key=range, exchange=exchange,
                             underlying=underlying, underlying_exchange=underlying_exchange, oi=oi)
    return body if request.headers.get(OWNER_READ_HEADER) == "1" else withhold_ideas(body)


@router.get("/zerodha/chart/view/mine")
async def chart_view_mine(
    symbol: str = Query(default="NIFTY", max_length=40, pattern=_CHART_SYMBOL),
    interval: str = Query(default="15minute"),
    range: str = Query(default="5D"),
    exchange: str = Query(default="", pattern=_CHART_EXCHANGE),
    underlying: str = Query(default="", max_length=40, pattern=r"^[A-Za-z0-9&\-_. ]*$"),
    underlying_exchange: str = Query(default="", pattern=_CHART_EXCHANGE),
    oi: str = Query(default="", max_length=20, pattern=r"^[A-Za-z0-9 ]*$"),
    *,
    response: Response,
) -> dict:
    """The same view plus the owner's recorded fills of `symbol` (the trade's marks): private (owner only, the front
    door's refused list)."""
    return await _chart_view(response, mine=True, symbol=symbol, interval=interval, range_key=range, exchange=exchange,
                             underlying=underlying, underlying_exchange=underlying_exchange, oi=oi)


@router.get("/zerodha/candles/report")
def candle_storage_report() -> dict:
    from src.services.candle_sync import storage_report

    return storage_report()


@router.get("/zerodha/candles/integrity")
def candle_integrity_report(sample: int = Query(default=20, ge=1, le=200)) -> dict:
    """Return quality scores and gap analysis for a sample of cached candle files."""
    from src.services.candle_sync import integrity_report

    return integrity_report(sample_limit=sample)


@router.get("/zerodha/holdings/mutual-funds")
def zerodha_mutual_funds(account: str | None = Query(default=None, max_length=16)) -> dict:
    """T-3584: Kite's mutual fund units and SIPs per account (GET /mf/holdings + /mf/sips, read only), each account on
    its own read, never added together. ``account``: a, b, both or a registered id; none = every account. Owner only at
    the front door (the /zerodha/holdings/ prefix)."""
    from src.services.mutual_funds_service import mutual_funds
    try:
        return mutual_funds(account)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/zerodha/holdings/sync")
def holdings_sync(account_id: str | None = Query(default=None)) -> dict:
    return _facade().sync_holdings(account_id)


@router.get("/zerodha/holdings/sync-status")
def holdings_sync_status_view() -> dict:
    return _facade().holdings_sync_status()

