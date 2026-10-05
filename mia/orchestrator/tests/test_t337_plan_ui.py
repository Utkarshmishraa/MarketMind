"""T-337: static checks of the "Today's game plan" panel. Behaviour is exercised in a real browser by tests/e2e/plan-ui.cjs."""
from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CLIENT_LIB = Path(__file__).resolve().parents[2] / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_panel_is_mounted_loaded_served_and_phone_proxied():
    html = read("index.html")
    assert 'id="plan-panel"' in html and '<script src="/plan-panel.js"></script>' in html
    assert html.index("/ideas-view.js") < html.index("/plan-panel.js")
    assert "'plan-panel.js'" in CLIENT_LIB.read_text(encoding="utf-8")
    api = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert "'plan-panel'" in api and "build_premarket_plan_router" in api


def test_panel_is_display_only_same_origin_and_stores_nothing():
    js = read("plan-panel.js")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "document.write", ":8005", "kite.", "place_order", "modify_order",
                   "cancel_order", "localStorage", "sessionStorage", "indexedDB"):
        assert banned not in js, banned
    assert "const API = '/api/orchestrator/premarket-plan';" in js
    assert set(re.findall(r"fetch\(([^,)]+)", js)) == {"MODE_API", "API"}
    assert "Decision support - not orders" in js and "POLL_MS = 60000" in js and "document.hidden" in js
    assert "not available in this build" in js
    assert "active.before(root)" in js                                       # mounted above Active trades
    assert "9 * 60 + 15" in js and "PRE_OPEN" in js                          # open by default only before 09:15 IST


def test_css_block_present_and_phone_layout():
    css = read("dashboard.css")
    assert ".pl-panel" in css and ".pl-null" in css and "max-width: 700px" in css and "prefers-reduced-motion" in css
