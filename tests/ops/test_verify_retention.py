"""T-450 (01 P3): verify / go-no-go reports are archived (verified tarball) after 400 days, then removed; the daily
`marketmind logs archive-incidents` run (watchdog) covers them too. Runs on temp folders only."""
from __future__ import annotations

import argparse
import os
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "mia"))
pytest.importorskip("market_observability")
import mm_logs  # noqa: E402
from market_observability import archive as arch  # noqa: E402
from market_observability import settings  # noqa: E402


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    logs = tmp_path / "log"
    (logs / "verify").mkdir(parents=True)
    (logs / "incidents").mkdir()
    monkeypatch.setenv("SESSION_LOG_DIR", str(logs))
    monkeypatch.delenv("MARKETMIND_VERIFY_DIR", raising=False)
    monkeypatch.setenv("SESSION_ARCHIVE_ROOT", str(tmp_path / "archive"))
    monkeypatch.setenv("MIA_LOG_CONFIG", str(ROOT / "mia" / "config" / "logging.yaml"))
    settings.reload()
    yield logs, tmp_path / "archive"
    settings.reload()


def _write(folder: Path, name: str, age_days: int) -> Path:
    p = folder / name
    p.write_text("report " + name, encoding="utf-8")
    t = (datetime.now(timezone.utc) - timedelta(days=age_days)).timestamp()
    os.utime(p, (t, t))
    return p


def test_config_keeps_verify_reports_400_days():
    settings.reload()
    assert int(settings.get("retention", "verify_reports_days")) == 400


def test_verify_reports_older_than_400_days_are_archived_then_removed(dirs):
    logs, archive = dirs
    verify = logs / "verify"
    old_day = (datetime.now(timezone.utc) - timedelta(days=410)).strftime("%Y%m%d")
    new_day = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y%m%d")
    _write(verify, f"{old_day}-081500.md", 410)
    _write(verify, "go-no-go-old.md", 405)        # name without a day: the file's mtime decides
    keep_named = _write(verify, f"{new_day}-081500.md", 10)
    keep_recent = _write(verify, "go-no-go-recent.md", 399)
    assert mm_logs.archive_verify(argparse.Namespace()) == 0
    assert sorted(p.name for p in verify.glob("*.md")) == sorted([keep_named.name, keep_recent.name])
    tarballs = sorted(archive.glob("*/*/verify-*.tar.gz"))
    assert tarballs and all(arch.verify_file(t) for t in tarballs)
    names = sorted(n for t in tarballs for n in tarfile.open(t).getnames())
    assert names == sorted([f"{old_day}-081500.md", "go-no-go-old.md"])


def test_failed_archive_keeps_the_reports(dirs, tmp_path, monkeypatch):
    logs, _ = dirs
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setenv("SESSION_ARCHIVE_ROOT", str(blocker / "sub"))
    old = _write(logs / "verify", "go-no-go-old.md", 500)
    assert mm_logs.archive_verify(argparse.Namespace()) == 1
    assert old.exists()


def test_daily_archive_incidents_run_includes_verify_reports(dirs):
    logs, archive = dirs
    _write(logs / "verify", "go-no-go-old.md", 450)
    assert mm_logs.archive_incidents(argparse.Namespace()) == 0
    assert not (logs / "verify" / "go-no-go-old.md").exists()
    assert list(archive.glob("*/*/verify-*.tar.gz"))


def test_missing_verify_folder_is_not_an_error(dirs, monkeypatch, tmp_path):
    monkeypatch.setenv("MARKETMIND_VERIFY_DIR", str(tmp_path / "nope"))
    assert mm_logs.archive_verify(argparse.Namespace()) == 0
