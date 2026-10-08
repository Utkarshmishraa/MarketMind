from collections import Counter
from datetime import datetime, timezone
import sqlite3

from src.services.market_feed import get_metrics, list_news, refresh_cache
from src.core.numbers import finite_or


def _priority_for(item: dict) -> str:
    signal = str(item.get("signal", "HOLD")).upper()
    confidence = finite_or(item.get("confidence"), 0)
    if signal == "SELL" and confidence >= 0.8:
        return "critical"
    if signal == "BUY" and confidence >= 0.8:
        return "high"
    if signal == "WATCH":
        return "low"
    return "medium"


def get_ledger_maintenance_view() -> dict:
    state = refresh_cache(False)
    items = state.get("items", [])
    avg_conf = (sum(finite_or(i.get("confidence"), 0) for i in items) / len(items)) if items else 0.0
    low_conf = sum(1 for i in items if finite_or(i.get("confidence"), 0) < 0.5)

    fetched_at = state.get("fetched_at")
    fetched_at_iso = datetime.fromtimestamp(fetched_at, tz=timezone.utc).isoformat() if fetched_at else None

    return {
        "summary": {
            "records": len(items),
            "feedSources": len(state.get("source_stats", [])),
            "lowConfidence": low_conf,
            "avgConfidence": round(avg_conf, 2),
        },
        "sources": state.get("source_stats", []),
        "errors": state.get("fetch_errors", []),
        "fetchedAt": fetched_at_iso,
    }


def get_orders_view() -> dict:
    payload = list_news(
        region="IN",
        large_only=True,
        include_us_macro=True,
        min_sources=3,
        offset=0,
        limit=100,
        force=False,
    )
    items = payload.get("items", [])
    actionable = [i for i in items if i.get("signal") in {"BUY", "SELL", "WATCH"}]
    actionable.sort(key=lambda x: finite_or(x.get("confidence"), 0), reverse=True)

    rows = []
    for item in actionable[:30]:
        rows.append(
            {
                "id": item.get("id"),
                "title": item.get("title", item.get("id", "")),
                "action": item.get("signal", "WATCH"),
                "priority": _priority_for(item),
                "confidence": round(finite_or(item.get("confidence"), 0), 2),
                "suggestedAction": item.get("whyThisCall", "Review in dashboard detail"),
                "sourceCount": int(item.get("verification", {}).get("sourceCount", 0)),
                "reason": item.get("whyThisCall", "No reason available"),
            }
        )

    counts = Counter(r["action"] for r in rows)
    return {
        "summary": {
            "tracked": len(rows),
            "buy": counts.get("BUY", 0),
            "sell": counts.get("SELL", 0),
            "watch": counts.get("WATCH", 0),
        },
        "orders": rows,
        "fetchedAt": payload.get("fetchedAt"),
    }


def get_portfolio_view() -> dict:
    """T-436 (02 FT-15/FT-49): the portfolio view is your Kite holdings from the last sync, never news headlines.
    No holdings snapshot (or an unreadable one) is UNAVAILABLE with the reason; no bias or signal is derived here."""
    import json
    from src.services import portfolio_service

    path = portfolio_service._snapshot_path(portfolio_service.PRIMARY_PORTFOLIO_ID)
    if not path.exists():
        return {"status": "UNAVAILABLE", "reason": "no holdings synced from Kite yet", "source": None,
                "positions": [], "fetchedAt": None}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"status": "UNAVAILABLE", "reason": f"holdings snapshot unreadable: {type(exc).__name__}",
                "source": None, "positions": [], "fetchedAt": None}
    holdings = payload.get("holdings", []) if isinstance(payload, dict) else payload
    rows = []
    for item in holdings if isinstance(holdings, list) else []:
        if not isinstance(item, dict):
            continue
        rows.append({
            "symbol": str(item.get("symbol") or item.get("tradingsymbol") or "UNKNOWN"),
            "quantity": item.get("quantity"),
            "avgPrice": item.get("avgPrice"),
            "ltp": item.get("ltp"),
            "pnl": item.get("pnl"),
            "dataComplete": bool(item.get("dataComplete", False)),   # unknown completeness is not complete
        })
    meta = payload if isinstance(payload, dict) else {}
    return {
        "status": "OK" if rows else "EMPTY",
        "reason": None if rows else "the holdings snapshot has no rows",
        "source": str(meta.get("broker") or "snapshot"),
        "positions": rows,
        "fetchedAt": meta.get("syncedAt"),
    }


