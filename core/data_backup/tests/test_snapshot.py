"""C-06 / T-764: online snapshot + restore drill on a SIMULATED data root (temp folders only)."""
import json
import sqlite3

import pytest

from data_backup import snapshot as sn


def live_db(path, rows=3):
    """A WAL database with committed rows still in the -wal file (not checkpointed), as a running service leaves it."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE ideas (id INTEGER PRIMARY KEY, symbol TEXT)")
    conn.executemany("INSERT INTO ideas (symbol) VALUES (?)", [(f"S{i}",) for i in range(rows)])
    conn.commit()
    return conn                                          # kept open: the writer is still running


@pytest.fixture
def root(tmp_path):
    src = tmp_path / "data"
    (src / "orchestrator-state").mkdir(parents=True)
    (src / "insight-session").mkdir()
    (src / "client-cache").mkdir()
    (src / "aiad-client").mkdir()
    writer = live_db(src / "orchestrator-state" / "orchestrator.sqlite3", rows=5)
    (src / "orchestrator-state" / "notes.json").write_text('{"a": 1}', encoding="utf-8")
    (src / "insight-session" / "session.env").write_text("KITE_ACCESS_TOKEN=SIMULATED", encoding="utf-8")
    (src / "aiad-client" / "client-token").write_text("aiad_SIMULATED", encoding="utf-8")
    (src / "client-cache" / "chunk.bin").write_bytes(b"x" * 10)
    yield src
    writer.close()


def test_a_live_wal_database_is_snapshotted_consistently_without_secrets_or_cache(root, tmp_path):
    assert (root / "orchestrator-state" / "orchestrator.sqlite3-wal").exists()      # rows live in the WAL
    m = sn.snapshot(root, tmp_path / "snap")
    paths = {e["path"]: e for e in m["files"]}
    assert set(paths) == {"orchestrator-state/orchestrator.sqlite3", "orchestrator-state/notes.json"}
    db = paths["orchestrator-state/orchestrator.sqlite3"]
    assert db["kind"] == "sqlite" and db["integrity"] == "ok" and db["rows"] == {"ideas": 5}
    assert not list((tmp_path / "snap").rglob("*-wal")) and (tmp_path / "snap" / "COMPLETE").exists()
    assert m["includes_secrets"] is False and m["databases"] == 1


def test_secrets_are_copied_only_when_asked(root, tmp_path):
    m = sn.snapshot(root, tmp_path / "snap", include_secrets=True)
    assert {"insight-session/session.env", "aiad-client/client-token"} <= {e["path"] for e in m["files"]}


def test_the_drill_restores_into_a_new_folder_and_verifies_everything(root, tmp_path):
    sn.snapshot(root, tmp_path / "snap")
    result = sn.drill(tmp_path / "snap", tmp_path / "scratch")
    assert result["ok"] is True and result["problems"] == [] and result["databases"] == 1 and result["rows"] == 5
    assert isinstance(result["restore_seconds"], float)
    with pytest.raises(FileExistsError):
        sn.drill(tmp_path / "snap", tmp_path / "scratch")             # never restores over existing files


def test_verify_catches_a_changed_file_a_lost_row_and_an_unfinished_snapshot(root, tmp_path):
    sn.snapshot(root, tmp_path / "snap")
    notes = tmp_path / "snap" / "data" / "orchestrator-state" / "notes.json"
    notes.write_text('{"a": 2}', encoding="utf-8")
    conn = sqlite3.connect(tmp_path / "snap" / "data" / "orchestrator-state" / "orchestrator.sqlite3")
    conn.execute("DELETE FROM ideas WHERE id = 1")
    conn.commit()
    conn.close()
    result = sn.verify(tmp_path / "snap")
    assert result["ok"] is False
    assert "orchestrator-state/notes.json: SHA-256 differs" in result["problems"]
    assert "orchestrator-state/orchestrator.sqlite3: row counts differ from the manifest" in result["problems"]
    (tmp_path / "snap" / "COMPLETE").unlink()
    assert sn.verify(tmp_path / "snap")["problems"] == ["no COMPLETE marker: the snapshot did not finish"]


def test_a_snapshot_never_overwrites_and_the_live_source_is_untouched(root, tmp_path):
    before = (root / "orchestrator-state" / "notes.json").read_bytes()
    sn.snapshot(root, tmp_path / "snap")
    with pytest.raises(FileExistsError):
        sn.snapshot(root, tmp_path / "snap")
    assert (root / "orchestrator-state" / "notes.json").read_bytes() == before
    conn = sqlite3.connect(root / "orchestrator-state" / "orchestrator.sqlite3")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"           # the source stayed in WAL
    conn.close()


def test_the_cli_prints_a_summary_and_fails_on_a_bad_backup(root, tmp_path, capsys):
    assert sn.main(["snapshot", "--source", str(root), "--dest", str(tmp_path / "snap")]) == 0
    assert json.loads(capsys.readouterr().out)["databases"] == 1
    (tmp_path / "snap" / "data" / "orchestrator-state" / "notes.json").write_text("x", encoding="utf-8")
    assert sn.main(["verify", "--backup", str(tmp_path / "snap")]) == 1


def test_t814_a_database_written_throughout_the_backup_still_snapshots(tmp_path):
    """15 Oct 21:00: the nightly snapshot never finished orchestrator-observability.sqlite3 (119 MB, a log write every
    few seconds). The backup copied 4096 pages per step, and SQLite restarts a backup from page 1 whenever another
    connection writes the source between steps (https://www.sqlite.org/c3ref/backup_finish.html, sqlite3_backup_step).
    One step reads one consistent WAL snapshot while the writer keeps committing."""
    import threading
    import time

    src = tmp_path / "busy.sqlite3"
    conn = sqlite3.connect(src)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE log (id INTEGER PRIMARY KEY, msg TEXT)")
    conn.executemany("INSERT INTO log (msg) VALUES (?)", [("x" * 900,) for _ in range(40_000)])   # ~9,000+ pages
    conn.commit()
    conn.close()
    stop, writes = threading.Event(), []

    def writer():
        w = sqlite3.connect(src, timeout=30)
        while not stop.is_set():
            w.execute("INSERT INTO log (msg) VALUES ('live')")
            w.commit()
            writes.append(1)
            time.sleep(0.002)
        w.close()

    t = threading.Thread(target=writer)
    t.start()
    done = threading.Event()
    runner = threading.Thread(target=lambda: (sn.backup_sqlite(src, tmp_path / "copy.sqlite3"), done.set()))
    runner.daemon = True                                 # the old stepwise copy loops forever under this writer
    try:
        time.sleep(0.05)
        runner.start()
        assert done.wait(20), "the backup restarted forever while the source was being written"
    finally:
        stop.set()
        t.join()
    assert len(writes) > 0
    facts = sn.db_facts(tmp_path / "copy.sqlite3")
    assert facts["integrity"] == "ok" and facts["rows"]["log"] >= 40_000


def _plain_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()


def test_review_a_database_deleted_before_its_connect_is_vanished_not_a_failure(tmp_path, monkeypatch):
    """Review 23 Oct: a rotated database deleted between is_sqlite and connect raised sqlite3.OperationalError ("unable
    to open database file"), which the T-1073 vanished-file handling (FileNotFoundError only) missed: the snapshot
    failed."""
    src = tmp_path / "data"
    src.mkdir()
    _plain_db(src / "rotated.sqlite3")
    (src / "keep.json").write_text("{}", encoding="utf-8")
    real = sn.is_sqlite

    def deleted_after_the_check(path):
        answer = real(path)
        if path.name == "rotated.sqlite3":
            path.unlink()                                # a service rotates it away right after the check
        return answer

    monkeypatch.setattr(sn, "is_sqlite", deleted_after_the_check)
    m = sn.snapshot(src, tmp_path / "snap")
    assert m["vanished"] == ["rotated.sqlite3"] and [e["path"] for e in m["files"]] == ["keep.json"]


def test_review_an_operational_error_on_a_present_database_still_fails(tmp_path, monkeypatch):
    src = tmp_path / "data"
    src.mkdir()
    _plain_db(src / "locked.sqlite3")

    def boom(s, d):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sn, "backup_sqlite", boom)
    with pytest.raises(sqlite3.OperationalError):
        sn.snapshot(src, tmp_path / "snap")


def test_t1558_the_history_day_cache_is_left_out_and_named_in_the_manifest(tmp_path):
    """T-1558 (lead, 25 Oct): history_days.sqlite3 (up to 256 MB) is a refetchable cache. Old: every nightly snapshot
    copied it (and the drill verified it); now it is skipped with its WAL files, and only that file: the other
    market-data files of the same volume, and a same-named file elsewhere, are still copied."""
    src = tmp_path / "data"
    ins = src / "insight-data-state"
    ins.mkdir(parents=True)
    cache = live_db(ins / "history_days.sqlite3")                 # live, with -wal beside it
    _plain_db(ins / "instrument_master.sqlite3")
    (ins / "snapshots.db").write_bytes(b"not a database")
    (src / "replay-data").mkdir()
    _plain_db(src / "replay-data" / "history_days.sqlite3")
    try:
        m = sn.snapshot(src, tmp_path / "snap")
    finally:
        cache.close()
    paths = {e["path"] for e in m["files"]}
    assert paths == {"insight-data-state/instrument_master.sqlite3", "insight-data-state/snapshots.db",
                     "replay-data/history_days.sqlite3"}
    assert m["excluded_files"] == ["insight-data-state/history_days.sqlite3"]
    assert not list((tmp_path / "snap" / "data" / "insight-data-state").glob("history_days*"))
    result = sn.drill(tmp_path / "snap", tmp_path / "scratch")
    assert result["ok"] is True and not (tmp_path / "scratch" / "insight-data-state" / "history_days.sqlite3").exists()


def test_the_service_token_never_enters_a_snapshot(tmp_path):
    """Root cause (T-1449 review): snapshot.py's secret list lacked service-token (volume_copy.py had it), so the
    nightly snapshot of the data root carried secrets/service-token, and Copy-BackupToDrive.ps1 took it to the disk."""
    src = tmp_path / "data"
    (src / "secrets").mkdir(parents=True)
    (src / "secrets" / "service-token").write_text("SIMULATED-SERVICE-TOKEN", encoding="utf-8")
    (src / "notes.json").write_text("{}", encoding="utf-8")
    m = sn.snapshot(src, tmp_path / "snap")
    assert {e["path"] for e in m["files"]} == {"notes.json"}
    assert sn.verify(tmp_path / "snap")["ok"] is True


def test_t1449_backups_are_plain_verified_copies_with_no_key_path(root, tmp_path, capsys):
    """Owner 1 Nov 2026: backups stay unencrypted, so the unused key path is gone: no keygen, no --key-file, no
    encryption field in the manifest; the stored file is the source's bytes and the drill still restores and checks it."""
    for argv in (["keygen", "--key-file", str(tmp_path / "k")],
                 ["verify", "--backup", str(tmp_path / "snap"), "--key-file", str(tmp_path / "k")]):
        with pytest.raises(SystemExit) as refused:
            sn.main(argv)
        assert refused.value.code == 2
    capsys.readouterr()
    assert sn.main(["snapshot", "--source", str(root), "--dest", str(tmp_path / "snap")]) == 0
    assert "encrypted" not in json.loads(capsys.readouterr().out)
    manifest = json.loads((tmp_path / "snap" / "manifest.json").read_text(encoding="utf-8"))
    assert "encryption" not in manifest
    notes = tmp_path / "snap" / "data" / "orchestrator-state" / "notes.json"
    assert notes.read_bytes() == (root / "orchestrator-state" / "notes.json").read_bytes()
    assert sn.main(["drill", "--backup", str(tmp_path / "snap"), "--scratch", str(tmp_path / "scratch")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
