"""T-1630 compose contract: the Operations archive (mia/config/logging.yaml archive.root, the one source) is a writable
path inside a data volume that decisions owns and mounts read-write. Before, archive.root was /var/lib/mia/archive: not
mounted, on the read-only container file system, so the hourly prune could write no archive and deleted nothing."""
from __future__ import annotations

import json
from pathlib import PurePosixPath
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
LOGGING = yaml.safe_load((ROOT / "mia" / "config" / "logging.yaml").read_text(encoding="utf-8"))
OWNERS = yaml.safe_load((ROOT / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))
VOLUMES = {v["key"] for v in json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]
           if "key" in v}
STORES = json.loads((ROOT / "mia" / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]
ARCHIVE_ROOT = PurePosixPath(LOGGING["archive"]["root"])


def _decisions():
    return COMPOSE["services"]["decisions"]


def _covering_mount():
    """The decisions mount that holds archive.root: the deepest mount target at or above it (a mount laid over a
    sub-folder, like the read-only morning check, wins for paths below it)."""
    mounts = [m for m in _decisions()["volumes"] if isinstance(m, dict)]
    covering = [m for m in mounts if ARCHIVE_ROOT == PurePosixPath(m["target"])
                or PurePosixPath(m["target"]) in ARCHIVE_ROOT.parents]
    assert covering, f"no decisions mount holds archive.root {ARCHIVE_ROOT}"
    return max(covering, key=lambda m: len(PurePosixPath(m["target"]).parts))


def test_the_decisions_container_file_system_is_read_only_so_the_archive_needs_a_mount():
    assert _decisions().get("read_only") is True       # via the python-defaults anchor


def test_archive_root_is_on_a_writable_decisions_owned_data_volume():
    mount = _covering_mount()
    assert mount["type"] == "volume" and not mount.get("read_only"), mount
    assert mount["source"] in VOLUMES, "the archive must live in a registered data volume (data-volumes.json)"
    assert OWNERS["store_mounts"]["owners"][mount["source"]] == "decisions"
    assert ARCHIVE_ROOT != PurePosixPath(mount["target"]), "the archive gets its own folder inside the volume"


def test_archive_root_has_one_source_no_compose_override():
    for name, service in COMPOSE["services"].items():
        env = service.get("environment") or {}
        assert "MIA_ARCHIVE_ROOT" not in env, f"{name} overrides archive.root; logging.yaml is the one source"


def test_system_storage_lists_the_archive_at_that_path_with_its_last_prune():
    mount = _covering_mount()
    rel = ARCHIVE_ROOT.relative_to(PurePosixPath(mount["target"])).as_posix()
    store = next(s for s in STORES if s["id"] == "operations-archive")
    assert store["volume"] == mount["source"] and store["paths"] == [f"{rel}/**"]
    assert store["retention"]["kept"] == "forever"
    assert store["cleanup"]["file"] == f"{rel}/prune.json"     # orchestrator.operations.PRUNE_RECORD_NAME
    log = next(s for s in STORES if s["id"] == "operations-log")
    assert log["cleanup"]["file"] == store["cleanup"]["file"]
