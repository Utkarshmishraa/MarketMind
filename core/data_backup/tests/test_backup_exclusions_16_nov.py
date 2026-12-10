"""Storage audit 16 Nov 2026 (P2): the after-close volume backup and the nightly snapshot leave out the whole raw capture
originals (they reach the external drive through the Kite archive), the NSE F&O end-of-day store (rebuilt from the
bhavcopy zips; owner 9 Dec 2026: and every Kite candle cache) and the 8 Nov replay investigation (read by nothing). One place: the storage registry's ``snapshot``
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
    # owner 9 Dec 2026: Kite gives candles back, so the candle caches are out too; option minute bars and gate results stay
    touch(root / "replay-data" / "universe" / "5minute" / "RELIANCE.json")
    touch(root / "replay-data" / "universe" / "options_minute" / "NIFTY26DEC25000CE.json")
    touch(root / "replay-data" / "minute_history" / "minute" / "RELIANCE.json")
    touch(root / "replay-data" / "backtest" / "5minute" / "RELIANCE" / "2025.json.gz")
    touch(root / "replay-data" / "backtest" / "gate.sqlite3")


def rels(files, root):
    return sorted(p.relative_to(root).as_posix() for p in files)


def test_the_nightly_snapshot_leaves_out_raw_originals_replay_check_and_everything_refetchable(tmp_path):
    tree(tmp_path)
    got = rels(sn.source_files(tmp_path), tmp_path)   # old code (before 9 Dec): also fo_eod and the Kite candle files
    assert got == ["jobs-state/orchestrator-paper-ledger.sqlite3", "replay-data/backtest/gate.sqlite3",
                   "replay-data/live_sessions/2026-11-16/option_quotes.ndjson",
                   "replay-data/market_minds/raw/date=2026-11-16/manifest.json",
                   "replay-data/market_minds/raw/date=2026-11-16/reduced/kept-ticks.parquet",
                   "replay-data/universe/options_minute/NIFTY26DEC25000CE.json"]


def test_the_after_close_copy_of_one_volume_leaves_out_the_same(tmp_path):
    tree(tmp_path)
    replay = rels(sn.source_files(tmp_path / "replay-data", volume="replay-data"), tmp_path / "replay-data")
    assert replay == ["backtest/gate.sqlite3", "live_sessions/2026-11-16/option_quotes.ndjson", "market_minds/raw/date=2026-11-16/manifest.json",
                      "market_minds/raw/date=2026-11-16/reduced/kept-ticks.parquet", "universe/options_minute/NIFTY26DEC25000CE.json"]
    jobs = rels(sn.source_files(tmp_path / "jobs-state", volume="jobs-state"), tmp_path / "jobs-state")
    assert jobs == ["orchestrator-paper-ledger.sqlite3"]


def test_the_list_comes_from_the_storage_registry_and_is_named_in_the_manifest(tmp_path):
    # owner 9 Dec 2026: fo_eod (rebuilt from the zips kept on D: and E:) and the Kite candle caches are out as well
    assert set(sn.SKIPPED_PATTERNS) == {
        "replay-data/market_minds/raw/date=*/raw-*.parquet", "jobs-state/replay-check/*", "replay-data/fo_eod/*",
        "replay-data/minute_history/*", "replay-data/universe/day/*", "replay-data/universe/5minute/*",
        "replay-data/universe/15minute/*", "replay-data/backtest/5minute/*", "replay-data/backtest/futures_continuous/*"}
    tree(tmp_path)
    manifest = sn.snapshot(tmp_path, tmp_path / "out" / "snap")
    assert manifest["excluded_patterns"] == sorted(sn.SKIPPED_PATTERNS)
    assert not any("raw-0001" in e["path"] for e in manifest["files"])
    assert not any(e["path"].endswith("fo_eod.sqlite3") or "5minute" in e["path"] for e in manifest["files"])
    assert any(e["path"].endswith("gate.sqlite3") for e in manifest["files"])
