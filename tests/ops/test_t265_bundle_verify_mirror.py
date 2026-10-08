"""T-265 (ADR-4): the nightly bundle runs after the batches, `marketmind session verify` re-checks every sha256 and
exits non-zero on a mismatch, and an off-VM mirror (Windows %LOCALAPPDATA%\\MarketMind\\bundles through /mnt/c)
receives verified copies. Mirror copies are trimmed after N days; source evidence is never deleted.
Temp folders stand in for /var/lib/mia/archive and /mnt/c/Users; no services, no journald, no Kite."""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "mia"))
import session_bundle as sb  # noqa: E402
from market_observability import settings  # noqa: E402

TODAY = date(2026, 10, 8)


class Quiet:
    """Stands in for session_bundle.Reporter (no telemetry thread, records warnings)."""
    def __init__(self):
        self.warnings = []

    def warn(self, day, kind, text):
        self.warnings.append((day, kind, text))

    def info(self, *a, **k):
        pass


def make_bundle(root: Path, day: str, mirror_status: str = "unavailable") -> Path:
    folder = sb.bundle_dir(root, day)
    (folder / "scoreboard").mkdir(parents=True)
    with gzip.open(folder / "ops_events.jsonl.gz", "wt") as fh:
        fh.write('{"event_id": "e1"}\n')
    (folder / "scoreboard" / f"scoreboard_{day}_live.json").write_text('{"labelled": 3}')
    (folder / f"session-host-{day}.tgz").write_bytes(os.urandom(2048))
    manifest = {"format": sb.FORMAT, "session_date": day, "complete": True, "incomplete_reasons": [],
                "created_at": f"{day}T19:20:00+05:30", "files": sb.file_entries(folder)}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "mirror-status.json").write_text(json.dumps({"status": mirror_status}))
    return folder


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and p.name != "mirror-status.json"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    users = tmp_path / "mnt-c-Users"
    for name in ("Default", "Public", "Utkarsh Mishra", "guest"):
        (users / name / "AppData" / "Local").mkdir(parents=True)
    (users / "Utkarsh Mishra" / "AppData" / "Local" / "MarketMind" / "incidents").mkdir(parents=True)
    monkeypatch.setenv("SESSION_ARCHIVE_ROOT", str(tmp_path / "archive"))
    monkeypatch.setenv("SESSION_WIN_USERS", str(users))
    monkeypatch.setenv("SESSION_MIRROR", "auto")
    monkeypatch.setenv("SESSION_LOG_DIR", str(tmp_path / "log"))
    monkeypatch.delenv("MIA_LOG_CONFIG", raising=False)
    settings.reload()
    yield tmp_path / "archive", users / "Utkarsh Mishra" / "AppData" / "Local" / "MarketMind" / "bundles"
    settings.reload()


# (3) nightly bundle after the batches + verify ────────────────────────────────
def test_bundle_timer_runs_after_the_batches_with_a_morning_retry():
    unit = (ROOT / "deploy" / "systemd" / "marketmind-session-bundle.service").read_text()
    timer = (ROOT / "deploy" / "systemd" / "marketmind-session-bundle.timer").read_text()
    assert "After=" in unit and "mia-batches.service" in unit and "session_bundle.py run" in unit
    assert "OnCalendar=Mon..Fri 19:20 Asia/Kolkata" in timer and "OnCalendar=Tue..Sat 08:00 Asia/Kolkata" in timer
    assert "Persistent=true" in timer
    assert set(settings.get("bundle", "required_jobs")) >= {"market_events", "minute_history", "scoreboard"}


def test_marketmind_session_verify_is_routed_to_the_bundle_checker():
    text = (ROOT / "scripts" / "marketmind.sh").read_text()
    assert 'bundle-verify|verify) shift; exec python3 "$SUITE_DIR/scripts/session_bundle.py" verify' in text


def _verify_cli(archive: Path, *extra: str, mirror: str = "") -> subprocess.CompletedProcess:
    run_env = {**os.environ, "SESSION_ARCHIVE_ROOT": str(archive), "SESSION_MIRROR": mirror}
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "session_bundle.py"), "verify", *extra],
                          capture_output=True, text=True, env=run_env, timeout=60)


def test_session_verify_exit_codes_ok_mismatch_and_nothing(tmp_path):
    archive = tmp_path / "archive"
    assert _verify_cli(archive).returncode == 2                          # no bundle yet
    folder = make_bundle(archive, "2026-10-07")
    make_bundle(archive, "2026-10-08")
    res = _verify_cli(archive)
    assert res.returncode == 0 and "2026-10-07: OK" in res.stdout and "2026-10-08: OK" in res.stdout
    with open(folder / "ops_events.jsonl.gz", "ab") as fh:              # one flipped byte in the evidence
        fh.write(b"x")
    res = _verify_cli(archive)
    assert res.returncode == 1 and "checksum mismatch ops_events.jsonl.gz" in res.stdout
    assert _verify_cli(archive, "--date", "2026-10-08").returncode == 0


