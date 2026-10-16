"""T-236 (R-082): static checks of the Session outcomes panel. Behaviour (stable rows, expand, states, phone layout) is exercised
in a real browser by tests/e2e/outcomes-ui.cjs against SIMULATED fixtures. Nothing here touches Kite, the engine or any order API."""
from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CLIENT_LIB = Path(__file__).resolve().parents[2] / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_panel_is_mounted_last_loaded_served_and_phone_proxied():
    html = read("index.html")
    assert 'id="outcomes-panel"' in html and '<script src="/outcomes-panel.js"></script>' in html
    assert html.index('id="outcomes-panel"') > html.index('id="scanner-panel"')
    assert html.index('id="outcomes-panel"') > html.index("NIFTY day replay")           # bottom of the page
    assert html.index('id="outcomes-panel"') < html.index("<!-- /app -->")
    assert "'outcomes-panel.js'" in CLIENT_LIB.read_text(encoding="utf-8")
    api = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert "'outcomes-panel'" in api and "build_session_outcomes_router(idea_store, " in api   # T-861: + the Tracker URL


def test_panel_is_display_only_and_same_origin():
    js = read("outcomes-panel.js")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "document.write", ":8005", "kite.", "place_order", "modify_order",
                   "cancel_order", "createChart(", "sessionStorage", "indexedDB"):
        assert banned not in js, banned
    assert "const API = '/api/orchestrator/session-outcomes';" in js
    assert len(re.findall(r"\bfetch\(", js)) == 1 and "fetch(`${API}?date=" in js
    assert "not available in this build" in js
    assert set(re.findall(r"(?:pref|setPref)\('([^']+)'", js)) == {"outcomes-open"}
    assert "POLL_MS = 30000" in js and "document.hidden" in js
    assert "excluded from the totals" in js and "PROV_HELP" in js


def test_css_block_present_with_phone_layout():
    css = read("dashboard.css")
    assert ".oc-panel" in css and ".oc-simrow" in css and ".oc-missing" in css
    assert css.index(".oc-panel") > css.index(".pk-panel")                              # appended after the existing blocks
    assert "@media (max-width: 480px)" in css[css.index(".oc-panel"):]
