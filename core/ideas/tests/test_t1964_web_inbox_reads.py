"""T-1964 (live 29 Oct: "the default inbox is 1 MB"): no screen reads the default /inbox list (0.8-1 MB, every in-window
card fully annotated, 3.4 s); the Desk and Charts read view=history and the case file GET /inbox/{event_id}. These pin
that every /inbox list read in the web app names its view, and that the perf probe / post-deploy smoke times the read a
screen makes (core/config/ui/perf-budget.json apiReads), not a shape nobody reads."""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LIST_READ = re.compile(r"[`'\"][^`'\"\n]*/inbox\?([^`'\"\n]*)[`'\"]")   # a string literal naming an /inbox list query


def _web_list_reads() -> list[tuple[str, str]]:
    reads = []
    for top in ("lib", "components", "hooks", "app"):
        for path in (REPO / "core" / "web" / top).rglob("*"):
            if path.suffix in {".js", ".mjs", ".cjs", ".ts", ".tsx"} and "tests" not in path.parts:
                reads += [(path.name, m.group(1)) for m in LIST_READ.finditer(path.read_text("utf-8", errors="ignore"))]
    return reads


def test_every_web_inbox_list_read_names_a_view():
    reads = _web_list_reads()
    assert reads, "the Desk's history read was not found"
    assert all("view=" in query for _, query in reads), reads


def test_the_probe_times_the_inbox_read_a_screen_makes():
    budget = json.loads((REPO / "core" / "config" / "ui" / "perf-budget.json").read_text("utf-8"))
    probe = [r["path"].split("?", 1)[1] for r in budget["apiReads"] if r["route"] == "/api/orchestrator/inbox"]
    assert probe and set(probe) <= {query for _, query in _web_list_reads()}, probe
