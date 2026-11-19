"""T-2681 (owner 2 Nov 2026: "check all such apis where there is repetition and remove them"): a browser address names
its service once, /api/<service>/<route>.

Before, the front door dropped /api/<service> and ideas and trades mounted their routes under /api/<service> again, so
the browser called /api/ideas/api/ideas/status, /api/ideas/api/operations/slow, /api/trades/api/trades/personal/positions
and /api/broker/broker/kite/positions. Now ideas and trades get the address unchanged (`keep_prefix` in
core/web/lib/front-door-routes.json) and their other roots moved into their namespace (/api/operations,
/api/system, /api/market, /api/providers -> /api/ideas/...; /api/equity-ideas moved too, then T-1044 deleted it); the broker's
/broker/{kite,accounts,active} routes lost their repeated /broker.

This test maps every route of broker, ideas and trades back to the address the browser used before the change and
checks that its access class is unchanged: refused to anyone but the owner, served stripped, or neither (reads), and
whether a viewer may send it (writes). The old rules are frozen here as they stood on develop 468d1069b; the new ones
are read from the live route table and core/web/lib/service-write-routes.js.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import test_t2508_front_door_privacy as guard

ROOT = Path(__file__).resolve().parents[2]
ROUTES = json.loads((ROOT / "core" / "web" / "lib" / "front-door-routes.json").read_text(encoding="utf-8"))
WRITE_METHODS = {"post", "put", "patch", "delete"}

# the rules before T-2681 (develop 468d1069b): front-door-routes.json "private" and service-write-routes.js
OLD_REFUSED = [re.compile(p) for p in (
    r"^/api/trades/api/trades/(?:personal|analytics|manual-trades|risk-day)(?:/|$)",
    r"^/api/ideas/api/ideas/(?:personal|risk-day|risk-budget)(?:/|$)",
    r"^/api/ideas/api/ideas/desk/ai/debrief(?:/|$)",
    r"^/api/ideas/api/ideas/signal-plan(?:/|$)",   # 5 Nov: made owner-only after the move (T-2792 held-contract plan)
    r"^/api/ideas/api/ideas/backtest/go-live(?:/|$)",   # 6 Nov: new, owner-only from the start (T-2873 go-live presses)
    r"^/api/ideas/api/ideas/ideas/why-quiet/day(?:/|$)",   # 6 Nov: new, owner-only from the start (T-3111: names the owner's trades)
    r"^/api/ideas/api/ideas/backtest/view/my-strategies(?:/|$)",   # 7 Nov: new, owner-only from the start (T-3144 names the owner's strategies; T-3273: its prepared tab)
    r"^/api/ideas/api/ideas/setup-test(?:/|$)",   # 6 Nov: new, owner-only from the start (T-3103 Test a setup)
    r"^/api/ideas/api/ideas/alerts/delivery(?:/|$)",   # 6 Nov: new, owner-only from the start (T-3102 Chrome notification record)
    r"^/api/ideas/api/ideas/(?:jump-risk|companies)(?:/|$)",   # 17 Nov: new, owner-only from the start (T-3801 Research > Jump risk and Companies)
    r"^/api/ideas/api/ideas/mood(?:/|$)",   # 17 Nov: new, owner-only from the start (T-3747 the market mood, its four reads)
    r"^/api/ideas/api/ideas/strategy-basket(?:/|$)",   # 19 Nov: new, owner-only from the start (T-4070 the owner's basket of Strategy ideas)
    r"^/api/ideas/api/ideas/pretrade(?:/|$)",   # 18 Nov: new, owner-only from the start (T-3757 the check before you trade carries today's Room)
    r"^/api/ideas/api/ideas/channel(?:-ideas|-report)?(?:/|$)",   # 19 Nov: new, owner-only from the start (T-4238 the studied channel's ideas and the extension's calls)
    r"^/api/ideas/api/ideas/(?:changes|brief)(?:/|$)",   # 20 Nov: new, owner-only from the start (T-3755 what changed: lines on the owner's own open positions; T-3750 the briefs, from the owner-only plan)
    r"^/api/ideas/api/ideas/(?:opportunities|day-type|coverage-matrix)(?:/|$)",   # 20 Nov: new, owner-only from the start (T-3765 / T-3761 / T-3721: the opportunity board, the day-type call, Research > Coverage)
    r"^/api/ideas/api/ideas/paper-capital(?:/|$)",   # 19 Nov: new, owner-only from the start (the paper ledger replayed on 1-5 lakh: a position-size read)
    r"^/api/ideas/api/operations/logs(?:/|$)",   # 12 Nov: new, owner-only from the start (T-3414 every service's log lines)
    r"^/api/ideas/api/system/kite-api(?:/|$)",   # 12 Nov: new, owner-only from the start (T-3418 the Kite API list and its switches)
    r"^/api/broker/zerodha/chart/view/mine(?:/|$)",   # 8 Nov: new, owner-only from the start (T-3272: the chart view with the owner's fills)
    r"^/api/broker/(?:portfolio|orders)(?:/|$)",
    r"^/api/broker/zerodha/(?:positions|holdings|orders|trades|margins|funds|profile|portfolio-analysis|portfolios)(?:/|$)",
    r"^/api/broker/broker/kite/(?:positions|orders|trades|trade-journal|margins|gtts)(?:/|$)",
    r"^/api/broker/(?:finance|wealth/portfolio|ws/portfolio)(?:/|$)",
    # 14 Nov: T-3383 (compliance) made trade ideas, AI trade notes and sizing owner-only, at their old spellings
    r"^/api/ideas/api/ideas/(?:desk/ai|ai-validations|ask|next-up|premarket-plan|signals|signal-engine|scanner|events"
    r"|evidence|history|paper-trades|paper-today|option-guide|paper-ledger/sessions|performance/records)(?:/|$)",
    r"^/api/ideas/api/ideas/ideas(?:/(?!(?:status|stock-profiles|why-quiet)(?:/|$))[^/]+(?:/.*)?)?$",
    r"^/api/trades/api/trades/active(?:/|$)", r"^/api/trades/api/trades/trades(?:/|$)",
    r"^/api/trades/api/trades/dry-run(?:/|$)",   # 19 Nov: new (T-4130), owner-only from the start (the owner's dry-run orders and their simulated results)
    r"^/api/broker/news/drishti(?:/|$)",   # 19 Nov: new (T-4119), owner-only from the start (the Drishti news view, a licensed feed)
    r"^/api/broker/(?:wealth/(?:recommendations|signals)|tickers/(?:alerts|crossovers|[^/]+/analysis))(?:/|$)",
)]
# 8 Nov: + desk/view, new and served stripped from the start (T-3266: the Desk's one prepared read holds the owner's
# open positions, so a tester gets it with every personal row removed). Owner 9 Nov: + desk/idea, the selected idea's case,
# stripped from the start (its sizing reads the owner's account; an owner's own setup is removed whole).
# 14 Nov: T-3383 refuses every one of them whole (each is an idea read), so their class is now "refused"
OLD_STRIPPED = re.compile(r"^/api/ideas/api/ideas/((?:monitor|inbox|alerts|alerts/history|session-outcomes|day-review|desk/view|desk/idea)"
                          r"(?:/[^/]+)?)$")
# owner 16 Nov 2026: the idea asks left the list (T-3383 had refused them to a viewer; they stay with the owner)
OLD_VIEW_ONLY = re.compile(r"/(?:knowledge/ask|broker/kite/complete)$")
OLD_PREFIX = {"broker": "/api/broker", "ideas": "/api/ideas", "trades": "/api/trades"}

# T-2681's moves inside the services: new own path -> the own path before
MOVED = {
    # owner 2 Nov ("still /api/ideas/api/ideas/ideas - find similar duplication and fix"): the last repeats went too
    "ideas": [(r"^/api/ideas/list(/|$)", r"/api/ideas/ideas\1"),
              (r"^/api/ideas/(operations|system|providers)(/|$)", r"/api/\1\2"),
              (r"^/api/ideas/market/(indices|quotes)$", r"/api/market/\1"),
              (r"^/api/ideas/health/(live|ready)$", r"/health/\1")],
    "trades": [(r"^/api/trades/paper-log$", r"/api/trades/trades"),
               (r"^/api/trades/personal/closed(/|$)", r"/api/trades/personal/trades\1"),
               (r"^/api/trades/health/(live|ready)$", r"/health/\1")],
    "broker": [(r"^/(kite|accounts|active)(/|$)", r"/broker/\1\2")],
}


def repeats(service: str, address: str) -> bool:
    """True when the address after /api/<service> has a segment `api` or the service's own name, at any depth."""
    return bool({"api", service} & set(address[len(OLD_PREFIX[service]):].split("/")))


