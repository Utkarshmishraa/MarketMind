"""Orchestrator page polish (6 Oct): static wiring checks. (Its browser screenshot script went with the old layout, 21 Oct.)"""
from __future__ import annotations

import json
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"


def test_meter_has_amber_red_levels():
    js = (DASHBOARD / "dashboard.js").read_text(encoding="utf-8")
    assert "pct >= 90 ? 'red' : pct >= 60 ? 'amber'" in js
    assert "innerHTML" not in js[js.index("window.MIA_POLISH"):]


def test_coach_content_has_discipline_panels_and_tour():
    content = json.loads((DASHBOARD / "coach-content.json").read_text(encoding="utf-8"))
    d = content["discipline"]
    assert len(d["pro"]) == 10 and len(d["mistakes"]) == 10
    assert "panels" not in content   # 21 Oct: the Scanner / Observed panel help went with the old layout
    assert [s["target"] for s in content["tour"]["steps"]] == [".mon-active", ".mon-queue", ".coach-toggle"]
    assert content["disclaimer"].startswith("Education, not advice")
