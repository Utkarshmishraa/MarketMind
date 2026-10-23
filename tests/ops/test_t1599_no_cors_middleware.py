"""T-1599: no MarketMind service adds CORS middleware.

Since T-1575 the web app is the only published port and the one front door: browsers call the services only through
its same-origin proxies and route handlers, never cross-origin. A CORS allow-list on a service is therefore dead and
only widens what a browser page may read; this fails when one comes back."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {"tests", "node_modules", ".venv", "venv", "__pycache__", ".next"}
CORS = re.compile(r"CORSMiddleware|fastapi\.middleware\.cors|starlette\.middleware\.cors|flask_cors")
SERVICE_APPS = ["mia/orchestrator/api.py", "mia/insight_data/api.py", "mia/server/src/app_factory.py",
                "mia/trade_tracker/api.py"]


def _service_sources():
    for top in ("mia", "aiad"):
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT)
            if SKIP_PARTS.isdisjoint(rel.parts) and not path.name.startswith("test_"):
                yield rel, path


def test_no_service_adds_cors_middleware():
    offenders = [f"{rel.as_posix()}:{n}" for rel, path in _service_sources()
                 for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
                 if CORS.search(line)]
    assert not offenders, "browsers reach services only through the web app (T-1575); remove:\n" + "\n".join(offenders)


def test_the_four_service_apps_are_scanned():
    scanned = {rel.as_posix() for rel, _ in _service_sources()}
    assert set(SERVICE_APPS) <= scanned
