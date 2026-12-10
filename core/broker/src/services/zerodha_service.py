import json
import os
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)
from shared.contracts.kite_session import PRIMARY_ACCOUNT

from src.services.ai_orchestrator import AIOrchestrator
from src.services import broker_config_service
from src.core.numbers import finite_or
from shared.contracts.numeric import parse_number


def _load_env_files() -> dict[str, str]:
    candidates = [
        Path(__file__).resolve().parents[1] / ".env",
        Path(__file__).resolve().parents[1] / ".env.local",
    ]
    values: dict[str, str] = {}
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            for raw_line in candidate.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if not key or key in values:
                    continue
                values[key] = value.strip().strip('"').strip("'")
        except Exception:
            continue
    return values


_FILE_ENV = _load_env_files()


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is not None and str(value).strip():
        return str(value).strip()
    return str(_FILE_ENV.get(name, default)).strip()


def _snapshot_path(kite_account: str | None = None) -> Path:
    if kite_account and kite_account != PRIMARY_ACCOUNT:   # T-3396: another Kite account's own snapshot (its sync's)
        from src.services.holdings_sync_service import snapshot_path
        return snapshot_path(kite_account)
    configured = _env("ZERODHA_SNAPSHOT_PATH")
    if configured:
        return Path(configured)
    return BROKER_DATA_DIR / "zerodha" / "holdings_snapshot.json"


def _mutual_funds_snapshot_path() -> Path:
    configured = _env("MUTUAL_FUNDS_SNAPSHOT_PATH")
    if configured:
        return Path(configured)
    return BROKER_DATA_DIR / "zerodha" / "mutual_funds_snapshot.json"


def _load_snapshot_mutual_funds() -> list[dict]:
    """Load mutual fund holdings from snapshot.
    Supports two layouts:
      - A standalone file at mutual_funds_snapshot.json: {"mutual_funds": [...]}
      - Embedded in holdings_snapshot.json under key "mutual_funds"
    """
    # Try standalone file first
    mf_path = _mutual_funds_snapshot_path()
    if mf_path.exists():
        try:
            payload = json.loads(mf_path.read_text(encoding="utf-8"))
            funds = payload.get("mutual_funds", []) if isinstance(payload, dict) else payload
            if isinstance(funds, list):
                return _normalize_mutual_funds(funds)
        except Exception:
            pass

    # Fallback: try holdings_snapshot.json["mutual_funds"]
    try:
        payload = json.loads(_snapshot_path().read_text(encoding="utf-8"))
        funds = payload.get("mutual_funds", []) if isinstance(payload, dict) else []
        return _normalize_mutual_funds(funds)
    except Exception:
        return []


def _normalize_mutual_funds(raw: list) -> list[dict]:
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        nav = float(item.get("navPrice", item.get("nav", 0)) or 0)
        units = float(item.get("units", 0) or 0)
        current_value = float(item.get("currentValue", nav * units) or nav * units)
        cost_value = float(item.get("costValue", item.get("purchaseValue", 0)) or 0)
        pnl = float(item.get("pnl", current_value - cost_value) or 0)
        out.append({
            "symbol": str(item.get("symbol", item.get("schemeCode", "MF"))),
            "fundName": str(item.get("fundName", item.get("schemeName", "Unknown Fund"))),
            "units": units,
            "navPrice": nav,
            "currentValue": current_value,
            "pnl": pnl,
            "dayChangePct": parse_number(item.get("dayChangePct")),   # review 23 Oct: unknown stays None, never 0 %
            "category": str(item.get("category", "Equity")),
            "broker": str(item.get("broker", "zerodha")),
        })
    return out


