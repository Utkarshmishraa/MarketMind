from fastapi import APIRouter, Body, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
import asyncio, json as _json
from src.services.system_health import get_liveness_status, get_readiness_status
from src.services.ticker_intelligence_service import (
    get_ticker_scan_status,
    trigger_ticker_scan,
    sync_ticker_universe,
    add_ticker_watchlist,
    remove_ticker_watchlist,
    list_ticker_watchlist,
    list_ticker_universe,
    list_ticker_alerts,
    get_sse_alerts_since,
    list_crossover_alerts,
    scan_single_ticker,
    reset_ticker_history,
)
from src.services import offline_data_store
from src.services.market_data import (
    clean_ticker as _clean_ticker,
    has_exact_match,
    is_ticker_shaped,
    quiet_info,
    resolve_symbol,
    suppress_yf_output,
)
from src.services.zerodha_service import get_holdings_readonly, get_portfolio_analysis
from src.services.holding_analysis_service import get_holding_analysis
from src.services.candle_sync import sync_symbol
from src.services.holdings_sync_service import sync_holdings, holdings_sync_status, import_holdings, push_period
from src.services.live_prices_service import get_live_prices
from src.services.portfolio_service import delete_portfolio, import_csv_holdings, list_portfolios
from src.services.portfolio_decision_service import build_portfolio_holding_decisions
from src.services.news_reader import get_news_item, list_news  # T-1159: AIAD owns news; this reads it
from src.services.news_consolidation_service import NewsConsolidationService
from src.services.knowledge_client import search_knowledge
from src.services import broker_config_service
from src.services import kite_auth_service
from src.services.finance_service import (
    create_bank_account,
    create_transaction,
    get_forecast,
    list_bank_accounts,
    list_transactions,
    process_salary_credit,
)
from src.services.domain_views import (
    get_audit_view,
    get_ledger_maintenance_view,
    get_orders_view,
    get_portfolio_view,
    get_settings_view,
)
from src.dto.domain_dto import (
    AuditResponse,
    LedgerMaintenanceResponse,
    OrdersResponse,
    PortfolioResponse,
    SettingsResponse,
)
from src.dto.finance_dto import (
    BankAccountDTO,
    TransactionDTO,
)
from src.controllers.knowledge_controller import router as knowledge_router
from src.controllers.system_controller import router as system_router
from src.controllers.ticker_controller import router as ticker_router
from src.controllers.finance_controller import router as finance_router
from src.controllers.holdings_controller import router as holdings_router
from src.controllers.broker_controller import router as broker_router
from src.controllers.prices_controller import router as prices_router
from src.controllers.research_controller import router as research_router
from src.core.numbers import finite_or

router = APIRouter()
router.include_router(system_router)
router.include_router(knowledge_router)
router.include_router(ticker_router)
router.include_router(finance_router)
router.include_router(holdings_router)
router.include_router(broker_router)
router.include_router(prices_router)
router.include_router(research_router)


# Portfolio insights endpoint - still in monolithic controller for now


_YF_SYMBOL_CACHE: dict[str, str] = {}


def _fetch_yf_info(raw: str, sym: str, yf) -> dict:
    """Resolve *raw* to a Yahoo symbol and return its .info dict (or {}).

    Clean tickers try .NS/.BO/bare directly; company names are resolved once via
    the Search API. The resolved symbol is cached per raw label so repeat runs and
    duplicate holdings skip the network round-trip entirely.
    """
    cache_key = raw.upper()
    cached = _YF_SYMBOL_CACHE.get(cache_key)
    if cached == "":
        return {}
    if cached:
        try:
            return quiet_info(yf.Ticker(cached))
        except Exception:
            return {}

    candidates: list[str] = []
    if is_ticker_shaped(sym):
        if has_exact_match(sym, yf):
            candidates = [f"{sym}.NS", f"{sym}.BO", sym]
    else:
        found = resolve_symbol(raw.strip().rstrip("."), yf)
        if found:
            candidates = [found]

    for cand in candidates:
        try:
            info = quiet_info(yf.Ticker(cand))
            if info.get("regularMarketPrice") or info.get("currentPrice"):
                _YF_SYMBOL_CACHE[cache_key] = cand
                return info
        except Exception:
            continue

    # Ticker-shaped but nothing resolved → try Search as a last resort.
    _YF_SYMBOL_CACHE[cache_key] = ""
    return {}


