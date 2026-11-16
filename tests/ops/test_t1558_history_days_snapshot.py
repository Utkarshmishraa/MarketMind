"""T-1558 (lead decision 25 Oct 2026): history_days.sqlite3 is a refetchable cache left out of the nightly snapshot.
The one list is the storage registry (core/config/storage_stores.json, stores marked ``"snapshot": {"excluded": true}``);
core/data_backup/snapshot.py reads it. Old: the snapshot copied the cache every night (up to 256 MB)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# the snapshot tool runs with core on its path (python -m data_backup.snapshot; Nightly-Snapshot.ps1 sets PYTHONPATH)
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sn = _load("t1558_snapshot", ROOT / "core" / "data_backup" / "snapshot.py")
STORES = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))["stores"]
VOLUMES = {v["key"]: v for v in json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]}


def test_history_days_cache_is_out_of_the_snapshot():
    assert "insight-data-state/history_days.sqlite3" in sn.SKIPPED_FILES
    assert sn.SKIPPED_FILES == sn.cache_exclusions(ROOT / "core" / "config" / "storage_stores.json")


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
        if store["snapshot"].get("paths"):
            # storage audit 16 Nov 2026 (P2): a store left out by pattern names its globs, each inside the store's paths
            roots = [p.split("*", 1)[0] for p in store["paths"]]
            assert all(any(g.startswith(r) for r in roots) for g in store["snapshot"]["paths"]), store["id"]
            continue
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


# ---- T-1558 follow-up (24 Oct): the two volume copies left the cache in -----------------------------------------------
# Root cause: the after-close copy runs the snapshot on ONE volume mounted at /src, so a file's path was
# "history_days.sqlite3", never the registry's "insight-data-state/history_days.sqlite3", and the cache was copied every
# day; the hourly safety copy (deploy/docker/volume_copy.py) backed up every SQLite file, the cache included (up to 256 MB
# per in-session hour). Both now read the one list (snapshot.SKIPPED_FILES).
import sqlite3   # noqa: E402
import sys   # noqa: E402
from datetime import datetime, timezone   # noqa: E402

VC = _load("t1558_volume_copy", ROOT / "deploy" / "docker" / "volume_copy.py")
CACHE = "insight-data-state/history_days.sqlite3"


def _db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()


def test_the_after_close_copy_of_one_volume_leaves_the_cache_out(tmp_path):
    assert CACHE in sn.SKIPPED_FILES
    vol = tmp_path / "src"
    _db(vol / "history_days.sqlite3")
    _db(vol / "snapshots.db")
    m = sn.snapshot(vol, tmp_path / "snap", volume="insight-data-state")
    assert [e["path"] for e in m["files"]] == ["snapshots.db"]
    other = sn.snapshot(vol, tmp_path / "snap2", volume="replay-data")   # the same name on another volume is data
    assert sorted(e["path"] for e in other["files"]) == ["history_days.sqlite3", "snapshots.db"]


def test_the_snapshot_cli_takes_the_volume(tmp_path):
    vol = tmp_path / "src"
    _db(vol / "history_days.sqlite3")
    _db(vol / "snapshots.db")
    assert sn.main(["snapshot", "--source", str(vol), "--volume", "insight-data-state", "--dest", str(tmp_path / "o")]) == 0
    files = [e["path"] for e in json.loads((tmp_path / "o" / "manifest.json").read_text(encoding="utf-8"))["files"]]
    assert files == ["snapshots.db"]


def test_volume_copy_passes_the_volume_to_every_after_close_snapshot():
    ps = (ROOT / "deploy" / "docker" / "Volume-Copy.ps1").read_text(encoding="utf-8-sig")
    # batch 2 review #9: the one snapshot call is Invoke-MmVolumeSnapshot, which names the volume first and drops it only
    # for an older image's tool that rejects it (tests/ops/test_volume_copy_rollback_fallback.py runs it)
    assert "'snapshot', '--source', '/src', '--volume', $Key" in ps
    assert "Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key " in ps


def test_the_hourly_safety_copy_leaves_the_cache_out(tmp_path):
    root = tmp_path / "v"
    _db(root / "insight-data-state" / "history_days.sqlite3")
    _db(root / "insight-data-state" / "snapshots.db")
    _db(root / "replay-data" / "history_days.sqlite3")
    now = datetime(2026, 10, 22, 6, 0, tzinfo=timezone.utc)
    code, report = VC.safety(root, tmp_path / "safety", since=0, now=now, skip_files=frozenset(sn.SKIPPED_FILES))
    assert code == 0 and report["ok"], report
    out = tmp_path / "safety" / "20261022-1130"
    assert not (out / CACHE).exists() and (out / "insight-data-state" / "snapshots.db").is_file()
    assert (out / "replay-data" / "history_days.sqlite3").is_file()
    assert report["skipped_caches"] == sorted(sn.SKIPPED_FILES)


def test_the_safety_cli_reads_the_one_list(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    monkeypatch.delitem(sys.modules, "data_backup.snapshot", raising=False)
    assert VC.cache_skips() == frozenset(sn.SKIPPED_FILES)
    assert "skip_files=cache_skips()" in (ROOT / "deploy" / "docker" / "volume_copy.py").read_text(encoding="utf-8")


# ---- T-1558 on screen (live check Sun 1 Nov 2026): System > Storage listed the cache with no word of the exclusion ------
# Root cause: the storage survey carried each store's retention and clean-up but not its registry ``snapshot`` entry, so
# GET /api/ideas/operations/storage had no excluded flag. The survey now carries it (storage_survey.snapshot_rule, the same
# registry entry cache_exclusions reads), and the decisions service's row says it (ideas/storage_view.py).
SS = _load("t1558_survey", ROOT / "core" / "data_backup" / "storage_survey.py")


def test_the_survey_carries_the_registry_exclusion(tmp_path):
    by_id = {s["id"]: s for s in STORES}
    vol = tmp_path / "insight-data-state"
    vol.mkdir()
    (vol / "history_days.sqlite3").write_bytes(b"cache")
    listing = {"insight-data-state": SS.walk_volume(vol)}
    row = SS.measure_store(by_id["history-days-cache"], tmp_path, listing, None, "2026-11-01")
    assert row["state"] == "ok"
    assert row["snapshot"] == {"excluded": True, "why": by_id["history-days-cache"]["snapshot"]["why"],
                               "shown": "Not in the nightly backup: it can be fetched again from Kite"}
    # the stores the survey calls excluded are exactly the files the snapshot leaves out: the one list is the registry
    excluded = {s["id"] for s in STORES if SS.snapshot_rule(s)["excluded"]}
    exact = {s["id"] for s in STORES if s["id"] in excluded and not s["snapshot"].get("paths")}
    assert {f"{s['volume']}/{p}" for s in STORES if s["id"] in exact for p in s["paths"]} == set(sn.SKIPPED_FILES)
    # storage audit 16 Nov 2026 (P2): the pattern exclusions come from the same registry entries
    assert {f"{s['volume']}/{g}".replace("**", "*") for s in STORES if s["id"] in excluded - exact
            for g in s["snapshot"]["paths"]} == set(sn.SKIPPED_PATTERNS)
    kept = next(s for s in STORES if s["id"] not in excluded)
    assert SS.snapshot_rule(kept) == {"excluded": False, "why": None, "shown": None}