def old_route(service: str, route: str) -> str:
    for new, old in MOVED[service]:
        if re.search(new, route):
            return re.sub(new, old, route)
    return route


def old_address(service: str, route: str) -> str:
    """Before T-2681 the front door dropped the prefix for every service: address = prefix + own path."""
    return OLD_PREFIX[service] + old_route(service, route)


def old_read_class(address: str) -> str:
    if any(rx.search(address) for rx in OLD_REFUSED):
        return "refused"
    return "refused" if OLD_STRIPPED.match(address) else "open"


def new_read_class(address: str) -> str:
    return guard.classify(address) or "open"


def new_view_only_rule() -> re.Pattern:
    source = (ROOT / "core" / "web" / "lib" / "service-write-routes.js").read_text(encoding="utf-8")
    regex = re.search(r"const VIEW_ONLY_ALLOWED = /(.+)/;", source).group(1)
    return re.compile(regex.replace(r"\/", "/"))


def test_no_address_repeats_its_service_name():
    """No exceptions: the idea list is /api/ideas/list/*, the paper-trade log /api/trades/paper-log and the closed
    personal legs /api/trades/personal/closed (they were /api/ideas/ideas/*, /api/trades/trades and
    /api/trades/personal/trades)."""
    checked = 0
    for service, routes in guard.service_routes(guard.READ_METHODS | WRITE_METHODS).items():
        for route, _method in routes:
            address = guard.browser_address(service, route)
            if address is None:
                continue
            assert address.startswith(OLD_PREFIX[service] + "/") and not repeats(service, address), address
            checked += 1
    assert checked > 250, checked


