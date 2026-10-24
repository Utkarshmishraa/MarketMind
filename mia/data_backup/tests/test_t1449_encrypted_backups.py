"""T-1449: the nightly snapshot and the after-close volume copies encrypted at rest (AES-256-GCM, key file outside the
backup), and the restore drill still passing. Simulated data roots in temp folders only; the key is a test key."""
import json
import os
import sqlite3

import pytest

from data_backup import snapshot as sn


@pytest.fixture
def root(tmp_path):
    src = tmp_path / "data"
    (src / "orchestrator-state").mkdir(parents=True)
    (src / "secrets").mkdir()
    conn = sqlite3.connect(src / "orchestrator-state" / "orchestrator.sqlite3")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE ideas (id INTEGER PRIMARY KEY, symbol TEXT)")
    conn.executemany("INSERT INTO ideas (symbol) VALUES (?)", [("NIFTY-PLAINTEXT-MARK",)] * 4)
    conn.commit()
    (src / "orchestrator-state" / "notes.json").write_text('{"plain": "NOTES-PLAINTEXT-MARK"}', encoding="utf-8")
    (src / "secrets" / "service-token").write_text("SIMULATED-SERVICE-TOKEN", encoding="utf-8")
    (src / "secrets" / "backup-key").write_bytes(b"k" * 32)
    yield src
    conn.close()


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / "keys" / "backup-key"          # outside both the source and the backup
    sn.keygen(path)
    return path


def _stored_bytes(snap):
    return b"".join(p.read_bytes() for p in (snap / "data").rglob("*") if p.is_file())


def test_encrypted_snapshot_holds_no_plain_text_and_the_drill_restores_it(root, key_file, tmp_path):
    key = sn.load_key(key_file)
    snap = tmp_path / "snap"
    m = sn.snapshot(root, snap, key=key)
    assert m["encryption"] == {"alg": "AES-256-GCM", "format": "MMBK1", "key_id": sn.key_id(key)}
    stored = _stored_bytes(snap)
    for marker in (b"NOTES-PLAINTEXT-MARK", b"NIFTY-PLAINTEXT-MARK", sn.SQLITE_HEADER):
        assert marker not in stored
    assert not (snap / sn.PLAIN_WORK).exists()                          # no plain copy left beside the backup
    assert all(e["sha256"] != e["plain_sha256"] for e in m["files"])
    assert sn.verify(snap, key=key)["ok"] is True
    result = sn.drill(snap, tmp_path / "scratch", key=key)
    assert result["ok"] is True and result["rows"] == 4 and result["databases"] == 1
    restored = (tmp_path / "scratch" / "orchestrator-state" / "notes.json").read_text(encoding="utf-8")
    assert restored == '{"plain": "NOTES-PLAINTEXT-MARK"}'


def test_an_encrypted_backup_fails_closed_without_its_key_or_with_another_key(root, key_file, tmp_path):
    snap = tmp_path / "snap"
    sn.snapshot(root, snap, key=sn.load_key(key_file))
    assert "no key file given" in sn.verify(snap)["problems"][0]
    assert "no key file given" in sn.drill(snap, tmp_path / "s1")["problems"][0]
    other = tmp_path / "other-key"
    sn.keygen(other)
    wrong = sn.verify(snap, key=sn.load_key(other))
    assert wrong["ok"] is False and "not this backup's key" in wrong["problems"][0]


