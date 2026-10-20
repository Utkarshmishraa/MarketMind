import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "docs/architecture/APP-MVC-MIGRATION.md"
HTTP_METHODS = r"(?:get|post|put|patch|delete|options|head)"
NEXT_HANDLER_EXPORT = re.compile(
    rf"export\s+(?:async\s+)?(?:function\s+(?:{HTTP_METHODS})\b|"
    rf"const\s+(?:{HTTP_METHODS})\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)",
    re.IGNORECASE,
)


def files_below(path: Path, name: str) -> list[Path]:
    return list((ROOT / path).rglob(name))


def python_route_declarations(path: str) -> int:
    pattern = re.compile(rf"@(?:app|router)\.{HTTP_METHODS}\s*\(", re.IGNORECASE)
    return sum(len(pattern.findall(source.read_text(encoding="utf-8"))) for source in files_below(Path(path), "*.py"))


def test_migration_ledger_covers_the_current_application_surface():
    ledger = LEDGER.read_text(encoding="utf-8")
    client_pages = files_below(Path("mia/athena/app/client/app"), "page.jsx")
    aiad_pages = files_below(Path("aiad/apps/web/app"), "page.tsx") + files_below(Path("aiad/apps/web/app"), "page.jsx")
    next_routes = files_below(Path("mia/athena/app/client/app/api"), "route.js")
    next_methods = sum(
        len(NEXT_HANDLER_EXPORT.findall(route.read_text(encoding="utf-8")))
        for route in next_routes
    )
    aiad_routes = files_below(Path("aiad/apps/web/app"), "route.ts") + files_below(Path("aiad/apps/web/app"), "route.js")
    aiad_methods = sum(
        len(NEXT_HANDLER_EXPORT.findall(route.read_text(encoding="utf-8")))
        for route in aiad_routes
    )
    counts = {
        "Athena Next.js pages": len(client_pages),
        "AIAD Next.js web": len(aiad_pages),
        "AIAD Next.js API": len(aiad_routes),
        "Athena Next.js API": len(next_routes),
        "Athena FastAPI": python_route_declarations("mia/athena/app/ai/src"),
        "Orchestrator FastAPI": python_route_declarations("mia/orchestrator"),
        "Trade Tracker FastAPI": python_route_declarations("mia/trade_tracker"),
        "Insight Data FastAPI": python_route_declarations("mia/insight_data"),
    }
    expected = {
        "Athena Next.js pages": 20,   # T-986: - /ux-designs
        "AIAD Next.js web": 1,
        "AIAD Next.js API": 1,
        "Athena Next.js API": 55,    # T-986: - three retired UX review routes. T-1141: + GET /api/shell/stream (top-bar WebSocket state)
        "Athena FastAPI": 133,   # T-977: + GET /broker/kite/orders, /broker/kite/orders/history (read-only). T-957: -1 POST /wealth/regime/classify (regime read from the Orchestrator). T-961: -3 duplicate /zerodha/live-prices, /refresh-snapshot, /market-state in holdings_controller
        "Orchestrator FastAPI": 140,   # T-1048: POST /api/orchestrator/links/adopt (record that a personal trade follows an idea plan; no order). T-1060: GET /api/orchestrator/ideas/why-quiet (read-only). T-1049: GET/POST /api/orchestrator/replay/alert-check, GET .../{session} (replay one recorded day). T-1021: GET /api/orchestrator/backtest/families (read-only). T-911: GET /api/orchestrator/alerts, POST /alerts/{alert_id}/ack (one alert service). T-977: /quote-tape/book (read-only); T-585: /api/orchestrator/health alias; T-870: /family-evidence; T-830: /paper-ledger (2)
        "Trade Tracker FastAPI": 26,  # T-494: POST /api/tracker/personal/positions/{id}/idea-link (the user links a trade to an idea). T-914: POST /api/tracker/personal/sync-request (read positions now after a Kite login)
        "Insight Data FastAPI": 35,   # T-777: instrument-master status + as-of; T-827: REPLAY service (3); T-895: -4 paper-bot tracker routes
    }
    assert counts == expected
    assert next_methods == 64
    assert aiad_methods == 2
    assert sum(expected[key] for key in ("Athena Next.js pages", "AIAD Next.js web")) == 21
    assert next_methods + aiad_methods + sum(expected[key] for key in (
        "Athena FastAPI", "Orchestrator FastAPI", "Trade Tracker FastAPI", "Insight Data FastAPI"
    )) == 400
    assert "| Athena Next.js pages | 20 |" in ledger
    assert "| Athena Next.js API | 0 pages | 64 across 55 route modules |" in ledger
    assert "| AIAD Next.js web | 1 page | 2 handlers across 1 route module |" in ledger
    for service, count in (
        ("Athena FastAPI", 133), ("Orchestrator FastAPI", 140),
        ("Trade Tracker FastAPI", 26), ("Insight Data FastAPI", 35),
    ):
        assert f"| {service} | — | {count} declarations |" in ledger
    assert "page/view" in ledger
    assert "Complete as part of the broker feature extraction" in ledger
    assert "All 10 route modules delegate to a shared controller and server service" in ledger
    assert "The migration remains incomplete: waves 3–6 are still open" in ledger
    assert "The migration is complete only when all 21 pages and all 399 declared HTTP handlers" in ledger
