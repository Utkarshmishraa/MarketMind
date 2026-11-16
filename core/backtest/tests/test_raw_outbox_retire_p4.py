"""Storage audit 16 Nov 2026 (P4, lead): the D: archive outbox's copy of a day's raw originals goes as soon as the
external-drive receipt verifies the manifest that lists them; it used to wait for the live originals to go and the
reduced copy (about 10 sessions), keeping a second D: copy of 3.3 GB a session. Temp folders, no Kite, no drive."""
import hashlib
import json
from pathlib import Path

from backtest.tools import kite_archive as ka
from shared.contracts.archive_copy import RECEIPT, RECEIPT_SCHEMA, sha256_file

DAY = "2026-11-16"


def day_with_raw(tmp_path: Path) -> tuple[Path, Path, Path]:
    outbox, live = tmp_path / "outbox", tmp_path / "market_minds"
    folder = outbox / f"date={DAY}"
    files = []
    for dataset, name, body in (("raw_ticks", "raw_ticks/raw-0001.parquet", b"raw"), ("bars_1m", "bars_1m.parquet", b"bars")):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        files.append({"dataset": dataset, "file": name, "rows": 1, "sha256": hashlib.sha256(body).hexdigest()})
    (folder / "manifest.json").write_text(json.dumps({"day": DAY, "files": files}), encoding="utf-8")
    still_live = live / "raw" / f"date={DAY}" / "raw-0001.parquet"   # the live originals are still there, not reduced
    still_live.parent.mkdir(parents=True)
    still_live.write_bytes(b"raw")
    return outbox, live, folder


def receipt(folder: Path) -> None:
    (folder / RECEIPT).write_text(json.dumps({"schema": RECEIPT_SCHEMA, "verified": True,
                                              "manifest_sha256": sha256_file(folder / "manifest.json")}), encoding="utf-8")


def test_the_outbox_raw_copy_goes_as_soon_as_the_external_copy_verified(tmp_path):
    outbox, live, folder = day_with_raw(tmp_path)
    assert ka.retire_raw(DAY, outbox, live) == 0                     # no receipt yet: it stays
    assert (folder / "raw_ticks" / "raw-0001.parquet").is_file()
    receipt(folder)
    assert ka.retire_raw(DAY, outbox, live) == 1                     # old code: 0 while the live originals exist
    assert not (folder / "raw_ticks" / "raw-0001.parquet").exists()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert [f["dataset"] for f in manifest["files"]] == ["bars_1m"]
    assert [Path(f["file"]).name for f in manifest["external_only"]] == ["raw-0001.parquet"]
    assert (live / "raw" / f"date={DAY}" / "raw-0001.parquet").is_file()   # the live originals keep their own rule


def test_the_archive_run_retires_every_receipted_day_not_only_reduced_ones(tmp_path):
    outbox, live, folder = day_with_raw(tmp_path)
    receipt(folder)
    out = ka.reduced_pass(outbox, live)
    assert out["retired"] == {DAY: 1} and out["errors"] == []


def test_a_changed_manifest_after_the_copy_keeps_the_raw_files(tmp_path):
    outbox, live, folder = day_with_raw(tmp_path)
    receipt(folder)
    (folder / "manifest.json").write_text((folder / "manifest.json").read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert ka.retire_raw(DAY, outbox, live) == 0 and (folder / "raw_ticks" / "raw-0001.parquet").is_file()