def _load_snapshot_holdings(kite_account: str | None = None) -> list[dict]:
    path = _snapshot_path() if kite_account is None else _snapshot_path(kite_account)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    holdings = payload.get("holdings", []) if isinstance(payload, dict) else []
    if not isinstance(holdings, list):
        return []

    out = []
    for item in holdings:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "symbol": str(item.get("symbol", "UNKNOWN")),
                # T-154: unknown numbers stay None (never a silent 0) and the snapshot's completeness flags
                # travel with the holding, so the analysis can report PARTIAL totals.
                "quantity": parse_number(item.get("quantity")),
                "avgPrice": parse_number(item.get("avgPrice")),
                "ltp": parse_number(item.get("ltp")),
                "pnl": parse_number(item.get("pnl")),
                "dataComplete": item.get("dataComplete", all(parse_number(item.get(k)) is not None
                                                             for k in ("quantity", "avgPrice", "ltp", "pnl"))),
                "missingFields": list(item.get("missingFields") or []),
                # T-1438: a day change the broker did not send stays None (the page says so), never 0.00 %.
                "dayChangePct": parse_number(item.get("dayChangePct")),
                "soldQuantity": parse_number(item.get("soldQuantity")),   # T-2389: sold, not settled (never held)
                "t1Quantity": parse_number(item.get("t1Quantity")),
                "pledgedQuantity": parse_number(item.get("pledgedQuantity")),
                "sector": str(item.get("sector", "Unknown") or "Unknown"),
                "exchange": str(item.get("exchange", "") or ""),
                "instrumentToken": item.get("instrument_token") or item.get("instrumentToken"),
                "isin": str(item.get("isin", "") or ""),
                "companyName": str(item.get("companyName", item.get("company_name", item.get("name", ""))) or ""),
            }
        )
    return out


def _normalize_holding(item: dict) -> dict:
    # T-154: CSV and snapshot-fallback holdings follow the same rule as live ones — unknown stays None.
    if {"symbol", "avgPrice", "ltp"}.issubset(item.keys()):
        quantity, avg_price, ltp = parse_number(item.get("quantity")), parse_number(item.get("avgPrice")), parse_number(item.get("ltp"))
        day_change_pct = parse_number(item.get("dayChangePct"))
        symbol = item.get("symbol") or "UNKNOWN"
    else:
        quantity = parse_number(item.get("quantity"))
        avg_price, ltp = parse_number(item.get("average_price")), parse_number(item.get("last_price"))
        day_change_pct = parse_number(item.get("day_change_percentage"))
        close = parse_number(item.get("close_price"))
        if "close_price" in item and (close is None or close <= 0):
            day_change_pct = None   # no previous close: Kite's 0 % is not a measurement (holdings_sync_service, 23 Oct)
        symbol = item.get("tradingsymbol") or item.get("instrument_token") or "UNKNOWN"
    pnl = parse_number(item.get("pnl"))
    if pnl is None and None not in (ltp, avg_price, quantity):
        pnl = (ltp - avg_price) * quantity

    return {
        "symbol": str(symbol),
        "quantity": quantity,
        "avgPrice": avg_price,
        "ltp": ltp,
        "pnl": pnl,
        "soldQuantity": parse_number(item.get("soldQuantity")),   # T-2389 (holdings_sync_service: Kite used_quantity)
        "t1Quantity": parse_number(item.get("t1Quantity")),
        "pledgedQuantity": parse_number(item.get("pledgedQuantity")),
        "soldSettlesOn": item.get("soldSettlesOn"),
        "dataComplete": None not in (quantity, avg_price, ltp, pnl),
        "missingFields": [k for k, v in (("quantity", quantity), ("avgPrice", avg_price), ("ltp", ltp), ("pnl", pnl))
                          if v is None],
        "dayChangePct": day_change_pct,
        "sector": str(item.get("sector", "Unknown") or "Unknown"),
        "exchange": str(item.get("exchange", "") or ""),
        "instrumentToken": item.get("instrument_token") or item.get("instrumentToken"),
        "isin": str(item.get("isin", "") or ""),
        "companyName": str(item.get("companyName", item.get("company_name", item.get("name", ""))) or ""),
    }


def _holding_signal(holding: dict) -> str:
    """Return today's direction from dayChangePct (not overall cost-basis PnL). Review 23 Oct (T-1438 rule): a day
    change the broker did not send is "unknown", never read as 0 % (flat) or replaced by the cost-basis return."""
    day_pct = parse_number(holding.get("dayChangePct"))
    if day_pct is None:
        return "unknown"
    if day_pct >= 2.0:
        return "bullish"
    if day_pct <= -2.0:
        return "bearish"
    if day_pct > 0:
        return "up"
    if day_pct < 0:
        return "down"
    # Fallback: if no day data, use a mild read from overall position
    ltp = float(holding.get("ltp", 0) or 0)
    avg_price = float(holding.get("avgPrice", 0) or 0)
    if avg_price > 0:
        change = (ltp / avg_price) - 1
        if change >= 0.15:
            return "up"
        if change <= -0.15:
            return "down"
    return "neutral"


