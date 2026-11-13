"""T-3505: the external reference alerts (transcribed from a paid third-party signal channel), read from outside Git.

The repository is public (owner, 13 Nov 2026), so the transcription is not in it: it is kept on the PC under the
gitignored ``local-data/reference/reference_alerts.json`` and named by the environment variable below. No variable, or
no file there, means the reference comparison is skipped and said so in plain words; the replay and the nightly
scoreboard still run on their own output.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ENV = "MIA_REFERENCE_ALERTS"   # path of the reference alerts JSON on this machine
SKIPPED = ("reference comparison skipped: the reference alerts file is not on this machine "
           f"(set {ENV} to its path, kept outside Git in local-data/reference/reference_alerts.json)")


def reference_path(explicit: str | Path | None = None, env=None) -> Path | None:
    """The reference file to read: ``explicit`` (a --reference argument) else the environment variable; None when
    neither names a file that exists."""
    env = os.environ if env is None else env
    named = explicit if explicit else str(env.get(ENV) or "").strip()
    if not named:
        return None
    path = Path(named)
    return path if path.is_file() else None


def load_reference(explicit: str | Path | None = None, env=None) -> dict | None:
    """The reference alerts document, or None when it is not on this machine (see ``SKIPPED``)."""
    path = reference_path(explicit, env)
    return None if path is None else json.loads(path.read_text(encoding="utf-8"))
