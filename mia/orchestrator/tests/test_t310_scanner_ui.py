"""T-310 / T-311 (R-088): static checks of the Scanner panel and the per-stock Indicators table on the Orchestrator page.
Behaviour (stable rows, hover-freeze, selection, phone layout) is exercised in a real browser by tests/e2e/scanner-ui.cjs
against SIMULATED fixtures. Nothing here touches Kite, the engine or any order API."""
from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CLIENT_LIB = Path(__file__).resolve().parents[2] / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_panel_is_mounted_loaded_and_phone_proxied():
    html = read("index.html")
    assert 'id="scanner-panel"' in html and '<script src="/scanner-panel.js"></script>' in html
    assert html.index("/ideas-view.js") < html.index("/scanner-panel.js")      # MIA_DESK exists before the panel loads
    assert "'scanner-panel.js'" in CLIENT_LIB.read_text(encoding="utf-8")        # the :3000 phone proxy allowlist
    api = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert "'scanner-panel'" in api                                              # the Orchestrator serves the script


def test_panel_is_display_only_and_same_origin():
    js = read("scanner-panel.js")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "document.write", ":8005", "kite.", "place_order", "modify_order",
                   "cancel_order", "createChart("):
        assert banned not in js, banned
    urls = set(re.findall(r"fetch\(`([^`]+)`", js))
    assert urls == {"${API}/scanner", "${API}/indicators/${encodeURIComponent(symbol)}"}, urls
    assert "const API = '/api/orchestrator';" in js
    assert "UNPROVEN · observe-only · not alerts" in js
    # the only browser storage is the open/closed preference of the section
    assert set(re.findall(r"(?:pref|setPref)\('([^']+)'", js)) == {"scanner-open"}
    assert "sessionStorage" not in js and "indexedDB" not in js


def test_panel_keeps_lists_stable():
    js = read("scanner-panel.js")
    assert "const POLL_MS = 15000;" in js
    assert "root.matches(':hover')" in js and "mouseleave" in js and "updates ▲" in js     # hover-freeze + pill
    assert "insertBefore" in js and "replaceChildren" not in js[js.index("function reconcile"):js.index("const filterFn")]
    assert "dataset.symbol" in js                                                         # rows keyed by symbol


def test_dock_hook_is_additive():
    js = read("ideas-view.js")
    assert "window.MIA_DESK = {selectSymbol" in js and "kind: 'ext'" in js
    assert "/watch/chart?instrument_token=" in js                                         # same chart source as position charts
    css = read("dashboard.css")
    assert ".scan-panel" in css and "@media (max-width: 480px)" in css[css.index("T-310"):]