def _default_analysis(holdings: list[dict]) -> dict:
    total_value = sum(finite_or(h.get("ltp"), 0) * finite_or(h.get("quantity"), 0) for h in holdings)
    total_pnl = sum(finite_or(h.get("pnl"), 0) for h in holdings)
    concentration = _concentration_risk(holdings)
    sector_totals = {}
    for h in holdings:
        value = finite_or(h.get("ltp"), 0) * finite_or(h.get("quantity"), 0)
        sector = h.get("sector", "Unknown")
        sector_totals[sector] = sector_totals.get(sector, 0.0) + value

    sector_exposure = []
    for sector, value in sorted(sector_totals.items(), key=lambda x: x[1], reverse=True):
        weight = 0.0 if total_value <= 0 else round(value / total_value, 4)
        sector_exposure.append({"sector": sector, "weight": weight})

    holding_insights = []
    for holding in holdings:
        quantity = float(holding.get("quantity", 0) or 0)
        avg_price = float(holding.get("avgPrice", 0) or 0)
        last_price = float(holding.get("ltp", 0) or 0)
        pnl = float(holding.get("pnl", 0) or 0)
        day_pct = parse_number(holding.get("dayChangePct"))   # None = unknown (T-1438), never 0 %
        portfolio_weight = 0.0 if total_value <= 0 else round((last_price * quantity) / total_value * 100, 2)
        pnl_pct = 0.0 if avg_price <= 0 else round(((last_price / avg_price) - 1) * 100, 2)
        drawdown_from_high = 0.0
        trend = _holding_signal(holding)
        if trend in ("bearish", "down"):
            trend_score = 0.30
            momentum_score = 0.35
        elif trend in ("bullish", "up"):
            trend_score = 0.70
            momentum_score = 0.65
        else:
            trend_score = 0.5
            momentum_score = 0.5

        direction_word = "Up" if trend in ("bullish", "up") else "Down" if trend in ("bearish", "down") else "Flat"
        today = "Day change unknown" if day_pct is None else f"{direction_word} {abs(day_pct):.2f}% today"
        summary = (
            f"{today}; overall return vs cost {pnl_pct:+.2f}%; "
            f"{portfolio_weight:.2f}% of portfolio."
        )

        holding_insights.append(
            {
                "symbol": holding.get("symbol", "UNKNOWN"),
                "title": f"{holding.get('symbol', 'UNKNOWN')} live holding scan",
                "summary": summary,
                "confidence": round(max(0.45, min(0.90, 0.55 + trend_score * 0.35 + abs(day_pct or 0.0) * 0.005)),  2),
                "sourceCount": 3,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "technical": {
                    "trend": trend,
                    "trendScore": trend_score,
                    "momentumScore": momentum_score,
                    "volatilityPct": 0.0,
                    "ma20": last_price,
                    "ma50": last_price,
                    "support": last_price * 0.95,
                    "resistance": last_price * 1.08,
                    "high52w": last_price,
                    "low52w": last_price,
                    "drawdownFromHighPct": 0.0,
                    "distanceFromSupportPct": 0.0,
                    "distanceToResistancePct": 0.0,
                    "avgVolume20D": 0.0,
                    "lastClose": last_price,
                },
                "fundamental": {
                    "exchange": holding.get("exchange", "NSE"),
                    "isin": holding.get("isin", ""),
                    "quantity": quantity,
                    "avgPrice": avg_price,
                    "lastPrice": last_price,
                    "pnl": pnl,
                    "pnlPct": pnl_pct,
                    "portfolioWeightPct": portfolio_weight,
                    "concentrationWeight": portfolio_weight / 100 if total_value else 0.0,
                    "liquidityNote": "Live broker snapshot used; market microstructure stats not available in fallback mode.",
                    "valuationNote": "Use cost basis and live price as the current valuation reference.",
                    "catalystNote": "No live catalyst enrichment available in fallback mode.",
                    "riskFlags": ["fallback-mode"],
                },
                "aiCommentary": "Fallback analysis is active. Refresh after syncing the live analysis snapshot for full chart detail.",
                "chartCommentary": "Technical chart metrics are unavailable in fallback mode.",
            }
        )

    # T-154: totals over holdings with unknown price/quantity/P&L are partial, never presented as exact.
    incomplete = [h.get("symbol") for h in holdings if h.get("dataComplete") is False
                  or any(h.get(k) is None for k in ("ltp", "quantity", "pnl"))]
    return {
        "valueStatus": "PARTIAL" if incomplete else "COMPLETE",
        "incompleteHoldings": incomplete,
        "concentrationRisk": concentration,
        "sectorExposure": sector_exposure,
        "pnlCommentary": "Portfolio is in aggregate profit." if total_pnl >= 0 else "Portfolio is in aggregate drawdown; monitor concentration and stop-loss discipline.",
        "insights": [],
        "holdingInsights": holding_insights,
        "mutualFunds": [],
        "mutualFundInsights": [],
        "activeBroker": "zerodha",
        "activeAccount": "",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }


