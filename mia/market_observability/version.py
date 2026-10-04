"""Build/version information for MIA services (T-088): which code a running process actually loaded.

In the MarketMind layout every service runs from one repository commit; a process that reports an older
commit than `git describe` of /opt/marketmind was not restarted after an update.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_STARTED = datetime.now(timezone.utc).isoformat()


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(_ROOT), *args], capture_output=True, text=True, timeout=3, check=False)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


_COMMIT = _git("rev-parse", "--short", "HEAD")
_DESCRIBE = _git("describe", "--tags", "--always", "--dirty")


def build_info(service: str) -> dict:
    return {"service": service, "commit": _COMMIT or "unknown", "describe": _DESCRIBE or _COMMIT or "unknown",
            "started_at": _STARTED}


def install_version_route(app, service: str) -> None:
    @app.get("/version", include_in_schema=False)
    async def version() -> dict:
        return build_info(service)
