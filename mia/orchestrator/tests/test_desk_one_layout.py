"""Owner 21 Oct cleanup ("one engine one role"): the Orchestrator page has ONE layout, the Desk (desk v2). The old
layout's ?desk=v1 switch and its panel scripts are removed. Fails on the old index.html (switch + panel scripts)."""
from __future__ import annotations

import re
from pathlib import Path

ORCH = Path(__file__).resolve().parents[1]
DASH = ORCH / "dashboard"
REMOVED = ("ideas-view", "alerts-panel", "engine-strip", "scanner-panel", "picks-panel", "plan-panel", "observed-panel",
           "outcomes-panel")


def test_index_has_no_old_layout_switch():
    html = (DASH / "index.html").read_text(encoding="utf-8")
    assert "q !== 'v1'" not in html and "href = '?desk=v1'" not in html and "localStorage.setItem('mia.desk'" not in html
    assert "window.MIA_DESK_V2_ON = true;" in html
    desk = (DASH / "desk-v2.js").read_text(encoding="utf-8")
    assert "setSwitch" not in desk and "searchParams.set('desk'" not in desk


def test_removed_panel_scripts_are_gone_and_never_loaded_or_served():
    html = (DASH / "index.html").read_text(encoding="utf-8")
    loaded = set(re.findall(r'<script src="/?([\w-]+)\.js"', html))
    assert not loaded & set(REMOVED), sorted(loaded & set(REMOVED))
    for name in REMOVED:
        assert not (DASH / f"{name}.js").exists(), name
        assert f'id="{name}"' not in html, name
    assert 'id="triggered-ideas"' not in html
    api = (ORCH / "api.py").read_text(encoding="utf-8")
    allow = api.split("async def operational_script", 1)[1].split("raise HTTPException", 1)[0]
    assert not [n for n in REMOVED if f"'{n}'" in allow]
    assert "engine-strip.js" not in (ORCH / "signal_router.py").read_text(encoding="utf-8")
    # every script the page loads exists
    for name in loaded:
        assert (DASH / f"{name}.js").exists() or name in {"chart-library"}, name
