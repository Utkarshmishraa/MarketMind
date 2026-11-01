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
from src.services.zerodha_service import get_holdings_readonly, get_portfolio_analysis
from src.services.candle_sync import sync_symbol
from src.services.holdings_sync_service import sync_holdings, holdings_sync_status, push_period
from src.services.live_prices_service import get_live_prices
from src.services.portfolio_service import delete_portfolio, import_csv_holdings, list_portfolios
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

router = APIRouter()   # this controller's own routes; the app's one aggregator is src/api/routes.py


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
    from shared.observability.web_guard import refuse_cross_site_websocket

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
    bars are final (holdings_sync_service.push_period, shared.session's quiet-market rule; G1 time-awareness audit:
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
    from shared.observability.web_guard import refuse_cross_site_websocket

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