def test_a_changed_byte_or_swapped_files_fail_authentication(root, key_file, tmp_path):
    key = sn.load_key(key_file)
    snap = tmp_path / "snap"
    m = sn.snapshot(root, snap, key=key)
    notes = snap / "data" / "orchestrator-state" / "notes.json"
    db = snap / "data" / "orchestrator-state" / "orchestrator.sqlite3"
    data = bytearray(notes.read_bytes())
    data[len(sn.ENC_MAGIC) + sn.NONCE_BYTES] ^= 1
    notes.write_bytes(bytes(data))
    assert "notes.json: SHA-256 of the stored file differs" in " ".join(sn.verify(snap, key=key)["problems"])
    # the drill decrypts without the manifest hash: the GCM tag itself refuses the changed file
    drill = sn.drill(snap, tmp_path / "scratch", key=key)
    assert drill["ok"] is False and any("authentication failed" in p for p in drill["problems"])
    assert not (tmp_path / "scratch" / "orchestrator-state" / "notes.json").exists()
    # swapping two whole, intact files (each with a matching manifest hash) is refused by the path bound into each file
    snap = tmp_path / "snap2"
    m = sn.snapshot(root, snap, key=key)
    notes = snap / "data" / "orchestrator-state" / "notes.json"
    db = snap / "data" / "orchestrator-state" / "orchestrator.sqlite3"
    a, b = db.read_bytes(), notes.read_bytes()
    db.write_bytes(b)
    notes.write_bytes(a)
    for e in m["files"]:
        e["sha256"] = sn.sha256(snap / "data" / e["path"])
    (snap / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    swapped = sn.verify(snap, key=key)
    assert sum("authentication failed" in p for p in swapped["problems"]) == 2


def test_keygen_writes_once_owner_only_and_the_cli_never_prints_the_key(tmp_path, capsys):
    path = tmp_path / "k" / "backup-key"
    assert sn.main(["keygen", "--key-file", str(path)]) == 0
    out = capsys.readouterr().out
    key = path.read_bytes()
    assert len(key) == 32 and json.loads(out)["key_id"] == sn.key_id(key)
    assert key.hex() not in out and key.hex()[:16] not in out
    if os.name == "posix":
        assert (path.stat().st_mode & 0o777) == 0o600
    assert sn.main(["keygen", "--key-file", str(path)]) == 3              # never replaced
    assert path.read_bytes() == key
    bad = tmp_path / "short"
    bad.write_bytes(b"x" * 5)
    with pytest.raises(ValueError) as err:
        sn.load_key(bad)
    assert "xxxxx" not in str(err.value)


def test_the_cli_encrypts_verifies_and_drills_with_the_key_file(root, key_file, tmp_path, capsys):
    snap = tmp_path / "snap"
    assert sn.main(["snapshot", "--source", str(root), "--dest", str(snap), "--key-file", str(key_file)]) == 0
    assert json.loads(capsys.readouterr().out)["encrypted"] is True
    assert sn.main(["verify", "--backup", str(snap)]) == 1                 # no key: fail closed
    assert sn.main(["verify", "--backup", str(snap), "--key-file", str(key_file)]) == 0
    assert sn.main(["drill", "--backup", str(snap), "--scratch", str(tmp_path / "s"), "--key-file", str(key_file)]) == 0


def test_the_service_token_and_the_backup_key_never_enter_a_snapshot(root, tmp_path):
    """Root cause (T-1449 review): snapshot.py's secret list lacked service-token (volume_copy.py had it), so the
    nightly snapshot of the data root carried secrets/service-token, and Copy-BackupToDrive.ps1 took it to the disk."""
    m = sn.snapshot(root, tmp_path / "snap")
    paths = {e["path"] for e in m["files"]}
    assert "secrets/service-token" not in paths and "secrets/backup-key" not in paths
    assert m["encryption"] is None and sn.verify(tmp_path / "snap")["ok"] is True


def test_a_plain_file_is_encrypted_from_its_source_without_a_plain_copy(root, key_file, tmp_path, monkeypatch):
    """The first build wrote every file as plain text beside the backup before encrypting it: double the writes to the
    backup disk, and plain text on it for every file. Only a database (the backup API needs a file) goes through
    .plain-work now."""
    def no_plain_copy(*a, **k):
        raise AssertionError("a plain copy of a file was written")

    monkeypatch.setattr(sn.shutil, "copy2", no_plain_copy)
    snap = tmp_path / "snap"
    m = sn.snapshot(root, snap, key=sn.load_key(key_file))
    notes = next(e for e in m["files"] if e["path"].endswith("notes.json"))
    assert notes["bytes"] == len('{"plain": "NOTES-PLAINTEXT-MARK"}') and notes["stored_bytes"] > notes["bytes"]
    assert sn.drill(snap, tmp_path / "scratch", key=sn.load_key(key_file))["ok"] is True


@pytest.mark.parametrize("failure", [OSError(28, "No space left on device"), sqlite3.DatabaseError("malformed"),
                                     ValueError("encrypt failed")])
def test_a_failed_encryption_leaves_no_plain_database_copy(root, key_file, tmp_path, monkeypatch, failure):
    """Review 24 Oct: a database is copied plain to <dest>/.plain-work/current before it is encrypted; only a vanished
    source was handled, so any other failure (full disk, corrupt database, encrypt error) left that plain copy in the
    destination, which Run-Docker keeps for inspection. The snapshot still fails, and no plain text is left behind."""
    real = sn.encrypt_file

    def failing(src, dst, key, aad):
        if sn.is_sqlite(src):
            raise failure
        return real(src, dst, key, aad)

    monkeypatch.setattr(sn, "encrypt_file", failing)
    snap = tmp_path / "snap"
    with pytest.raises(type(failure)):
        sn.snapshot(root, snap, key=sn.load_key(key_file))
    assert not (snap / sn.PLAIN_WORK).exists()
    assert not (snap / "COMPLETE").exists()
    left = b"".join(p.read_bytes() for p in snap.rglob("*") if p.is_file())
    assert b"NIFTY-PLAINTEXT-MARK" not in left