@router.post("/zerodha/portfolio/insights")
def portfolio_insights(payload: dict) -> dict:
    """
    Compute portfolio-level insights: Beta, PE ratio, price forecast, red flags.
    Accepts: { "holdings": [{ "symbol": "SBIN", "invested": 35591, "curVal": 40953 }, ...] }
    Fetches fundamentals from Yahoo Finance (.NS suffix).

    Holdings may arrive as raw broker company names (e.g. "RELIANCE POWER LTD.")
    rather than clean NSE tickers. Names are resolved to tickers via the yfinance
    Search API (cached) before the fundamentals lookup, so we never fire blind
    "<company name>.NS" requests that 404 and stall the whole request.
    """
    try:
        import yfinance as yf
    except ImportError:
        return {"error": "yfinance not installed. Run: pip install yfinance and restart the AI server."}

    holdings = payload.get("holdings", [])
    if not holdings:
        return {"error": "No holdings provided"}

    total_invested = sum(finite_or(h.get("invested"), 0) for h in holdings)

    results: list[dict] = []
    red_flags: list[dict] = []
    beta_num, beta_den = 0.0, 0.0
    pe_num,   pe_den   = 0.0, 0.0
    forecast_num, forecast_den = 0.0, 0.0

    # Silence yfinance's per-request "possibly delisted / 404" log spam.
    with suppress_yf_output():
        for h in holdings:
            raw = str(h.get("symbol", "")).strip()
            if not raw:
                continue
            invested = finite_or(h.get("invested"), 0)
            weight = invested / total_invested if total_invested > 0 else 0

            sym = _clean_ticker(raw)
            try:
                info = _fetch_yf_info(raw, sym, yf)

                if not info:
                    # Could not resolve this name/ticker to a tradable Yahoo symbol.
                    results.append({
                        "symbol": sym,
                        "error": "Could not resolve to a Yahoo Finance symbol",
                        "weight": round(weight * 100, 1),
                    })
                    continue

                beta  = float(info.get("beta", 0) or 0)
                pe    = float(info.get("trailingPE") or info.get("forwardPE") or 0)
                target_mean = float(info.get("targetMeanPrice") or 0)
                cur_price   = float(info.get("regularMarketPrice") or info.get("currentPrice") or h.get("ltp") or 0)
                forecast_pct = ((target_mean - cur_price) / cur_price * 100) if target_mean and cur_price else 0

                high_52 = float(info.get("fiftyTwoWeekHigh") or 0)
                low_52  = float(info.get("fiftyTwoWeekLow") or 0)
                drawdown = ((cur_price - high_52) / high_52 * 100) if high_52 and cur_price else 0

                recs = info.get("recommendationKey", "")

                # Red-flag detection
                flags = []
                if drawdown < -25:
                    flags.append(f"Down {abs(round(drawdown, 1))}% from 52W high")
                if pe and pe > 100:
                    flags.append(f"Very high PE ({round(pe, 1)}x)")
                if target_mean and cur_price and cur_price > target_mean * 1.1:
                    flags.append("Trading above analyst target price")
                if recs in ("sell", "strong_sell", "underperform"):
                    flags.append(f"Analyst rating: {recs.replace('_', ' ').title()}")

                if beta: beta_num += beta * weight; beta_den += weight
                if pe:   pe_num   += pe   * weight; pe_den   += weight
                if forecast_pct: forecast_num += forecast_pct * weight; forecast_den += weight

                stock_result = {
                    "symbol": sym,
                    "beta": round(beta, 2),
                    "pe": round(pe, 2) if pe else None,
                    "targetPrice": round(target_mean, 2) if target_mean else None,
                    "forecastPct": round(forecast_pct, 2),
                    "high52w": round(high_52, 2) if high_52 else None,
                    "low52w":  round(low_52, 2)  if low_52  else None,
                    "drawdownPct": round(drawdown, 2),
                    "analystRating": recs or None,
                    "redFlags": flags,
                    "weight": round(weight * 100, 1),
                }
                results.append(stock_result)
                if flags:
                    red_flags.append({"symbol": sym, "flags": flags})

            except Exception as exc:
                results.append({"symbol": sym, "error": str(exc)})

    portfolio_beta     = round(beta_num / beta_den, 2)     if beta_den     else None
    portfolio_pe       = round(pe_num   / pe_den,   2)     if pe_den       else None
    portfolio_forecast = round(forecast_num / forecast_den, 2) if forecast_den else None

    risk_label = "LOW RISK"
    if portfolio_beta is not None:
        if portfolio_beta >= 1.5:   risk_label = "HIGH RISK"
        elif portfolio_beta >= 1.0: risk_label = "MEDIUM RISK"
        else:                       risk_label = "LOW RISK"

    decision_payload = build_portfolio_holding_decisions(holdings)
    return {
        "portfolioBeta":     portfolio_beta,
        "portfolioPe":       portfolio_pe,
        "portfolioForecast": portfolio_forecast,
        "riskLabel":         risk_label,
        "redFlags":          red_flags,
        "totalRedFlagCount": sum(len(r["flags"]) for r in red_flags),
        "stocksWithFlags":   len(red_flags),
        "stocks":            results,
        **decision_payload,
    }


