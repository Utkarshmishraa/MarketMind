"""Orchestrator page polish (6 Oct): static wiring checks. Behaviour: tests/e2e/orch-polish-shots.cjs and the panel e2e scripts."""
from __future__ import annotations

import json
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"


def test_status_feeds_the_meter_and_meter_has_amber_red_levels():
    js = (DASHBOARD / "dashboard.js").read_text(encoding="utf-8")
    assert "MIA_POLISH?.risk(status?.risk_today)" in js
    assert "pct >= 90 ? 'red' : pct >= 60 ? 'amber'" in js
    assert "innerHTML" not in js[js.index("window.MIA_POLISH"):]


def test_queue_alerts_and_dock_live_in_the_right_column():
    js = (DASHBOARD / "ideas-view.js").read_text(encoding="utf-8")
    assert "deskRight.append(queueSec, alertsSec)" in js and "deskRight.appendChild(dockSec)" in js
    assert "queueSec.matches(':hover')" in js        # hover-freeze still covers the queue
    css = (DASHBOARD / "dashboard.css").read_text(encoding="utf-8")
    assert ".desk-right" in css and "display:contents" in css


def test_coach_content_has_discipline_panels_and_tour():
    content = json.loads((DASHBOARD / "coach-content.json").read_text(encoding="utf-8"))
    d = content["discipline"]
    assert len(d["pro"]) == 10 and len(d["mistakes"]) == 10
    assert set(content["panels"]) == {"scanner-panel", "observed-panel"}
    assert [s["target"] for s in content["tour"]["steps"]] == [".mon-active", ".mon-queue", ".coach-toggle"]
    assert content["disclaimer"].startswith("Education, not advice")
