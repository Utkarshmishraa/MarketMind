"""T-327 (R-093): static checks of the "Today's picks" board on the Orchestrator page. Behaviour (stable rows, hover-freeze, expand
persistence, dock level lines, phone layout) is exercised in a real browser by tests/e2e/picks-ui.cjs against SIMULATED fixtures.
Nothing here touches Kite, the engine or any order API."""
from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CLIENT_LIB = Path(__file__).resolve().parents[2] / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_panel_is_mounted_loaded_served_and_phone_proxied():
    html = read("index.html")
    assert 'id="picks-panel"' in html and '<script src="/picks-panel.js"></script>' in html
    assert html.index("/ideas-view.js") < html.index("/picks-panel.js")      # MIA_DESK exists before the panel loads
    assert "'picks-panel.js'" in CLIENT_LIB.read_text(encoding="utf-8")        # the :3000 phone proxy allowlist
    api = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    assert "'picks-panel'" in api                                              # the Orchestrator serves the script


def test_panel_is_display_only_and_same_origin():
    js = read("picks-panel.js")
    for banned in ("innerHTML", "insertAdjacentHTML", "eval(", "document.write", ":8005", "kite.", "place_order", "modify_order",
                   "cancel_order", "createChart(", "sessionStorage", "indexedDB"):
        assert banned not in js, banned
    assert "const API = '/api/orchestrator/picks';" in js
    assert re.findall(r"fetch\(([^,)]+)", js) == ["API"]
    assert "Decision support · not orders · UNPROVEN selection" in js
    assert "picks not available" in js.lower() or "Picks not available in this build" in js
    # the only browser storage is the open/closed preference of the panel
    assert set(re.findall(r"(?:pref|setPref)\('([^']+)'", js)) == {"picks-open"}


def test_panel_keeps_rows_stable():
    js = read("picks-panel.js")
    assert "root.matches(':hover')" in js and "updates" in js and "▲" in js      # hover-freeze + pill
    assert "POLL_MS = 10000" in js and "document.hidden" in js                   # 10 s, visible tab only
    assert "aria-expanded" in js and "role" in js
    assert "FLASH_MS = 600" in js


def test_dock_hook_draws_pick_levels_without_a_second_chart():
    js = read("ideas-view.js")
    assert "spec.levels" in js and "targets: Array.isArray(lv.targets)" in js
    assert js.count("createChart(") == 0 or "MIA_CHART.create" in js


def test_css_block_present_and_phone_collapsed():
    css = read("dashboard.css")
    assert ".pk-panel" in css and "@media (max-width: 480px)" in css and ".pk-flash" in css
    assert "prefers-reduced-motion" in css
