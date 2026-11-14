"""T-2508 R2 (owner 31 Oct 2026; T-1981 / T-2498 privacy rule): every read the front door exposes is either private or
classified public, so a renamed or new private read can never become public by accident.

The browser reaches broker, ideas and trades through the whole-service proxies of core/web/lib/front-door-routes.json
(T-2681: `/api/<service>/<route>`, the service named once; ideas and trades own their /api/<service> namespace and get
the address unchanged, the broker gets it without the prefix). This walks every GET route those services define (FastAPI
decorators in their source, with an APIRouter prefix and module string constants resolved), turns each into the address
the browser uses (a keep_prefix service's routes outside its namespace, such as Docker's root /health, are not reachable
from the browser), and requires exactly one of:
  - a `private.refused` or (T-3383) `private.owner_only` pattern of the route table matches it (lib/owner-private.mjs
    answers 403 for anyone but the owner), or
  - it is listed in tests/ops/t2508_front_door_public_reads.json (a reviewed, non-personal read).
A route in none of them fails (add it to the public list only when it carries no personal trade, position, order,
holding or P&L; otherwise give it a private pattern). The list may not name a route that no longer exists or one a
private pattern already covers, and every web handler under /api/ must be classified there too.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTES = json.loads((ROOT / "core" / "web" / "lib" / "front-door-routes.json").read_text(encoding="utf-8"))
PUBLIC = json.loads((Path(__file__).with_name("t2508_front_door_public_reads.json")).read_text(encoding="utf-8"))
# the source folder of each whole-service proxy
SOURCES = {"broker": ROOT / "core" / "broker" / "src", "ideas": ROOT / "core" / "ideas", "trades": ROOT / "core" / "trades"}
READ_METHODS = {"get", "api_route", "websocket"}


def _const(node, names: dict[str, str]) -> str | None:
    """A string literal, a module/function string constant, or a + of them; None when not static."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _const(node.left, names), _const(node.right, names)
        return None if left is None or right is None else left + right
    return None


