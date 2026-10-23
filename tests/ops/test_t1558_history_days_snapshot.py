"""T-1558 (lead decision 25 Oct 2026): history_days.sqlite3 is a refetchable cache left out of the nightly snapshot.
The one list is the storage registry (mia/config/storage_stores.json, stores marked ``"snapshot": {"excluded": true}``);
mia/data_backup/snapshot.py reads it. Old: the snapshot copied the cache every night (up to 256 MB)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sn = _load("t1558_snapshot", ROOT / "mia" / "data_backup" / "snapshot.py")
STORES = json.loads((ROOT / "mia" / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]
VOLUMES = {v["key"]: v for v in json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]}


def test_history_days_cache_is_out_of_the_snapshot():
    assert "insight-data-state/history_days.sqlite3" in sn.SKIPPED_FILES
    assert sn.SKIPPED_FILES == sn.cache_exclusions(ROOT / "mia" / "config" / "storage_stores.json")


def test_excluded_stores_name_exact_files_on_volumes_mounted_by_their_key():
    """The snapshot mounts each volume at /data/<host_dir> (Run-Docker.ps1 -Action snapshot) and builds the skip path
    from the volume key, so an excluded store must sit on a volume whose folder is its key, and name exact files (a
    glob is not left out)."""
    excluded = [s for s in STORES if s.get("snapshot")]
    assert excluded, "no store is marked excluded"
    for store in excluded:
        assert store["snapshot"].get("excluded") is True and store["snapshot"].get("why"), store["id"]
        vols = store["volume"] if isinstance(store["volume"], list) else [store["volume"]]
        for vol in vols:
            assert VOLUMES[vol]["host_dir"] == vol and VOLUMES[vol].get("copy", True) is not False, store["id"]
        assert all(not set("*?[") & set(p) for p in store["paths"]), store["id"]


def test_an_unreadable_registry_leaves_nothing_out(tmp_path):
    assert sn.cache_exclusions(tmp_path / "missing.json") == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert sn.cache_exclusions(bad) == {}


def test_the_snapshot_leaves_the_cache_out(tmp_path):
    src = tmp_path / "data" / "insight-data-state"
    src.mkdir(parents=True)
    (src / "history_days.sqlite3").write_bytes(b"cache")
    (src / "snapshots.db").write_bytes(b"kept")
    m = sn.snapshot(tmp_path / "data", tmp_path / "snap")
    assert [e["path"] for e in m["files"]] == ["insight-data-state/snapshots.db"]
    assert m["excluded_files"] == sorted(sn.SKIPPED_FILES)
