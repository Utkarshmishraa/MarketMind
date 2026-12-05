"""T-2519: ``core/shared/data_dirs.py`` is the one list of the on-disk data folders.

The 31 Oct service rename (T-2508) kept every data folder and volume under its old name on purpose (no historical data
moves): core/server/data, core/orchestrator/data, core/trade_tracker/data, core/replay_lab/data, core/insight_data/.cache, in
Docker /opt/core/<old>/data. Only data_dirs.py names them. Any other module of core/ that joins an old service folder
name with a data folder, a database file or the Kite env file (``core / "replay_lab" / "data"``,
``os.path.join(root, "orchestrator", "data")``, a default such as ``"orchestrator/data/market_events"``) fails this
guard: build the path from a data_dirs name (``under(root, ...)`` for another root). Comments, docstrings and help
prose are not paths. Never weaken this guard to pass.

The second half proves the names still point at the very same folders: each accessor against its old literal path,
in a checkout and under the Docker mount points, and every compose mount under /opt/core/<old>/data against them.
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path, PurePosixPath

import yaml

from .index import ROOT, index, scan_python

DATA_DIRS = "core/shared/data_dirs.py"
COMPOSE = ("deploy/docker/compose.yaml", "deploy/docker/compose.feed.yaml")

# accessor -> the literal path it replaced, relative to the core root (core/ in a checkout, /opt/core in Docker)
OLD_LITERALS = {
    "BROKER_DATA_DIR": "server/data",
    "IDEAS_DATA_DIR": "orchestrator/data",
    "TRADES_DATA_DIR": "trade_tracker/data",
    "BACKTEST_DATA_DIR": "replay_lab/data",
    "BACKTEST_REPORTS_DIR": "replay_lab/reports",
    "MARKET_DATA_CACHE_DIR": "insight_data/.cache",
    "BROKER_ENV_FILE": "server/.env.local",
}


def _data_dirs():
    spec = importlib.util.spec_from_file_location("t2519_data_dirs", ROOT / DATA_DIRS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_data_dirs_builds_an_old_data_path():
    found = [f"{rel}:{line}: {path}" for rel, item in sorted(index().py.items())
             if rel.startswith("core/") and rel != DATA_DIRS for line, path in item.data_paths]
    assert not found, ("build these data paths from core/shared/data_dirs.py (the one list of the old-named data "
                       "folders, T-2519):\n" + "\n".join(found))


def test_data_dirs_itself_is_seen():
    """The scan sees the list's own paths: the guard above cannot pass by scanning nothing."""
    assert {path for _, path in index().py[DATA_DIRS].data_paths} >= {"server/data", "orchestrator/data",
                                                                      "trade_tracker/data", "replay_lab/data",
                                                                      "replay_lab/reports", "insight_data/.cache",
                                                                      "server/.env.local"}


def test_the_scan_finds_each_way_of_building_a_data_path_and_skips_prose():
    source = '''"""Docstring: replay_lab/data and orchestrator/data/orchestrator.sqlite3 are prose."""
import os
from pathlib import Path
CORE = Path(__file__).parent
A = CORE / "replay_lab" / "data" / "minute_history"
B = os.path.join(str(CORE), "orchestrator", "data")
C = Path(os.getenv("X") or "/opt/core/replay_lab/data")
D = "orchestrator/data/market_events"
E = CORE / "orchestrator" / "data" / "orchestrator.sqlite3"
F = CORE / "server" / ".env.local"
G = Path("insight_data", ".cache")
H = f"{CORE}/trade_tracker/data"
# a comment: CORE / "replay_lab" / "data"
HELP = "default: orchestrator/data/orchestrator.sqlite3 (the live database)"
OK = CORE / "replay_lab" / "notes" / "data"
URL = "/api/ideas/alerts"
'''
    found = sorted(line for line, _ in scan_python("core/x.py", source, None).data_paths)
    assert found == [5, 6, 7, 8, 9, 10, 11, 12]


def test_each_accessor_is_the_old_literal_path_in_a_checkout():
    dd = _data_dirs()
    mia = ROOT / "core"
    assert dd.CORE_ROOT == mia
    for name, rel in OLD_LITERALS.items():
        assert getattr(dd, name) == mia / rel, name


def test_each_accessor_is_the_old_literal_path_under_the_docker_mounts():
    dd = _data_dirs()
    assert PurePosixPath(dd.DOCKER_MIA_ROOT.as_posix()) == PurePosixPath("/opt/core")
    for name, rel in OLD_LITERALS.items():
        assert dd.under(dd.DOCKER_MIA_ROOT, getattr(dd, name)).as_posix() == f"/opt/core/{rel}", name
    assert dd.under("/opt/marketmind/mia", dd.BACKTEST_DATA_DIR).as_posix() == "/opt/marketmind/mia/replay_lab/data"


def test_under_keeps_a_callers_own_root(tmp_path):
    dd = _data_dirs()
    assert dd.under(tmp_path, dd.BACKTEST_DATA_DIR) == tmp_path / "replay_lab" / "data"
    assert dd.under(str(tmp_path), dd.IDEAS_DATA_DIR) == tmp_path / "orchestrator" / "data"


def _mount_targets() -> set[str]:
    targets: set[str] = set()
    for rel in COMPOSE:
        doc = yaml.safe_load((ROOT / rel).read_text(encoding="utf-8"))
        for service in (doc.get("services") or {}).values():
            for volume in service.get("volumes") or []:
                target = volume.get("target") if isinstance(volume, dict) else str(volume).split(":")[1]
                if re.match(r"^/opt/core/(server|orchestrator|trade_tracker|replay_lab|insight_data)/", target):
                    targets.add(target)
    return targets


def test_every_compose_data_mount_is_a_data_dirs_folder():
    """The volumes mount exactly where the accessors point inside a container (no mount moved, none missed)."""
    dd = _data_dirs()
    folders = {dd.under(dd.DOCKER_MIA_ROOT, getattr(dd, name)).as_posix() for name in OLD_LITERALS}
    targets = _mount_targets()
    assert {"/opt/core/server/data", "/opt/core/orchestrator/data", "/opt/core/replay_lab/data"} <= targets
    outside = sorted(t for t in targets if not any(t == f or t.startswith(f + "/") for f in folders))
    assert not outside, outside
