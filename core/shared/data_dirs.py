"""Where each service keeps its on-disk data (T-2508 R1, R2).

The code folders were renamed after their job (owner, 31 Oct 2026; R2: the top folder mia/ is core/), but no historical
data moves: the data folders keep their old names. In Docker the named volumes mount at /opt/core/server/data,
/opt/core/orchestrator/data and /opt/core/replay_lab/data (the image code root stays /opt/core, so no mount target moves);
on a checkout the git-ignored data sits in core/server/data, core/orchestrator/data,
core/trade_tracker/data, core/replay_lab/data and core/insight_data/.cache. Code that used to find its data next to its own
file finds it here instead. Environment variables (SERVER_DATA_DIR, MM_BACKTEST_DATA_DIR, ...) still win where a
caller reads them. T-2519: this file is the one place that names those folders; every other module builds a data path
from the names below (tests/ops/architecture/test_t2519_data_dirs_one_list.py).
"""
from __future__ import annotations

import os
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[1]

BROKER_DATA_DIR = CORE_ROOT / "server" / "data"              # broker (was mia/server): candles, config, news, logs
IDEAS_DATA_DIR = CORE_ROOT / "orchestrator" / "data"         # ideas (was mia/orchestrator): stores, market events
TRADES_DATA_DIR = CORE_ROOT / "trade_tracker" / "data"       # trades (was mia/trade_tracker): tracker.sqlite3
BACKTEST_DATA_DIR = CORE_ROOT / "replay_lab" / "data"        # backtest (was mia/replay_lab): bars, catalogue, tapes
BACKTEST_REPORTS_DIR = CORE_ROOT / "replay_lab" / "reports"  # backtest reports in a writable checkout
MARKET_DATA_CACHE_DIR = CORE_ROOT / "insight_data" / ".cache"  # market-data (was mia/insight_data): instrument cache
# the Kite env file outside Docker (SERVER_KITE_ENV_FILE wins); a path only: nothing here reads it
BROKER_ENV_FILE = CORE_ROOT / "server" / ".env.local"

DOCKER_MIA_ROOT = Path("/opt/core")  # the code root inside every core image; historical data-folder names stay unchanged


def minute_history_dir() -> Path:
    """The stored Kite 1-minute history (``<dir>/minute/<SYMBOL>.json``): MM_MINUTE_HISTORY_DIR, else the backtest's
    folder. The one reader for the archive, the user strategies' and the research strategies' night replays (T-3113)."""
    value = os.getenv("MM_MINUTE_HISTORY_DIR", "").strip()
    return Path(value) if value else BACKTEST_DATA_DIR / "minute_history"


def under(root: Path | str, path: Path) -> Path:
    """``path`` (one of the paths above) under another core root: ``DOCKER_MIA_ROOT`` for a tool that always runs in a
    container, a deployed checkout, or a service's own ``mia_root`` argument. The folder names stay the ones above."""
    return Path(root) / path.relative_to(CORE_ROOT)
