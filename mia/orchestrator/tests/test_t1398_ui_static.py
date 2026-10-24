"""T-1398: the Desk loads the one-layout components and the shared core (mia/web/lib/ui-core, ui-layout.js) as static
files. Allow-listed names only; anything else (or a path outside the folder) is a 404."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings


def test_ui_components_and_shared_core_are_served_read_only():
    with tempfile.TemporaryDirectory() as directory:
        app = create_app(make_settings(Path(directory) / "api.sqlite3", insight=False))
        with TestClient(app) as client:
            for url, kind, marker in [("/ui-kpi.js", "javascript", "renderKpiStrip"), ("/ui-grid.js", "javascript", "renderCardGrid"),
                                      ("/ui-drawer.js", "javascript", "createDrawer"), ("/ui-core/layout-cards.js", "javascript", "layoutCards"),
                                      ("/ui-core/age.js", "javascript", "ageOf"), ("/ui-core/ui.css", "text/css", ".ui-kpi"),
                                      ("/ui-core/card-scroll.js", "javascript", "clipCard"),   # T-1513: the no-inner-scroll rule
                                      ("/ui-layout.js", "javascript", "LAYOUT"), ("/ui-tokens.css", "text/css", "--top-h")]:
                r = client.get(url)
                assert r.status_code == 200 and kind in r.headers["content-type"], url
                assert marker in r.text, url
            for url in ["/ui-core/missing.js", "/ui-core/..%2Fui-layout.js", "/ui-core/%2e%2e%2fapi.py", "/ui-core/age.py",
                        "/ui-unknown.js"]:
                assert client.get(url).status_code == 404, url
            # T-1401: the stand-alone Desk's Market panel (ui-market.js) is retired: the web shell's panel is the one place
            assert client.get("/ui-market.js").status_code == 404