def test_session_verify_also_fails_on_a_corrupted_mirror_copy(env):
    archive, mirror = env
    make_bundle(archive, "2026-10-08")
    assert sb.mirror_pending(Quiet(), archive, TODAY)["mirrored"] == ["2026-10-08"]
    copy = sb.bundle_dir(mirror, "2026-10-08")
    assert _verify_cli(archive, mirror=str(mirror)).returncode == 0
    (copy / "scoreboard" / "scoreboard_2026-10-08_live.json").write_text("tampered")
    res = _verify_cli(archive, mirror=str(mirror))
    assert res.returncode == 1 and "mirror FAILED" in res.stdout


# (4) off-VM mirror ────────────────────────────────────────────────────────────
def test_auto_mirror_is_the_owners_localappdata_marketmind_bundles(env):
    _, mirror = env
    assert sb.mirror_root() == mirror                                    # the profile with a MarketMind folder wins


def test_auto_mirror_is_unresolved_when_profiles_cannot_be_told_apart(env, tmp_path, monkeypatch):
    users = tmp_path / "two-users"
    for name in ("a", "b"):
        (users / name / "AppData" / "Local").mkdir(parents=True)
    monkeypatch.setenv("SESSION_WIN_USERS", str(users))
    assert sb.windows_localappdata() is None
    assert sb.mirror_root() == sb.NO_WINDOWS_PROFILE                     # mirror() then warns "unavailable"


def test_mirror_backfills_missed_bundles_with_verified_copies_and_leaves_the_source_alone(env):
    archive, mirror = env
    sources = {d: make_bundle(archive, d) for d in ("2026-10-06", "2026-10-07", "2026-10-08")}
    before = {d: snapshot(f) for d, f in sources.items()}
    out = sb.mirror_pending(Quiet(), archive, TODAY)
    assert out["mirrored"] == ["2026-10-06", "2026-10-07", "2026-10-08"] and out["failed"] == []
    for day, folder in sources.items():
        assert snapshot(folder) == before[day]                           # source evidence unchanged
        assert sb.verify_folder(sb.bundle_dir(mirror, day)) == []        # copy verifies on the Windows side
        assert json.loads((folder / "mirror-status.json").read_text())["status"] == "verified"
    assert sb.mirror_pending(Quiet(), archive, TODAY)["mirrored"] == []  # idempotent


def test_mirror_copies_older_than_keep_days_are_trimmed_only_while_the_source_verifies(env, monkeypatch):
    archive, mirror = env
    monkeypatch.setenv("MIA_ARCHIVE_MIRROR_KEEP_DAYS", "30")
    settings.reload()
    old_ok = make_bundle(archive, "2026-08-03")
    old_bad = make_bundle(archive, "2026-08-04")
    for folder in (old_ok, old_bad):                                     # copies made back then
        sb.copy_plain(folder, sb.bundle_dir(mirror, folder.name.removeprefix("bundle-")))
    orphan = sb.bundle_dir(mirror, "2026-08-05")                         # no local bundle any more
    sb.copy_plain(old_ok, orphan)
    with open(old_bad / "ops_events.jsonl.gz", "ab") as fh:
        fh.write(b"x")                                                   # local copy corrupted: mirror is the good one
    make_bundle(archive, "2026-10-08")
    out = sb.mirror_pending(Quiet(), archive, TODAY)
    assert out["removed_mirror_copies"] == ["2026-08-03"]
    assert set(out["kept_mirror_copies"]) == {"2026-08-04", "2026-08-05"}
    assert not sb.bundle_dir(mirror, "2026-08-03").exists() and orphan.exists()
    assert sb.bundle_dir(mirror, "2026-08-04").exists()
    assert old_ok.exists() and old_bad.exists()                          # source bundles never deleted
    assert out["mirrored"] == ["2026-10-08"]                             # out-of-window days are not re-copied


def test_unreachable_mirror_warns_and_deletes_nothing(env, tmp_path, monkeypatch):
    archive, _ = env
    monkeypatch.setenv("SESSION_MIRROR", str(tmp_path / "no-drive" / "sessions"))
    folder = make_bundle(archive, "2026-10-08")
    before = snapshot(folder)
    rep = Quiet()
    status = sb.mirror(folder, "2026-10-08", rep)
    assert status["status"] == "unavailable" and rep.warnings[0][1] == "mirror-unavailable"
    assert sb.mirror_pending(rep, archive, TODAY) == {"mirrored": [], "failed": [], "removed_mirror_copies": [],
                                                      "kept_mirror_copies": []}
    assert snapshot(folder) == before


def test_shipped_config_mirrors_to_windows_and_keeps_copies_for_a_set_window():
    settings.reload()
    assert settings.get("archive", "mirror") == "auto"
    assert int(settings.get("archive", "mirror_keep_days")) > 0
