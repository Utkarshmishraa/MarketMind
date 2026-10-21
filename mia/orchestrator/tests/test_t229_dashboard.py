"""T-229 batch 2 (R-074): static checks of the Desk's kept old-layout scripts (no browser needed;
the Triggered page itself, ideas-view.js, was retired with the old layout on 21 Oct).

Decision support only: the page reads same-origin Orchestrator APIs, keeps no trade data in browser storage and has
no order controls. A Playwright check of the layout lives in evidence/testing (see docs/designs/T-229).
"""
import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"
CHANGED = ("option-alerts.js", "workspace.js", "dashboard.css", "index.html")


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
    for name in ("option-alerts.js", "workspace.js"):
        for url in re.findall(r"fetch\(\s*[`'\"]([^`'\"]+)", read(name)):
            assert url.startswith("/api/orchestrator/"), (name, url)
