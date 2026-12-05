"""16 Nov 2026 (storage audit): the watchdog writes the data drive's free space into the archive outbox, the one host
folder the collector already binds read-only, so the raw capture's floor sees D: and not only the Docker disk."""
import importlib.util
import json
import sys
from collections import namedtuple
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
Usage = namedtuple("Usage", "total used free")


@pytest.fixture(scope="module")
def watchdog():
    spec = importlib.util.spec_from_file_location("mm_watchdog_hostdisk", ROOT / "deploy" / "docker" / "watchdog.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_facts_file_holds_the_drive_free_space_the_collector_reads(watchdog, tmp_path):
    body = watchdog.write_host_disk_facts(tmp_path, Usage(300 * 1024**3, 285 * 1024**3, 15 * 1024**3), 1_763_300_000.0,
                                          {"DISK_FREE_FLOOR_GB": "60"})
    saved = json.loads((tmp_path / watchdog.HOST_DISK_FILE).read_text(encoding="utf-8"))
    assert saved == body and saved["free_gb"] == 15.0 and saved["at_epoch"] == 1_763_300_000 and saved["warn_gb"] == 60.0
    sys.path.insert(0, str(ROOT / "core"))
    from collector import raw_capture as rc
    assert rc.HOST_DISK_FILE.name == watchdog.HOST_DISK_FILE                    # the collector reads this very file
    assert rc.host_drive_free_mb(tmp_path / watchdog.HOST_DISK_FILE, now=lambda: 1_763_300_060.0) == 15 * 1024


def test_no_outbox_folder_writes_nothing(watchdog, tmp_path):
    with pytest.raises(FileNotFoundError):
        watchdog.write_host_disk_facts(tmp_path / "none", Usage(1, 0, 1), 0.0, {})


def test_the_collector_reads_it_through_its_existing_archive_outbox_bind():
    feed = (ROOT / "deploy" / "docker" / "compose.feed.yaml").read_text(encoding="utf-8")
    assert "/archive-outbox" in feed and "target: /var/lib/core/archive-outbox" in feed


def test_a_failed_write_is_reported_not_swallowed(watchdog, tmp_path):
    """T-3788 (review 17 Nov 2026): the watchdog swallowed the write error, so the raw capture's D: guard could switch off
    unseen. The step now returns a plain line that reaches status.json (System) and makes the run an incident."""
    usage = Usage(300 * 1024**3, 285 * 1024**3, 15 * 1024**3)
    assert watchdog.host_disk_facts_step(tmp_path, usage, 1_763_300_000.0, {}) == {}
    out = watchdog.host_disk_facts_step(tmp_path / "none", usage, 1_763_300_000.0, {})
    line = out["host_facts_error"]
    assert "could not be written" in line and "FileNotFoundError" in line and "does not see D: fill" in line
    assert out["host_facts_incident"] is False                 # no outbox folder at all: the line only
    report = {"at": "20261117T000000Z", "actions": [], "disk": {"level": "ok", **out}}
    assert watchdog.status_body(report, interval_seconds=60)["host_disk_facts"] == line
    assert watchdog.status_body({**report, "disk": {"level": "ok"}}, interval_seconds=60)["host_disk_facts"] is None
    blocked = tmp_path / "outbox"
    (blocked / watchdog.HOST_DISK_FILE).mkdir(parents=True)    # the file's place is taken: the write fails in a real outbox
    failed = watchdog.host_disk_facts_step(blocked, usage, 1_763_300_000.0, {})
    assert failed["host_facts_incident"] is True and "could not be written" in failed["host_facts_error"]
    run = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert 'disk.get("host_facts_incident")' in run.split('write_incident(state_dir / "incidents.jsonl", report)')[0][-600:]
