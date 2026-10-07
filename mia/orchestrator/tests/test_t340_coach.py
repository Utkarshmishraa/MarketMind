"""T-340 Trade coach: static wiring checks. Behaviour is covered by mia/tests/test_coach.js (checklist logic, content integrity) and
tests/e2e/coach-ui.cjs (browser). Education only: the coach has no network call except its own content file and approves nothing."""
from __future__ import annotations

import json
from pathlib import Path

ORCH = Path(__file__).resolve().parents[1]
DASHBOARD = ORCH / "dashboard"
CLIENT_LIB = ORCH.parent / "athena" / "app" / "client" / "lib" / "orchestrator-routes.cjs"


def test_files_are_loaded_served_and_phone_proxied():
    html = (DASHBOARD / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/coach.css" />' in html
    assert html.index("/coach.js") < html.index("/ideas-view.js")          # MIA_COACH exists before the cards are built
    api = (ORCH / "api.py").read_text(encoding="utf-8")
    allow = api.split("async def operational_script", 1)[1].split("raise HTTPException", 1)[0]
    assert "'coach'" in allow and '"/coach.css"' in api and '"/coach-content.json"' in api   # coach.js is in the script allow-list
    lib = CLIENT_LIB.read_text(encoding="utf-8")
    for name in ("'coach.js'", "'coach.css'", "'coach-content.json'"):
        assert name in lib


def test_hooks_are_single_guarded_calls():
    for name, count in (("ideas-view.js", 2), ("picks-panel.js", 1)):
        js = (DASHBOARD / name).read_text(encoding="utf-8")
        assert js.count("window.MIA_COACH && MIA_COACH.attach(") == count, name


def test_content_is_versioned_and_disclaims_advice():
    content = json.loads((DASHBOARD / "coach-content.json").read_text(encoding="utf-8"))
    assert isinstance(content["version"], int)
    assert content["disclaimer"].startswith("Education, not advice")
    assert "not a SEBI-registered investment adviser" in content["disclaimer"]
    assert content["discipline"]["basics_title"] == "Before your first trade" and len(content["discipline"]["basics"]) >= 7
    assert set(content["stages"]) == {"WATCHING", "READY_TO_DECIDE", "ENTERED", "EXITING", "CLOSED"}
