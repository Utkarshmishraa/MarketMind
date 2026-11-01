import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "docs/ARCHITECTURE.md"   # T-2529: the ledger is section 12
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
    client_pages = files_below(Path("core/web/app"), "page.jsx")
    next_routes = files_below(Path("core/web/app/api"), "route.js")
    next_methods = sum(
        len(NEXT_HANDLER_EXPORT.findall(route.read_text(encoding="utf-8")))
        for route in next_routes
    )
    counts = {
        "Web Next.js pages": len(client_pages),
        "Web Next.js API": len(next_routes),
        "Server FastAPI": python_route_declarations("core/broker/src"),
        "Orchestrator FastAPI": python_route_declarations("core/ideas"),
        "Trade Tracker FastAPI": python_route_declarations("core/trades"),
        "Insight Data FastAPI": python_route_declarations("core/market_data"),
    }
    expected = {
        "Web Next.js pages": 15,   # T-1398: + /ui-fixture (the one-layout component check page, FIXTURE data); T-1403: + /news, - /ai and /ai/news (next.config redirects). T-1225: - /chat (now a next.config redirect). 22 Oct (T-1217/T-1223): - /news, + /ai, + /ai/news. T-986: - /ux-designs. 21-22 Oct retirement: - /audit, /batches, /ledger-maintenance, /session, /settings
        "Web Next.js API": 9,    # T-1981 (26 Oct): + GET /api/private-read/[...path] (mixed ideas reads stripped of the owner's trades for a tester). T-1209 (25 Oct): - GET /api/zerodha/prices/stream (the browser opens the /api/broker rewrite). T-1166: - GET /api/data-sources (the source selector is gone). T-1697: + GET /api/shell/health (the System pill's lean board view). T-1283: + GET /api/development/board (lean board rows). T-1208: - /api/shell/context and /api/market-insight/context (the Orchestrator's config/context read), + /api/shell/machine. T-1190: + /api/service-write/[backend]/[...path] (browser writes get the service token server-side). T-986: - three retired UX review routes. T-1141: + GET /api/shell/stream (top-bar WebSocket state). 21-22 Oct retirement: - 47 unused route modules
        "Server FastAPI": 121,   # T-2518 (31 Oct): - GET /broker/kite/order-margin (moved to market-data). T-2509 (31 Oct): + GET /broker/kite/order-margin (Kite's margin calculation, owner-approved; no order). T-2455 (30 Oct): - 6 /wealth/backtest/calibrat* routes (POST calibrate, GET calibration/current, GET calibration/profiles, POST profiles/{profile}/activate, GET calibration/history, POST history/{id}/restore; the old signal calibration stack, no web caller, deleted; fixed parameters now in services/signal_params.py). T-2452 (30 Oct): - POST /wealth/backtest/run, GET /wealth/backtest/runs, GET /wealth/backtest/runs/{run_id} (the old daily engine behind Backtest > Run a test, deleted; the real backtest is backtest). T-2444 (30 Oct): + GET /development/summary (the Dev board first view: few rows, true counts, closed per day; read-only). T-2149 (29 Oct): - POST /knowledge/sync, GET /knowledge/sync/status (the retired server knowledge republish; AIAD owns knowledge). T-1770 (24 Oct): + POST /broker/kite/trade-journal/capture (the GET reads stored fills only). T-1221: + GET /ai/model, POST /ai/model/warm (relay to AIAD). 21-22 Oct retirement: -5 (/fno/risk-gate, /broker/kite/ws-status, /ws-start, /zerodha/holdings/manual/import, /tickers/opportunities). T-977: + GET /broker/kite/orders, /broker/kite/orders/history (read-only). T-957: -1 POST /wealth/regime/classify (regime read from the Orchestrator). T-961: -3 duplicate /zerodha/live-prices, /refresh-snapshot, /market-state in holdings_controller
        "Orchestrator FastAPI": 152,   # T-2525 (31 Oct): - GET /api/ideas/alerts/{decision_id}/chart, - GET /api/ideas/chart-data (no caller). T-2430 (31 Oct): + GET /api/ideas/ui-prefs/switches, POST .../switches/{name} (the owner's live option-bar switches; the POST behind the service token and the owner marker). T-2509 (31 Oct): + GET/POST /api/ideas/ui-prefs/day-loss (your warning-only daily-loss limit; the POST behind the service token). T-2450 (30 Oct): + GET /api/ideas/ask/evidence, POST /api/ideas/ask (Ask MarketMind). T-2443 (30 Oct): + GET /api/operations/reliability (System daily reliability numbers). T-2435 (30 Oct): + GET /api/ideas/outside-calls/search, GET .../outside-calls/watchlist, POST .../outside-calls/{call_id}/mark (your watchlist; the POST behind the service token). T-2144 (30 Oct): - 5 routes of the retired NIFTY engine (GET /api/ideas/decision, /market/nifty, /breadth, /providers, GET /api/providers/insight/market/indices). T-2218 (30 Oct): + GET /api/ideas/outside-calls, POST .../outside-calls/parse, POST .../outside-calls (pasted outside calls on paper; the POST behind the service token). T-2284 (29 Oct): + POST/GET /api/ideas/ban-list/mwpl (NSE Clearing MWPL levels pushed by the combined_oi job; summary read). T-2144 (29 Oct): - 7 uncalled old NIFTY-engine routes (POST /replay/kite, POST /replay/day, POST /refresh, GET /signals shadowed by the signal gateway, GET /setup, GET /explanation/{id}, GET /explanation/{id}/ai). T-2122 (28 Oct): - GET /api/ideas/release (the NIFTY ALERT release gates). T-2124 (29 Oct): + GET /api/operations/data-collection (System › Health Data collection, read-only). T-2037 (26 Oct): + POST /api/ideas/alerts/dismiss (clear alerts, kept in history). T-1392 (25 Oct): + 4 Test-a-day routes (GET/POST /api/ideas/test-day/runs, GET .../{id}/report, GET .../{id}/desk), - 3 /replay/alert-check (T-1049 runner) and - 2 /replay/ideas (POST, GET report) retired. T-1346 (25 Oct): + GET /api/ideas/alert-review/candidates, POST .../alert-review/ideas (owner ideas, service token). T-1645 (24 Oct): - 15 static routes of the deleted old Desk page. T-1680 (24 Oct): + the fixture app route in ideas/tests/test_t1680_list_reads.py (the counter reads test files too). T-1661 (24 Oct): + GET /api/operations/slow (dev perf capture), + the fixture app route in ideas/tests/test_t1661_slow_api.py. T-1208 (24 Oct): + GET /api/ideas/config-context (the web's one config/context read). T-1657 (24 Oct): + GET /api/ideas/ideas/{idea_id}/process (the Desk form reads the notes and the vocabulary). T-494 (24 Oct): + POST /api/ideas/ideas/{idea_id}/process (the process journal's writer). T-1565 (24 Oct): + the fixture app route in ideas/tests/test_t1565_list_deltas.py (the counter reads test files too). T-1594 (24 Oct): + GET /api/ideas/day-review, POST .../day-review/feedback (owner marks, service token), GET .../day-review/families. T-1575 (24 Oct): - GET /documentation/{document_id} (no caller). T-1519 (23 Oct): + GET/POST /api/system/restart (System › Health asks the host watchdog for one restart). T-1516 (23 Oct): + GET /api/operations/storage (System › Storage, read-only). T-1398 (23 Oct): + GET /ui-tokens.css, /ui-layout.js, /ui-core/{name} (Desk static one-layout files, allow-listed names). 22 Oct: + GET /api/ideas/alert-review/board (T-1343 flaw board), + GET /api/ideas/personal/day-review (T-1323 evening review), + GET /api/ideas/strategy-register (T-1231), + GET /api/operations/board (T-1216), + 6 user-strategy routes (T-1245). 21-22 Oct retirement: - /_cancelled, /engine-strip.js. T-1048: POST /api/ideas/links/adopt (record that a personal trade follows an idea plan; no order). T-1060: GET /api/ideas/ideas/why-quiet (read-only). T-1049: GET/POST /api/ideas/replay/alert-check, GET .../{session} (replay one recorded day). T-1021: GET /api/ideas/backtest/families (read-only). T-911: GET /api/ideas/alerts, POST /alerts/{alert_id}/ack (one alert service). T-977: /quote-tape/book (read-only); T-585: /api/ideas/health alias; T-870: /family-evidence; T-830: /paper-ledger (2)
        "Trade Tracker FastAPI": 28,  # T-2241 (29 Oct): + GET /api/trades/personal/trades/{trade_id} (one closed trade's full file; the list is lean). T-1915 (25 Oct): + GET /api/trades/settings-effective (the live policy check). T-494: POST /api/trades/personal/positions/{id}/idea-link (the user links a trade to an idea). T-914: POST /api/trades/personal/sync-request (read positions now after a Kite login)
        "Insight Data FastAPI": 38,   # T-2518 (31 Oct): + GET /api/kite/order-margin (Kite's margin calculation, moved from the server; no order). T-1955 (30 Oct): + GET /api/market/option-context/{symbol} (ideas' one market-context read). T-1554 (25 Oct): + GET /api/account/{name}, GET /api/diagnostics/kite (gateway account reads). T-1166 (24 Oct): - GET/POST /api/sources (the data-source selector). T-1566 (24 Oct): + GET /api/market/option-chain-symbols. T-777: instrument-master status + as-of; T-827: REPLAY service (3); T-895: -4 paper-bot tracker routes
    }
    assert counts == expected
    assert next_methods == 12   # T-1981: + GET /api/private-read/[...path]. T-1209: - GET /api/zerodha/prices/stream. T-1166: - GET /api/data-sources. T-1697: + GET /api/shell/health. T-1283: + GET /api/development/board. T-1208: - 2 config GETs, + GET /api/shell/machine. T-1575: - POST /api/data-sources (no caller). T-1190: + POST/PUT/PATCH/DELETE of the service-write proxy
    # T-1225 (owner 22 Oct): the AIAD web app is retired; AIAD serves no page (tests/ops/architecture guard)
    assert not (ROOT / "ai" / "apps").exists()
    assert next_methods + sum(expected[key] for key in (
        "Server FastAPI", "Orchestrator FastAPI", "Trade Tracker FastAPI", "Insight Data FastAPI"
    )) == 351   # T-2518: GET /broker/kite/order-margin moved to market-data GET /api/kite/order-margin (total unchanged). T-2525: - the uncalled ideas alert chart and chart-data. T-2430: + GET/POST /api/ideas/ui-prefs/switches. T-2509: + GET /broker/kite/order-margin, + GET/POST /api/ideas/ui-prefs/day-loss. T-2455: - 6 retired signal calibration routes. T-2450: + 2 Ask MarketMind routes. T-2443: + GET /api/operations/reliability. T-2452: - 3 old daily-engine backtest routes. T-2444: + GET /development/summary. T-2435: + 3 watchlist routes. T-2144 (30 Oct): - 5 retired NIFTY-engine routes. T-2218: + 3 outside-call routes. T-1955: + GET /api/market/option-context/{symbol}. T-2284: + POST/GET /api/ideas/ban-list/mwpl. T-2241: + GET /api/trades/personal/trades/{trade_id}. T-2144: - 7 uncalled old NIFTY-engine routes. T-2149: - POST /knowledge/sync, - GET /knowledge/sync/status. T-2122: - GET /api/ideas/release. T-2124: + GET /api/operations/data-collection. T-1981: + GET /api/private-read/[...path]. T-2037: + POST /api/ideas/alerts/dismiss. T-1915: + GET /api/trades/settings-effective. T-1392: + 4 Test-a-day routes, - 5 retired replay runner routes. T-1346: + 2 alert-review candidate routes. T-1554: + 2 market-data gateway reads. T-1209: - GET /api/zerodha/prices/stream. T-1770: + POST /broker/kite/trade-journal/capture. T-1166: - GET /api/data-sources, - GET/POST /api/sources. T-1645: - 15 old Desk static routes. T-1680: + 1 test fixture route. T-1697: + GET /api/shell/health. T-1283: + GET /api/development/board. T-1661: + GET /api/operations/slow, + 1 test fixture route. T-1208: + GET /api/ideas/config-context, - 2 web config GETs, + GET /api/shell/machine. T-1657: + GET /ideas/{idea_id}/process. T-494: + POST /ideas/{idea_id}/process. T-1565: + 1 test fixture route. T-1594: + 3 Day review routes. T-1575: - /documentation, - POST /api/data-sources. T-1566: + GET /api/market/option-chain-symbols. T-1519: + GET/POST /api/system/restart. T-1516: + GET /api/operations/storage. T-1398: + 3 Desk static one-layout routes. 22 Oct: + GET /api/ideas/alert-review/board (T-1343). + GET /api/ideas/personal/day-review (T-1323). T-1221: + 2 server /ai/model relay routes. T-1190: + 4 service-write proxy handlers. 22 Oct: + 8 ideas routes (strategy register, ops board, user strategies); T-1225: - 2 AIAD web handlers
    assert "| Web Next.js pages | 15 |" in ledger
    assert "| Web Next.js API | 0 pages | 12 across 9 route modules |" in ledger
    assert "AIAD Next.js" not in ledger
    for service in (
        "Server FastAPI", "Orchestrator FastAPI", "Trade Tracker FastAPI", "Insight Data FastAPI",
    ):
        # The ledger must match the route inventory above, not a second set of old counts.
        assert f"| {service} | — | {expected[service]} declarations |" in ledger
    assert "page/view" in ledger
    assert "Complete as part of the broker feature extraction" in ledger
    assert "All 10 route modules delegate to a shared controller and server service" in ledger
    assert "The migration remains incomplete: waves 3–6 are still open" in ledger
    assert "The migration is complete only when all 15 pages and all 351 declared HTTP handlers" in ledger
