"""T-229 batch 2 (R-074): static checks of the Orchestrator Triggered page (no browser needed).

Decision support only: the page reads same-origin Orchestrator APIs, keeps no trade data in browser storage and has
no order controls. A Playwright check of the layout lives in evidence/testing (see docs/designs/T-229).
"""
import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CHANGED = ("ideas-view.js", "option-alerts.js", "workspace.js", "dashboard.css", "index.html")


def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_no_order_calls_and_lf_endings():
    for name in CHANGED:
        raw = (DASHBOARD / name).read_bytes()
        assert b"\r\n" not in raw, name
        text = raw.decode("utf-8")
        for word in ("place_order", "modify_order", "cancel_order"):
            assert word not in text, (name, word)


def test_browser_calls_only_same_origin_orchestrator_apis():
    for name in ("ideas-view.js", "option-alerts.js", "workspace.js"):
        for url in re.findall(r"fetch\(\s*[`'\"]([^`'\"]+)", read(name)):
            assert url.startswith("/api/orchestrator/"), (name, url)


def test_browser_storage_holds_ui_preferences_only():
    allowed = {"ideas-segment-v2", "ideas-show-shorts", "ideas-watch-open", "monitor-alerts-open",
               "monitor-ideas-open", "monitor-closed-open", "alert-sound", "alert-acks"}   # T-254: no ideas-mode
    keys = set(re.findall(r"localStorage\.setItem\('([^']+)'", read("ideas-view.js")))
    keys |= set(re.findall(r"setPref\('([^']+)'", read("ideas-view.js")))
    keys |= set(re.findall(r"pref\('([^']+)'", read("ideas-view.js")))
    assert keys and keys <= allowed, keys - allowed


def test_triggered_tab_is_built_from_the_monitor_read_model():
    js = read("ideas-view.js")
    assert "/api/orchestrator/monitor?mode=live" in js
    assert "data.version !== monitorVersion" in js            # an unchanged poll does no DOM work
    assert "/api/orchestrator/links/" in js                     # I took this / Skip / Unlink
    assert "Active trades" in js and "Approved — waiting for entry" in js and "MIA ideas (paper)" in js
    # the 60 s refresh no longer tears every chart down, and the queue never auto-opens rows
    assert "charts.forEach(list => list.forEach(chart => chart.remove()))" not in js
    assert "querySelectorAll('details[open]').length < 3" not in js
    assert "refreshQuotes" not in js                            # RC9 dead code removed
    # links are live-only in the browser too (the server refuses them in replay)
    assert "mode=live" in js[js.index("async function postLink"):js.index("function openChooser")]   # links never use replay


def test_personal_chart_panels_are_keyed_by_position_and_never_auto_open():
    js = read("option-alerts.js")
    assert "`personal-${p.id}`" in js
    assert "details.open=!alert.personal&&panels.size===0" in js
    assert "focus-position-chart" in js and "workspace-select" in read("workspace.js")
