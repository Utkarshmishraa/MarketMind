"""Storage audit 16 Nov 2026 (P2): the after-close volume backup and the nightly snapshot leave out the whole raw capture
originals (they reach the external drive through the Kite archive), the NSE F&O end-of-day store (rebuilt from the
bhavcopy zips) and the 8 Nov replay investigation (read by nothing). One place: the storage registry's ``snapshot``
entry with ``paths``. The reduced raw copy and every other file stay. Temp folders only."""
from pathlib import Path

from data_backup import snapshot as sn


def touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def tree(root: Path) -> None:
    raw = root / "replay-data" / "market_minds" / "raw" / "date=2026-11-16"
    touch(raw / "raw-0001.parquet")
    touch(raw / "manifest.json")
    touch(raw / "reduced" / "kept-ticks.parquet")
    touch(root / "replay-data" / "fo_eod" / "fo_eod.sqlite3")
    touch(root / "replay-data" / "live_sessions" / "2026-11-16" / "option_quotes.ndjson")
    touch(root / "jobs-state" / "replay-check" / "2026-11-08" / "run.json")
    touch(root / "jobs-state" / "orchestrator-paper-ledger.sqlite3")


def rels(files, root):
    return sorted(p.relative_to(root).as_posix() for p in files)


def test_the_nightly_snapshot_leaves_out_raw_originals_and_replay_check_and_keeps_fo_eod(tmp_path):
    tree(tmp_path)
    got = rels(sn.source_files(tmp_path), tmp_path)   # old code: all seven files
    assert got == ["jobs-state/orchestrator-paper-ledger.sqlite3", "replay-data/fo_eod/fo_eod.sqlite3",
                   "replay-data/live_sessions/2026-11-16/option_quotes.ndjson",
                   "replay-data/market_minds/raw/date=2026-11-16/manifest.json",
                   "replay-data/market_minds/raw/date=2026-11-16/reduced/kept-ticks.parquet"]


def test_the_after_close_copy_of_one_volume_leaves_out_the_same(tmp_path):
    tree(tmp_path)
    replay = rels(sn.source_files(tmp_path / "replay-data", volume="replay-data"), tmp_path / "replay-data")
    assert replay == ["fo_eod/fo_eod.sqlite3", "live_sessions/2026-11-16/option_quotes.ndjson", "market_minds/raw/date=2026-11-16/manifest.json",
                      "market_minds/raw/date=2026-11-16/reduced/kept-ticks.parquet"]
    jobs = rels(sn.source_files(tmp_path / "jobs-state", volume="jobs-state"), tmp_path / "jobs-state")
    assert jobs == ["orchestrator-paper-ledger.sqlite3"]


def test_the_list_comes_from_the_storage_registry_and_is_named_in_the_manifest(tmp_path):
    # review 17 Nov 2026 (C1): fo_eod stays IN the backups (its bhavcopy zips are on D: only)
    assert set(sn.SKIPPED_PATTERNS) == {"replay-data/market_minds/raw/date=*/raw-*.parquet", "jobs-state/replay-check/*"}
    tree(tmp_path)
    manifest = sn.snapshot(tmp_path, tmp_path / "out" / "snap")
    assert manifest["excluded_patterns"] == sorted(sn.SKIPPED_PATTERNS)
    assert not any("raw-0001" in e["path"] for e in manifest["files"])
    assert any(e["path"].endswith("fo_eod.sqlite3") for e in manifest["files"])