class KiteReauthRequiredError(ValueError):
    """Raised when a Kite-dependent call fails specifically because the
    access token appears expired, so callers can prompt for reconnect."""


class KiteAccountNotLoggedIn(ValueError):
    """T-3396: a further Kite account has no session on this machine (its holdings are not read)."""


def _other_account_holdings(kite_account: str) -> tuple[list[dict], str, bool]:
    """T-3396: one further Kite account's holdings: its own sync (session, budget, snapshot); a failed read falls back
    to that account's own last snapshot, never to another account's."""
    from src.services.holdings_sync_service import sync_holdings
    result = sync_holdings(kite_account=kite_account)
    if result.get("errorCode") == "kite_not_logged_in":
        raise KiteAccountNotLoggedIn(result["error"])
    reauth = result.get("errorCode") == "kite_token_expired"
    holdings = _load_snapshot_holdings(kite_account)
    if result.get("error") and not holdings:
        raise (KiteReauthRequiredError if reauth else ValueError)(result["error"])
    source = "snapshot" if result.get("error") else "live"
    return [_normalize_holding(item) for item in mark_sold_not_settled(holdings, kite_account)], source, reauth


def get_holdings_readonly(portfolio_id: str = "utkarsh", kite_account: str | None = None) -> tuple[list[dict], str, bool]:
    """Return (holdings, source, kite_reauth_required).

    kite_reauth_required is True whenever the sync attempt failed specifically
    because the Kite access token appears expired (vs. e.g. no broker
    configured) — callers use this to prompt the user to reconnect rather than
    showing a generic error.
    T-3396: ``kite_account`` reads that registered Kite account's holdings (its own sync and snapshot); a further
    account not logged in raises KiteAccountNotLoggedIn and never falls back to an old snapshot of a session that is
    gone. The primary account (None) reads exactly as before.
    """
    if kite_account and kite_account != PRIMARY_ACCOUNT:
        return _other_account_holdings(kite_account)
    import logging
    _log = logging.getLogger(__name__)

    from src.services.portfolio_service import (
        PRIMARY_PORTFOLIO_ID,
        get_portfolio_holdings as _get_csv_holdings,
    )

    if portfolio_id != PRIMARY_PORTFOLIO_ID:
        # CSV-imported portfolio — return snapshot directly
        holdings = _get_csv_holdings(portfolio_id)
        return [_normalize_holding(item) for item in holdings], "csv", False

    # Primary portfolio: try live sync first; fall back to existing snapshot on failure.
    # This keeps the endpoint idempotent regardless of broker connectivity.
    from src.services.holdings_sync_service import sync_holdings
    sync_result = sync_holdings()
    reauth_required = sync_result.get("errorCode") == "kite_token_expired"
    if sync_result.get("error"):
        # G1: a remembered failure (no new broker call, the portfolio socket asks every tick) is not a new warning
        (_log.debug if sync_result.get("cached") else _log.warning)(
            "Live holdings sync failed (%s); falling back to snapshot.", sync_result["error"])
        holdings = _load_snapshot_holdings()
        if not holdings:
            if reauth_required:
                raise KiteReauthRequiredError(
                    f"Live sync failed: {sync_result['error']}\n"
                    "No cached snapshot available. Reconnect Kite in Settings."
                )
            raise ValueError(
                f"Live sync failed: {sync_result['error']}\n"
                "No cached snapshot available. Connect Kite in Settings."
            )
        return [_normalize_holding(item) for item in mark_sold_not_settled(holdings)], "snapshot", reauth_required

    holdings = _load_snapshot_holdings()
    if not holdings:
        raise ValueError("Live holdings sync returned no rows. Check broker connection in Settings.")

    return [_normalize_holding(item) for item in mark_sold_not_settled(holdings)], "live", False