def test_the_repeat_rule_catches_a_repeat_at_any_depth():
    for service, address in (("ideas", "/api/ideas/ideas"), ("ideas", "/api/ideas/x/api/y"),
                             ("trades", "/api/trades/personal/trades/{position_id}"),
                             ("broker", "/api/broker/kite/broker")):
        assert repeats(service, address), address
    assert not repeats("ideas", "/api/ideas/list/{idea_id}/review")
    assert not repeats("trades", "/api/trades/personal/holdings/at-open")


def test_every_read_keeps_its_access_class():
    checked = 0
    for service, routes in guard.service_routes().items():
        for route, _method in routes:
            new = guard.browser_address(service, route)
            if new is None:
                continue
            old = old_address(service, route)
            assert old_read_class(guard.sample(old)) == new_read_class(guard.sample(new)), (old, new)
            checked += 1
    assert checked > 180, checked


def test_the_personal_reads_moved_with_their_rule():
    pairs = {"/api/trades/api/trades/personal/positions": "/api/trades/personal/positions",
             "/api/ideas/api/ideas/risk-budget": "/api/ideas/risk-budget",
             "/api/broker/broker/kite/positions": "/api/broker/kite/positions",
             "/api/broker/broker/kite/margins": "/api/broker/kite/margins",
             "/api/ideas/api/ideas/monitor": "/api/ideas/monitor",
             "/api/trades/api/trades/personal/trades": "/api/trades/personal/closed"}
    for old, new in pairs.items():
        assert old_read_class(old) == new_read_class(new) != "open", (old, new)
        assert new_read_class(old) == "open"   # the old spelling is not a route any more (no alias)


def test_every_write_keeps_its_viewer_rule():
    view_only = new_view_only_rule()
    checked = 0
    for service, routes in guard.service_routes(WRITE_METHODS).items():
        for route, _method in routes:
            new = guard.browser_address(service, route)
            if new is None:
                continue
            old_own = old_route(service, route)
            old_forms = [OLD_PREFIX[service] + old_own, f"/api/service-write/{service}{old_own}"]
            rest = new[len(OLD_PREFIX[service]):]
            new_forms = [new, f"/api/service-write/{service}{rest}"]
            allowed_before = {bool(OLD_VIEW_ONLY.search(p)) for p in old_forms}
            allowed_now = {bool(view_only.search(p)) for p in new_forms}
            assert len(allowed_before) == 1 and allowed_before == allowed_now, (old_forms, new_forms)
            checked += 1
    assert checked > 50, checked


def test_the_front_door_forwards_each_service_its_own_path():
    proxies = {p["service"]: p for p in ROUTES["proxies"]}
    assert proxies["ideas"].get("keep_prefix") is True and proxies["trades"].get("keep_prefix") is True
    assert not proxies["broker"].get("keep_prefix")