def _routes_of(path: Path, methods: set[str] = READ_METHODS) -> list[tuple[str, int, str | None]]:
    """(route path or None when not static, line, method) for every route decorator of `methods` in one file (GET-like
    by default)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: dict[str, str] = {}
    prefixes: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            value = _const(node.value, names)
            if value is not None:
                names[target] = value
            call = node.value
            if isinstance(call, ast.Call) and getattr(call.func, "id", getattr(call.func, "attr", "")) == "APIRouter":
                for kw in call.keywords:
                    if kw.arg == "prefix":
                        prefixes[target] = _const(kw.value, names) or ""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                continue
            method = deco.func.attr
            if method not in methods or not isinstance(deco.func.value, ast.Name):
                continue
            if method == "api_route":
                methods = next((kw.value for kw in deco.keywords if kw.arg == "methods"), None)
                listed = {getattr(e, "value", "") for e in getattr(methods, "elts", [])}
                if methods is not None and not ({"GET", "HEAD"} & {str(m).upper() for m in listed}):
                    continue
            if not deco.args:
                continue
            route = _const(deco.args[0], names)
            prefix = prefixes.get(deco.func.value.id, "")
            out.append((None if route is None else prefix + route, deco.lineno, method))
    return out


def browser_address(service: str, route: str) -> str | None:
    """The address the browser uses for one service route (T-2681), or None when the front door cannot reach it."""
    proxy = next(p for p in ROUTES["proxies"] if p["service"] == service)
    if proxy.get("keep_prefix"):
        return route if route.startswith(proxy["prefix"] + "/") else None
    return proxy["prefix"] + route


def service_routes(methods: set[str] = READ_METHODS) -> dict[str, list[tuple[str, str]]]:
    """service -> sorted (route, method) of its routes of `methods`, as the service mounts them."""
    found: dict[str, set[tuple[str, str]]] = {}
    unresolved = []
    for service, base in SOURCES.items():
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in rel or "/node_modules/" in rel:
                continue
            for route, line, method in _routes_of(path, methods):
                if route is None:
                    unresolved.append(f"{rel}:{line}")
                    continue
                found.setdefault(service, set()).add((route, method))
    assert not unresolved, f"route paths this guard cannot read (use a literal or a module constant): {unresolved}"
    return {k: sorted(v) for k, v in found.items()}


def service_reads() -> dict[str, list[str]]:
    """service -> sorted browser addresses of its GET routes (only the ones the front door reaches)."""
    reads: dict[str, set[str]] = {}
    for service, routes in service_routes().items():
        for route, _method in routes:
            address = browser_address(service, route)
            if address is not None:
                reads.setdefault(service, set()).add(address)
    return {k: sorted(v) for k, v in reads.items()}


def sample(template: str) -> str:
    """A concrete address for a route template: each {param} (or {param:path}) becomes a plain segment."""
    return re.sub(r"\{[^}]+\}", "x1", template)


REFUSED = [re.compile(r["pattern"]) for r in ROUTES["private"]["refused"]]
# T-3383 (compliance): trade ideas with levels, AI trade notes and sizing, refused for anyone but the owner
OWNER_ONLY = [re.compile(r["pattern"]) for r in ROUTES["private"]["owner_only"]]


def classify(address: str) -> str | None:
    if any(rx.search(address) for rx in REFUSED + OWNER_ONLY):
        return "refused"
    return None


def test_the_proxied_services_are_the_ones_walked():
    assert {p["service"] for p in ROUTES["proxies"]} == set(SOURCES)
    for service, base in SOURCES.items():
        assert base.is_dir(), service


def test_every_proxied_read_is_private_or_classified_public():
    reads = service_reads()
    assert sum(len(v) for v in reads.values()) > 150, reads   # the walk found the services' routes
    public = set(PUBLIC["public_reads"])
    unclassified = []
    for service, addresses in reads.items():
        for template in addresses:
            if classify(sample(template)) is None and template not in public:
                unclassified.append(template)
    assert not unclassified, ("a front-door read that is neither private (front-door-routes.json private) nor listed "
                              "public (tests/ops/t2508_front_door_public_reads.json):\n" + "\n".join(unclassified))


def test_the_public_list_names_only_live_non_private_reads():
    reads = {t for v in service_reads().values() for t in v}
    stale = sorted(t for t in PUBLIC["public_reads"] if t not in reads)
    assert not stale, f"public reads that are no longer routes: {stale}"
    shadowed = sorted(t for t in PUBLIC["public_reads"] if classify(sample(t)))
    assert not shadowed, f"listed public but matched by a private pattern: {shadowed}"
    assert len(PUBLIC["public_reads"]) == len(set(PUBLIC["public_reads"]))


def test_the_personal_reads_are_private_at_their_new_addresses():
    """The reads T-1981 / T-2498 made private, at their T-2508 R2 addresses (never weaker than before the rename)."""
    reads = {t for v in service_reads().values() for t in v}
    must_refuse = ["/api/trades/personal/positions", "/api/trades/personal/closed",
                   "/api/trades/personal/day", "/api/trades/personal/prices",
                   "/api/trades/personal/view",   # T-3271: the Trades page's one prepared read (analytics went with the old page)
                   "/api/trades/manual-trades",
                   "/api/trades/personal/strategies", "/api/trades/personal/strategies/{strategy_id}",   # T-3525
                   "/api/trades/personal/strategy-workbench",   # T-3527: your strategies' payoff, Greeks, stress, margin
                   "/api/trades/risk-day", "/api/ideas/risk-day", "/api/ideas/risk-budget",
                   "/api/ideas/backtest/go-live/presses",   # T-2873: the owner go-live button's press record
                   "/api/ideas/alerts/delivery",   # T-3102: which of the owner's alerts reached his Chrome
                   "/api/ideas/setup-test/form", "/api/ideas/setup-test/setups", "/api/ideas/setup-test/runs",
                   "/api/ideas/setup-test/runs/{run_id}", "/api/ideas/setup-test/compare",   # T-3103: the owner's setups and results
                   "/api/ideas/setup-test/chart", "/api/ideas/setup-test/named"]   # T-3129, T-3125: its charts and named setups
    for address in must_refuse:
        assert address in reads, address   # still a route at this address
        assert classify(address) == "refused", address
    for address in ["/api/broker/portfolio/holdings", "/api/broker/orders", "/api/broker/zerodha/positions",
                    "/api/broker/zerodha/holdings", "/api/broker/zerodha/orders", "/api/broker/zerodha/margins",
                    "/api/broker/zerodha/profile", "/api/ideas/personal/summary"]:
        assert classify(address) == "refused", address
    # the T-1981 mixed reads (T-3266: the Desk view; owner 9 Nov: the selected idea's case): served stripped before
    # T-3383, refused whole since (each is an idea read)
    for address in ["/api/ideas/monitor", "/api/ideas/inbox", "/api/ideas/alerts",
                    "/api/ideas/alerts/history", "/api/ideas/day-review",
                    "/api/ideas/desk/view", "/api/ideas/desk/idea/E1"]:
        assert classify(address) == "refused", address
    # no old spelling is left in the rule (an old prefix would match nothing and hide a gap)
    blob = json.dumps(ROUTES["private"])
    for old in ("mia-backend", "/api/orchestrator", "/api/tracker", "/api/ideas/api/", "/api/trades/api/", "/api/broker/broker/"):
        assert old not in blob, old


def test_every_web_api_handler_is_classified():
    handlers = {h["path"] for h in ROUTES["handlers"]}
    assert handlers == set(PUBLIC["handlers"]), (sorted(handlers - set(PUBLIC["handlers"])),
                                                 sorted(set(PUBLIC["handlers"]) - handlers))


def test_ideas_ai_notes_and_sizing_are_owner_only():
    """T-3383 (compliance: owner 30 Oct no public broadcast; SEBI RA review 12 Nov): a tester or viewer sees ops and
    data, never a trade idea with its levels, an AI trade note or sizing. Each of these was a public read before."""
    reads = {t for v in service_reads().values() for t in v}
    owner_only = ["/api/ideas/list", "/api/ideas/list/top", "/api/ideas/list/index-near-misses",
                  "/api/ideas/list/{idea_id}/chart", "/api/ideas/list/{idea_id}/process", "/api/ideas/list/{idea_id}/review",
                  "/api/ideas/next-up", "/api/ideas/premarket-plan", "/api/ideas/premarket-plan/watchlist-live",
                  "/api/ideas/signals", "/api/ideas/signal-engine", "/api/ideas/scanner", "/api/ideas/events",
                  "/api/ideas/evidence/{decision_id}", "/api/ideas/evidence/{decision_id}/image", "/api/ideas/history",
                  "/api/ideas/paper-trades", "/api/ideas/paper-today", "/api/ideas/paper-ledger/sessions/{session}",
                  "/api/ideas/performance/records",
                  "/api/ideas/desk/ai/explain", "/api/ideas/ai-validations", "/api/ideas/ask/evidence",   # AI notes
                  "/api/ideas/option-guide",   # sizing: the strike and its fit to the day budget
                  "/api/trades/active", "/api/trades/paper-log",
                  "/api/broker/wealth/recommendations", "/api/broker/wealth/recommendations/{symbol}",
                  "/api/broker/wealth/signals/feedback", "/api/broker/tickers/alerts", "/api/broker/tickers/crossovers",
                  "/api/broker/tickers/{symbol}/analysis"]
    for address in owner_only:
        assert address in reads, address   # still a route at this address
        assert classify(sample(address)) == "refused", address
    # ops and data stay open to a tester
    for address in ["/api/ideas/list/status", "/api/ideas/list/stock-profiles", "/api/ideas/list/why-quiet",
                    "/api/ideas/operations/board", "/api/ideas/market/indices", "/api/ideas/options",
                    "/api/ideas/backtest/view/families", "/api/broker/zerodha/chart/view", "/api/broker/news",
                    "/api/trades/performance", "/api/ideas/health"]:
        assert classify(address) is None, address
