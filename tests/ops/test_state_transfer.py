"""state_transfer.py: move a MarketMind install's data (never its secrets) between two WSL instances (7 Oct 2026)."""
from __future__ import annotations

import io
import json
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import state_transfer as st  # noqa: E402


@pytest.fixture
def site(tmp_path, monkeypatch):
    repo = tmp_path / "marketmind"
    (repo / "mia" / "orchestrator" / "data").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "tracked.txt").write_text("code")
    subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
    db = repo / "mia" / "orchestrator" / "data" / "orchestrator.sqlite3"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, what TEXT)")
    con.execute("INSERT INTO decisions (what) VALUES ('approved NIFTY')")
    con.commit()                                          # stays open: the copy must still be consistent
    (repo / "mia" / "athena" / "app" / "ai").mkdir(parents=True)
    (repo / "mia" / "athena" / "app" / "ai" / ".env.local").write_text("KITE_API_SECRET=x")
    (repo / "mia" / "kite_token.json").write_text("{}")
    (repo / "aiad" / "apps" / "web" / "node_modules" / "x").mkdir(parents=True)
    (repo / "aiad" / "apps" / "web" / "node_modules" / "x" / "index.js").write_text("")
    (repo / "mia" / "recorder.jsonl").write_text("tick\n")
    (repo / "link").symlink_to(repo / "tracked.txt")
    varlib = tmp_path / "varlib"
    (varlib / "archive").mkdir(parents=True)
    (varlib / "archive" / "2026-10-07.json").write_text("[1]")
    monkeypatch.setenv("STATE_REPO", str(repo))
    monkeypatch.setenv("STATE_VARLIB", str(varlib))
    monkeypatch.setenv("STATE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("STATE_SYSTEMCTL", "0")
    yield {"repo": repo, "db": db, "con": con, "varlib": varlib, "out": tmp_path / "state.tgz"}
    con.close()


def names(path: Path) -> set[str]:
    with tarfile.open(path) as tar:
        return set(tar.getnames())


def test_export_carries_data_and_never_secrets_build_output_or_symlinks(site):
    m = st.write_archive(site["out"], quiet=True)
    got = names(site["out"])
    assert "repo/mia/orchestrator/data/orchestrator.sqlite3" in got
    assert "repo/mia/recorder.jsonl" in got
    assert "abs/" + str(site["varlib"] / "archive" / "2026-10-07.json").lstrip("/") in got
    assert not any(".env" in n or "token" in n or "node_modules" in n or n.endswith("-wal") for n in got)
    assert "repo/tracked.txt" not in got and "repo/link" not in got
    refused = "\n".join(m["refused"])
    assert ".env.local" in refused and "kite_token.json" in refused and "symlink" in refused
    db = next(f for f in m["files"] if f["name"].endswith("orchestrator.sqlite3"))
    assert db["kind"] == "sqlite"


def test_import_round_trip_restores_data_and_saves_the_current_state_first(site):
    st.write_archive(site["out"], quiet=True)
    site["con"].execute("DELETE FROM decisions")
    site["con"].commit()
    site["con"].close()
    (site["repo"] / "mia" / "recorder.jsonl").write_text("changed\n")
    st.restore(site["out"], assume_yes=True)
    con = sqlite3.connect(site["db"])
    assert con.execute("SELECT what FROM decisions").fetchall() == [("approved NIFTY",)]
    con.close()
    assert (site["repo"] / "mia" / "recorder.jsonl").read_text() == "tick\n"
    assert not Path(str(site["db"]) + "-wal").exists() or Path(str(site["db"]) + "-wal").stat().st_size == 0
    backups = list(Path(st.backup_dir()).glob("before-import-*.tgz"))
    assert len(backups) == 1 and "repo/mia/recorder.jsonl" in names(backups[0])


def _rewrite(src: Path, dst: Path, edit) -> None:
    with tarfile.open(src) as tin, tarfile.open(dst, "w:gz") as tout:
        for m in tin.getmembers():
            data = tin.extractfile(m).read()
            m, data = edit(m, data)
            m.size = len(data)
            tout.addfile(m, io.BytesIO(data))


def test_a_tampered_archive_changes_nothing(site, tmp_path):
    st.write_archive(site["out"], quiet=True)
    bad = tmp_path / "bad.tgz"
    _rewrite(site["out"], bad, lambda m, d: (m, b"evil\n" if m.name.endswith("recorder.jsonl") else d))
    (site["repo"] / "mia" / "recorder.jsonl").write_text("current\n")
    with pytest.raises(SystemExit):
        st.restore(bad, assume_yes=True)
    assert (site["repo"] / "mia" / "recorder.jsonl").read_text() == "current\n"
    assert not list(Path(st.backup_dir()).glob("*.tgz"))


def test_entries_outside_repo_and_abs_or_with_dotdot_are_refused(site):
    for bad in ("../etc/passwd", "repo/../../etc/passwd", "etc/mia/athena.env", "/abs/x", "repo"):
        with pytest.raises(ValueError):
            st.target_path(bad, site["repo"])
    assert st.target_path("repo/mia/x.db", site["repo"]) == site["repo"] / "mia" / "x.db"
    assert st.target_path("abs/var/lib/aiad/a", site["repo"]) == Path("/var/lib/aiad/a")


def test_not_a_state_file(site, tmp_path):
    other = tmp_path / "other.tgz"
    with tarfile.open(other, "w:gz") as tar:
        blob = json.dumps({"format": "marketmind-session/1"}).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(blob)
        tar.addfile(info, io.BytesIO(blob))
    with pytest.raises(SystemExit):
        st.restore(other, assume_yes=True)