def get_audit_view() -> dict:
    payload = list_news(
        region="IN",
        large_only=False,
        include_us_macro=True,
        min_sources=2,
        offset=0,
        limit=100,
        force=False,
    )
    metrics = get_metrics()
    state = refresh_cache(False)
    items = payload.get("items", [])

    weak = [i for i in items if int(i.get("verification", {}).get("sourceCount", 0)) <= 1][:20]
    weak_rows = [
        {
            "id": i.get("id"),
            "title": i.get("title", i.get("id", "")),
            "sourceCount": int(i.get("verification", {}).get("sourceCount", 0)),
            "clusterSize": int(i.get("verification", {}).get("clusterSize", 0)),
            "confidence": round(finite_or(i.get("confidence"), 0), 2),
            "signal": i.get("signal", "HOLD"),
            "reason": i.get("whyThisCall", "No reason available"),
        }
        for i in weak
    ]

    quality = metrics.get("quality", {})
    return {
        "summary": {
            "avgVerificationSources": round(finite_or(quality.get("avgVerificationSources"), 0), 2),
            "duplicateCompressionPct": int(round(finite_or(quality.get("duplicateCompressionRatio"), 0) * 100)),
            "activeSourceFeeds": len(state.get("source_stats", [])),
            "weakStories": len(weak_rows),
        },
        "sourceHealth": state.get("source_stats", []),
        "weakStories": weak_rows,
        "fetchedAt": payload.get("fetchedAt"),
    }


def _human_bytes(value) -> str:
    """FT-33: Settings showed the database size as raw bytes."""
    size = finite_or(value, 0) or 0
    for unit in ("B", "KB", "MB", "GB"):
        if abs(size) < 1024 or unit == "GB":
            return f"{size:.0f} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def get_settings_view() -> dict:
    metrics = get_metrics()
    state = refresh_cache(False)
    scheduler = metrics.get("scheduler", {})
    db = metrics.get("db", {})
    service = metrics.get("service", {})
    from src.services.signal_calibration_service import get_runtime_param_profile, list_runtime_profiles

    try:
        calibration_profile = get_runtime_param_profile()
        calibration_profiles = list_runtime_profiles()
        calibration_warning = "none"
    except sqlite3.OperationalError as exc:
        calibration_profile = {"profile": "default", "regime": "GLOBAL", "source": "default"}
        calibration_profiles = []
        calibration_warning = f"temporarily unavailable: {exc}"

    scheduler_value = f"Enabled ({scheduler.get('intervalMinutes', '?')}m)" if scheduler.get("enabled") else "Disabled"

    settings = [
        {"key": "AI", "value": "Provided by AIAD (models, GPU and knowledge are managed there)"},
        {"key": "Scheduler", "value": scheduler_value},
        {"key": "Database Size", "value": _human_bytes(db.get("sizeBytes", 0))},
        {"key": "Storage Cap (GB)", "value": str(db.get("storageMaxGb", 0))},
        {"key": "Feed Sources", "value": str(len(state.get("source_stats", [])))},
        {"key": "Calibration Profile", "value": str(calibration_profile.get("profile", "default"))},
        {"key": "Calibration Regime", "value": str(calibration_profile.get("regime", "GLOBAL"))},
        {"key": "Calibration Source", "value": str(calibration_profile.get("source", "default"))},
        {"key": "Calibration Profiles", "value": str(len(calibration_profiles))},
        {"key": "Calibration Warning", "value": calibration_warning},
        {"key": "Service", "value": str(service.get("name", "athena-ai"))},
        {"key": "Port", "value": str(service.get("port", 8000))},
    ]

    return {
        "summary": {
            "service": str(service.get("name", "athena-ai")),
            "port": int(service.get("port", 8000)),
            "scheduler": scheduler_value,
            "ai": "AIAD",
            "dbSizeBytes": int(db.get("sizeBytes", 0)),
        },
        "settings": settings,
        "fetchedAt": metrics.get("cache", {}).get("fetchedAt"),
    }