def mark_sold_not_settled(holdings: list[dict], kite_account: str | None = None) -> list[dict]:
    """T-2389: shares sold and not yet settled are reported apart (soldQuantity, "sold, settles <soldSettlesOn>"), never
    as held. Two sources: Kite's used_quantity (holdings_sync_service) and the server's captured fills
    (trade_journal.last_delivery_sales: the last delivery (CNC) sale of the symbol and the quantity it sold). Live 30
    Oct (T+1 morning after the 29 Oct JPL sale of 6): Kite reported used_quantity 0 and still listed the 6 shares, so
    used_quantity alone showed them as held. Until the sale settles (equity cash T+1: the sale day and the next session,
    market_state_service.settlement_day) a sold quantity Kite still lists (held >= the part used_quantity misses) is
    moved from held to sold; the P&L of what is held is recomputed from it (_normalize_holding). soldSettlesOn: the
    session after the last sale's day; unknown sale day -> None (the page says "sold, not settled yet"), never a guess."""
    from src.services import market_state_service, trade_journal

    try:
        if kite_account and kite_account != PRIMARY_ACCOUNT:
            # T-3396: a further account's own captured fills only (its hashed user id); not captured yet: none
            own = trade_journal._last_of(kite_account).get("account")
            sales = trade_journal.last_delivery_sales(account=own) if own else {}
        else:
            sales = trade_journal.last_delivery_sales()
        today = market_state_service.ist_today(trade_journal._now())
    except Exception:   # noqa: BLE001 - no readable fills: Kite's used_quantity alone, settle date unknown
        sales, today = {}, None
    out = []
    for item in holdings:
        sale = sales.get(str(item.get("symbol") or "").upper())
        try:
            settles = market_state_service.settlement_day(sale["day"]) if sale else None
        except Exception:   # noqa: BLE001 - a date we cannot read stays unknown; the sold quantity is still shown
            settles = None
        sold, held = parse_number(item.get("soldQuantity")) or 0.0, parse_number(item.get("quantity"))
        if sale and settles and today and today <= settles and held is not None:
            missed = sale["quantity"] - sold
            if 0 < missed <= held:   # Kite still lists the sold shares as held
                item = {**item, "quantity": held - missed, "soldQuantity": float(sale["quantity"]), "pnl": None}
                sold = float(sale["quantity"])
        if not sold:
            out.append(item)
            continue
        out.append({**item, "soldSettlesOn": settles.isoformat() if settles else None})
    return out


def _concentration_risk(holdings: list[dict]) -> str:
    if not holdings:
        return "low"
    total_value = sum(finite_or(h.get("ltp"), 0) * finite_or(h.get("quantity"), 0) for h in holdings)
    if total_value <= 0:
        return "low"
    weights = sorted(
        [((finite_or(h.get("ltp"), 0) * finite_or(h.get("quantity"), 0)) / total_value) for h in holdings],
        reverse=True,
    )
    top1 = weights[0] if weights else 0
    if top1 >= 0.5:
        return "high"
    if top1 >= 0.3:
        return "medium"
    return "low"


def get_portfolio_analysis(portfolio_id: str = "utkarsh") -> tuple[dict, bool]:
    """Return (analysis_payload, kite_reauth_required)."""
    from src.services.portfolio_service import PRIMARY_PORTFOLIO_ID
    active = broker_config_service.get_active_account() or {}
    mutual_funds = _load_snapshot_mutual_funds() if portfolio_id == PRIMARY_PORTFOLIO_ID else []

    # Build mutual fund insights (lightweight — pnl % and category)
    mf_insights = []
    for mf in mutual_funds:
        cost = mf["currentValue"] - mf["pnl"]
        pnl_pct = round((mf["pnl"] / cost * 100) if cost > 0 else 0.0, 2)
        mf_insights.append({
            "symbol": mf["symbol"],
            "fundName": mf["fundName"],
            "currentValue": mf["currentValue"],
            "pnl": mf["pnl"],
            "pnlPct": pnl_pct,
            "category": mf["category"],
            "commentary": "",
        })

    holdings, _source, reauth_required = get_holdings_readonly(portfolio_id)
    payload = _default_analysis(holdings)
    payload["mutualFunds"] = mutual_funds
    payload["mutualFundInsights"] = mf_insights
    payload["activeBroker"] = active.get("broker", "zerodha") if portfolio_id == PRIMARY_PORTFOLIO_ID else "csv_import"
    payload["activeAccount"] = active.get("nickname", "") if portfolio_id == PRIMARY_PORTFOLIO_ID else portfolio_id
    return AIOrchestrator.handle("portfolio_analysis", payload), reauth_required
