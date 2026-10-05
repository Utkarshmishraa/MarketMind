"""T-333 (R-098): static checks of the "Observed signals (observe-only)" board. Behaviour (stable rows, hover-freeze, filters, dock
level lines, phone layout) is exercised in a real browser by tests/e2e/observed-ui.cjs against SIMULATED fixtures.
Nothing here touches Kite, the engine or any order API."""
from __future__ import annotations

import re
from pathlib import Path

ORCH = Path(__file__).resolve().parents[1]
DASHBOARD = ORCH / "dashboard"
CLIENT_LIB = ORCH.parent / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_panel_is_mounted_under_picks_loaded_served_and_phone_proxied():
    html = read("index.html")
    assert 'id="observed-panel"' in html and '<script src="/observed-panel.js"></script>' in html
    assert html.index('id="picks-panel"') < html.index('id="observed-panel"')
    assert html.index("/ideas-view.js") < html.index("/picks-panel.js") < html.index("/observed-panel.js")
    assert "'observed-panel.js'" in CLIENT_LIB.read_text(encoding="utf-8")
    api = (ORCH / "api.py").read_text(encoding="utf-8")
    assert "'observed-panel'" in api and "observed_signals_router" in api
    assert api.count("observed_signals_router") == 1                              # one include line
    js = read("observed-panel.js")
    assert "picks.after(root)" in js and "root.open = pref('observed-open', false)" in js   # directly under picks, collapsed by default


def test_panel_is_display_only_observe_only_and_same_origin():
    js = read("observed-panel.js")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "document.write", ":8005", "kite.", "place_order", "modify_order",
                   "cancel_order", "createChart(", "sessionStorage", "indexedDB", "new Audio", "Notification", "speechSynthesis",
                   "sendBeacon", "XMLHttpRequest", "WebSocket", "method:", "POST"):
        assert banned not in js, banned
    assert "const API = '/api/orchestrator/observed-signals';" in js
    assert re.findall(r"fetch\(([^,)]+)", js) == ["API"]
    assert "UNPROVEN · observe-only · not approvable" in js
    # the only buttons are the three filter chips and the "N updates" pill: no approve / reject / act control exists
    assert js.count("el('button'") == 2
    assert not re.search(r"['\"`](Approve|Reject|Act|Take|Execute|Buy|Sell)\b", js)
    assert set(re.findall(r"(?:pref|setPref)\('([^']+)'", js)) == {"observed-open"}
    assert "FILTERS = [['all', 'All'], ['running', 'Running'], ['closed', 'Closed']]" in js


def test_panel_keeps_rows_stable():
    js = read("observed-panel.js")
    assert "root.matches(':hover')" in js and "updates" in js and "▲" in js
    assert "POLL_MS = 10000" in js and "document.hidden" in js and "FLASH_MS = 600" in js
    assert "role" in js and "aria-pressed" in js and "aria-selected" in js
    assert "window.MIA_DESK?.selectSymbol" in js and "levels: {entry: s.entry, stop: s.stop, targets:" in js


def test_css_block_present_and_phone_layout():
    css = read("dashboard.css")
    assert ".ob-panel" in css and ".ob-flash" in css and "prefers-reduced-motion" in css
    block = css[css.index("T-333 (R-098)"):]
    assert "@media (max-width: 480px)" in block and ".ob-headrow" in block
