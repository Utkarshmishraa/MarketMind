"""T-886: the Desk's new pure view module is served by the Orchestrator's script allowlist (step 8 loads it)."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings


def test_desk_view_script_is_served_and_unknown_scripts_stay_404():
    with tempfile.TemporaryDirectory() as directory:
        app = create_app(make_settings(Path(directory) / "api.sqlite3", insight=False))
        with TestClient(app) as client:
            ok = client.get("/desk-view.js")
            assert ok.status_code == 200 and "javascript" in ok.headers["content-type"]
            assert "MIA_DESK_VIEW" in ok.text
            assert client.get("/not-a-desk-script.js").status_code == 404
