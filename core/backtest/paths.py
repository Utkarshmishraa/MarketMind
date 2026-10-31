"""The one configured home for backtest reports (scoreboard, promotion, replay, staged calibration, selection).

The code tree is read-only in the containers (17 Oct 2026: the scoreboard job failed 18 times on
``OSError: Read-only file system: '/opt/mia/replay_lab/reports'``), so a report is written to the writable data
location, resolved in this order:

1. ``MIA_REPORTS_DIR`` when set;
2. ``<MIA_BACKTEST_DATA_DIR>/reports`` when the replay data dir is configured (the Docker stack mounts the writable
   replay-data volume there, ``deploy/docker/compose.yaml``);
3. ``core/replay_lab/reports`` (shared.data_dirs) in a writable checkout (WSL / development), the historical location.
"""
from __future__ import annotations

import os
from pathlib import Path
from shared.data_dirs import BACKTEST_REPORTS_DIR

LEGACY_REPORTS = BACKTEST_REPORTS_DIR   # T-2508: the folder keeps its name (core/replay_lab/reports)


def reports_dir() -> Path:
    explicit = os.getenv("MIA_REPORTS_DIR", "").strip()
    if explicit:
        return Path(explicit)
    data = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    if data:
        return Path(data) / "reports"
    return LEGACY_REPORTS