# Websocket endpoints and offline data remain in monolithic controller for now


@router.websocket("/ws/scan-status")
async def ws_scan_status(websocket: WebSocket):
    """
    WebSocket: pushes ticker scan status every 2s.
    Replaces the tickers page's 3s HTTP poll of /tickers/scan/status with a
    server-push channel, so the scan progress/counters update in real time
    without the client re-issuing a fetch on a timer.

    Message format: { "type": "status", "status": {...same shape as
    /tickers/scan/status...}, "ts": iso }
             errors: { "type": "error", "message": "..." }
    """
    from datetime import datetime, timezone
    from market_observability.web_guard import refuse_cross_site_websocket

    if await refuse_cross_site_websocket(websocket):  # T-214: foreign Origin -> close 1008
        return
    await websocket.accept()
    try:
        while True:
            try:
                payload = await asyncio.wait_for(
                    asyncio.to_thread(get_ticker_scan_status),
                    timeout=3.0,
                )
                await websocket.send_json({
                    "type": "status",
                    "status": payload,
                    "ts": datetime.now(timezone.utc).isoformat(),
                })
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "error", "message": "scan status timed out"})
            except Exception as exc:
                await websocket.send_json({"type": "error", "message": str(exc)[:300]})
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass


@router.websocket("/ws/portfolio")
async def ws_portfolio(websocket: WebSocket, portfolio: str = "utkarsh"):
    """
    WebSocket: pushes combined { holdings, prices } state every 5 s in session and every 60 s once the session's
    bars are final (holdings_sync_service.push_period, market_schedule's quiet-market rule; G1 time-awareness audit:
    the 5 s tick asked Kite for holdings ~720 times an hour per tab while logged out).
    Primary real-time channel for client-side state management — holdings and
    live LTP arrive together so the client never renders stale prices against
    a mismatched holdings snapshot.

    Message format:
      { "type": "state", "portfolio": str, "holdings": [...],
        "source": "live"|"snapshot"|"csv", "prices": {...}, "ts": iso }
      { "type": "error", "message": "..." }
    """
    from datetime import datetime, timezone
    from market_observability.web_guard import refuse_cross_site_websocket

    if await refuse_cross_site_websocket(websocket):  # T-214: foreign Origin -> close 1008
        return
    await websocket.accept()
    try:
        while True:
            try:
                holdings, source, _reauth = await asyncio.to_thread(get_holdings_readonly, portfolio)
            except Exception as exc:
                holdings, source = [], "error"
                await websocket.send_json({"type": "error", "message": str(exc)[:300]})

            symbols = [h.get("symbol") for h in holdings if h.get("symbol")]
            try:
                prices = await asyncio.to_thread(get_live_prices, symbols or None)
            except Exception as exc:
                prices = {"source": "none", "prices": [], "errors": [str(exc)[:200]]}

            await websocket.send_json({
                "type": "state",
                "portfolio": portfolio,
                "holdings": holdings,
                "source": source,
                "prices": prices,
                "ts": datetime.now(timezone.utc).isoformat(),
            })
            await asyncio.sleep(push_period())
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass


@router.get("/zerodha/offline-data/status")
async def offline_data_status() -> dict:
    """
    Summary of the local offline OHLC/ISIN cache under data/tickers/ — lets the
    UI show coverage (symbols cached, freshness) so the app's resilience
    without live Kite access is visible, not just implicit.
    """
    return offline_data_store.offline_status()


@router.post("/zerodha/offline-data/sync")
async def offline_data_sync(symbols: str | None = Body(default=None, embed=True)) -> dict:
    """
    Bulk-refresh the offline per-ticker OHLC cache (data/tickers/{SYMBOL}_day.json)
    plus the NSE/BSE instrument list cache used for ISIN -> symbol lookups.
    Pass {"symbols": ["SBIN", "TATAPOWER"]} to limit scope; omit to auto-discover
    from the current holdings snapshot + already-cached tickers.
    """
    sym_list = [s.strip().upper() for s in symbols.split(",")] if isinstance(symbols, str) else symbols
    return await asyncio.to_thread(offline_data_store.sync_all_offline, sym_list)
