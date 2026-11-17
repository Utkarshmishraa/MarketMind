"""16 Nov 2026 (storage audit): the raw capture's 20 GB floor could never fire: the container sees the Docker disk
(891 GB free in the VM) while D:, which holds that disk file, fills. The host watchdog writes D:'s free space into the
archive outbox (the collector's existing read-only bind); the raw spool judges on the smaller of the two. Only the raw
capture: the tick spool (bars, alerts) keeps its own view. Fixed clock, temp files."""
import json
from pathlib import Path

from collector import raw_capture as rc
from collector import spool as tick_spool

NOW = 1_763_300_000.0


def facts(tmp_path: Path, free_gb: float, age_s: float = 60.0) -> Path:
    path = tmp_path / "host-disk.json"
    path.write_text(json.dumps({"schema": "mm.host_disk.v1", "at_epoch": NOW - age_s, "free_gb": free_gb}), encoding="utf-8")
    return path


def test_the_host_drive_below_the_floor_stops_raw_writes(tmp_path, monkeypatch):
    monkeypatch.setenv(rc.HOST_DISK_FILE_ENV, str(facts(tmp_path, 15.0)))   # D: 15 GB free, the VM disk ~900 GB
    monkeypatch.setattr(rc, "_disk_free_mb", lambda p: 900_000.0)
    spool = rc.RawSpool(tmp_path / "raw", min_free_mb=20_000, clock=lambda: NOW)
    assert spool._free_mb is rc.raw_disk_free_mb                         # the default judges on the host drive too
    spool._free_mb = lambda p: rc.raw_disk_free_mb(p, now=lambda: NOW)
    assert spool.append(NOW, 0, [{"instrument_token": 1, "last_price": 1.0}]) == 0   # old code: written (VM disk free)
    assert spool.refused_disk == 1 and spool.free_mb == 15 * 1024


def test_a_stale_or_missing_host_file_leaves_the_containers_own_view(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "_disk_free_mb", lambda p: 900_000.0)   # a fixed disk (a shared temp disk moves)
    own = 900_000.0
    assert rc.raw_disk_free_mb(tmp_path, facts_file=facts(tmp_path, 1.0, age_s=4000), now=lambda: NOW) == own
    assert rc.raw_disk_free_mb(tmp_path, facts_file=tmp_path / "none.json", now=lambda: NOW) == own
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert rc.host_drive_free_mb(bad, now=lambda: NOW) is None
    assert rc.host_drive_free_mb(facts(tmp_path, 80.0), now=lambda: NOW) == 80 * 1024


def test_the_tick_spool_keeps_its_own_disk_view():
    # the bars and the alert path never stop for the host drive: the tick spool's default is the plain disk view
    assert "raw_disk_free_mb" not in Path(tick_spool.__file__).read_text(encoding="utf-8")


def test_the_capture_health_says_when_the_d_drive_reading_is_missing_old_or_unreadable(tmp_path, monkeypatch):
    # review 17 Nov 2026: old code left the block "ok" with no word while the guard judged on the Docker disk alone
    health = rc.CaptureHealth(clock=lambda: 0, in_session=lambda _e: False)

    def view():
        return health.view(NOW, expected=0, subscribed=set(), connections=[], spool={}, since=None)

    monkeypatch.setenv(rc.HOST_DISK_FILE_ENV, str(facts(tmp_path, 80.0)))
    fresh = view()
    assert fresh["level"] == "ok" and not any("D:" in c for c in fresh["checks"])
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    for path in (tmp_path / "none.json", facts(tmp_path, 80.0, age_s=4000), bad):
        monkeypatch.setenv(rc.HOST_DISK_FILE_ENV, str(path))
        got = view()
        assert got["level"] == "check" and any("D: free-space reading is missing, old or unreadable" in c
                                               for c in got["checks"]), got
    in_session = rc.CaptureHealth(clock=lambda: 0, in_session=lambda _e: True)
    got = in_session.view(NOW, expected=1, subscribed={1}, connections=[{"state": "connected"}], spool={}, since=None)
    assert got["level"] in ("check", "act") and any("D:" in c for c in got["checks"])


def test_a_file_stamped_by_a_host_clock_slightly_ahead_still_counts(tmp_path):
    # review 17 Nov 2026 (B1): old code ignored the file whenever the container clock was even 1 s behind the host
    assert rc.host_drive_free_mb(facts(tmp_path, 15.0, age_s=-60), now=lambda: NOW) == 15 * 1024
    assert rc.host_drive_free_mb(facts(tmp_path, 15.0, age_s=-900), now=lambda: NOW) is None   # far ahead: not trusted