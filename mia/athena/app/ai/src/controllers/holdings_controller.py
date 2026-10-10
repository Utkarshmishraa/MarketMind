from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, Response

from src.dto.zerodha_dto import HoldingDTO, PortfolioAnalysisDTO

router = APIRouter()

# T-503: manual holdings store (replaces the browser's localStorage list); registered first so its fixed paths win.
from src.controllers.manual_holdings_controller import router as _manual_holdings_router  # noqa: E402

router.include_router(_manual_holdings_router)


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/zerodha/holdings", response_model=list[HoldingDTO])
def zerodha_holdings(response: Response, portfolio: str = Query(default="utkarsh")) -> list[HoldingDTO]:
    from src.services.zerodha_service import KiteReauthRequiredError

    try:
        holdings, source, reauth_required = _facade().get_holdings_readonly(portfolio_id=portfolio)
    except KiteReauthRequiredError as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"X-Kite-Reauth-Required": "1"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    status = _facade().holdings_sync_status()
    synced_at = status.get("syncedAt") or ""
    response.headers["X-Holdings-Source"] = source
    response.headers["X-Holdings-Synced-At"] = synced_at
    if reauth_required:
        response.headers["X-Kite-Reauth-Required"] = "1"
    return [HoldingDTO(**h) for h in holdings]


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


@router.get("/zerodha/holdings/{symbol}/analysis")
def zerodha_holding_analysis(
    symbol: str,
    exchange: str = Query(default=""),
    instrument_token: int | None = Query(default=None),
    name: str = Query(default=""),
    quantity: float | None = Query(default=None),
    avg_price: float | None = Query(default=None),
    ltp: float | None = Query(default=None),
    portfolio_weight_pct: float | None = Query(default=None),
) -> dict:
    facade = _facade()
    facade.sync_symbol(symbol.upper(), instrument_token=instrument_token, exchange_hint=exchange)
    position_override = None
    if any(value is not None for value in (quantity, avg_price, ltp, portfolio_weight_pct)):
        position_override = {
            "quantity": quantity,
            "avgPrice": avg_price,
            "ltp": ltp,
            "_portfolioWeightPct": portfolio_weight_pct,
        }
    result = facade.get_holding_analysis(
        symbol.upper(),
        exchange_hint=exchange,
        instrument_token=instrument_token,
        display_name=name,
        position_override=position_override,
    )
    if "error" in result:
        return {"noData": True, "symbol": symbol.upper(), "reason": result["error"]}
    return result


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
) -> dict:
    """Live chart history: paged Kite candles with indicators and key levels.

    range: 1D 5D 1M 3M 6M 1Y 5Y MAX; before: epoch seconds, returns the window ending there (scroll-back).
    exchange (optional): NFO/BFO for an option or future tradingsymbol (resolved from Kite's instrument dump).
    """
    from src.services import chart_history_service as svc

    try:
        return await svc.chart_history(symbol, interval, range, before=before, days=days, exchange=exchange or "")
    except svc.KiteHistoryError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("/zerodha/candles/report")
def candle_storage_report() -> dict:
    from src.services.candle_sync import storage_report

    return storage_report()


@router.get("/zerodha/candles/integrity")
def candle_integrity_report(sample: int = Query(default=20, ge=1, le=200)) -> dict:
    """Return quality scores and gap analysis for a sample of cached candle files."""
    from src.services.candle_sync import integrity_report

    return integrity_report(sample_limit=sample)


@router.post("/zerodha/holdings/sync")
def holdings_sync(account_id: str | None = Query(default=None)) -> dict:
    return _facade().sync_holdings(account_id)


@router.get("/zerodha/holdings/sync-status")
def holdings_sync_status_view() -> dict:
    return _facade().holdings_sync_status()


@router.post("/zerodha/holdings/import")
def holdings_import(payload: dict) -> dict:
    raw = payload.get("holdings")
    if not isinstance(raw, list):
        raise HTTPException(status_code=400, detail="Body must contain a 'holdings' array.")
    broker = str(payload.get("broker", "zerodha")).lower()
    account = str(payload.get("account", "manual"))
    try:
        return _facade().import_holdings(raw, broker=broker, account_label=account)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/zerodha/live-prices")
def live_prices(symbols: str | None = Query(default=None)) -> dict:
    sym_list = [s.strip().upper() for s in symbols.split(",")] if symbols else None
    return _facade().get_live_prices(sym_list)


@router.post("/zerodha/live-prices/refresh-snapshot")
def live_prices_refresh_snapshot() -> dict:
    return _facade().refresh_snapshot_ltp()


@router.get("/zerodha/market-state")
def zerodha_market_state() -> dict:
    from src.services.market_state_service import resolve_data_mode  # never exported by the news facade

    return resolve_data_mode()
