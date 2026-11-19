"""T-4083 (2): the host watchdog samples the WSL and Docker disk files and the drive's free space once an hour, so a disk file
that grows fast is a warning in the session (before: one daily clean-up record). Fake files and sizes, a fixed clock; no
Docker, no registry. The first values (6 h window, 15 GB warning) are UNCALIBRATED and live in deploy/ops.conf."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t4083", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

GIB = 1024 ** 3
T0 = datetime(2026, 11, 19, 4, 0, tzinfo=timezone.utc).timestamp()   # 09:30 IST


class Sizes:
    """A fake size_on_disk: the disk files' sizes in GiB, changed by the test between runs."""

    def __init__(self, docker=100.0, wsl=40.0):
        self.gib = {"docker.vhdx": docker, "ext4.vhdx": wsl}

    def __call__(self, path):
        return int(self.gib[Path(path).name] * GIB)


PATHS = {"docker": Path("docker.vhdx"), "wsl": Path("ext4.vhdx")}


def run(tmp_path, at, sizes, free_gb=200.0, conf=None, dry_run=False):
    return wd.disk_file_step(tmp_path, int(free_gb * GIB), at, conf or {}, dry_run=dry_run, paths=PATHS, size_of=sizes)


def rows(tmp_path):
    return [json.loads(x) for x in (tmp_path / wd.DISK_FILE_SAMPLES).read_text(encoding="utf-8").splitlines()]


def test_a_sample_is_taken_once_an_hour_not_every_run(tmp_path):
    sizes = Sizes()
    assert run(tmp_path, T0, sizes)["sampled"] is True
    assert run(tmp_path, T0 + 600, sizes)["sampled"] is False       # a watchdog run 10 minutes later: no new sample
    assert run(tmp_path, T0 + 3600, sizes)["sampled"] is True
    got = rows(tmp_path)
    assert len(got) == 2 and got[0] == {"at": T0, "free_gb": 200.0, "docker_gb": 100.0, "wsl_gb": 40.0}


def test_a_dry_run_writes_nothing(tmp_path):
    note = run(tmp_path, T0, Sizes(), dry_run=True)
    assert note["sampled"] is False and not (tmp_path / wd.DISK_FILE_SAMPLES).exists()


def test_a_disk_file_that_grows_fast_is_a_plain_warning_with_its_size_and_window(tmp_path):
    sizes = Sizes()
    run(tmp_path, T0, sizes)
    sizes.gib["ext4.vhdx"] = 40.0 + 6.0
    run(tmp_path, T0 + 3 * 3600, sizes, free_gb=190.0)
    sizes.gib["ext4.vhdx"] = 40.0 + 21.0            # 21 GB in 6 hours: over the 15 GB first value
    note = run(tmp_path, T0 + 6 * 3600, sizes, free_gb=170.0)
    assert note["warn"] == ["wsl_gb"] and note["growth_gb"] == {"docker_gb": 0.0, "wsl_gb": 21.0}
    assert note["free_fell_gb"] == 30.0
    [action] = wd.disk_file_actions(note)
    assert action["service"] == "disk" and action["action"] == "report"
    assert "the WSL disk file grew 21 GB" in action["reason"] and "last 6 h" in action["reason"]
    assert "Docker's disk file" not in action["reason"]


def test_slow_growth_and_a_single_sample_say_nothing(tmp_path):
    sizes = Sizes()
    first = run(tmp_path, T0, sizes)
    assert first["warn"] == [] and first["growth_gb"] == {} and wd.disk_file_actions(first) == []   # one sample: no figure
    sizes.gib["docker.vhdx"] = 104.0
    assert wd.disk_file_actions(run(tmp_path, T0 + 4 * 3600, sizes)) == []


def test_growth_older_than_the_window_is_not_counted(tmp_path):
    sizes = Sizes()
    run(tmp_path, T0, sizes)
    sizes.gib["docker.vhdx"] = 130.0
    run(tmp_path, T0 + 3600, sizes)                  # +30 GB inside an hour: a warning then
    later = run(tmp_path, T0 + 9 * 3600, sizes)      # nine hours on: both old samples are outside the 6 h window
    assert later["samples"] == 1 and later["warn"] == []


def test_the_thresholds_come_from_ops_conf_and_a_bad_value_falls_back(tmp_path):
    sizes = Sizes()
    run(tmp_path, T0, sizes, conf={"DISK_FILE_SAMPLE_MINUTES": "30"})
    sizes.gib["docker.vhdx"] = 105.0
    note = run(tmp_path, T0 + 1800, sizes, conf={"DISK_FILE_SAMPLE_MINUTES": "30", "DISK_FILE_GROWTH_WARN_GB": "4"})
    assert note["sampled"] is True and note["warn"] == ["docker_gb"] and note["warn_gb"] == 4.0
    assert wd._disk_file_conf({"DISK_FILE_GROWTH_WARN_GB": "many"}) == (60, 6, 15.0)


def test_samples_older_than_two_weeks_are_dropped_and_a_missing_file_is_a_gap_not_a_zero(tmp_path):
    sizes = Sizes()
    run(tmp_path, T0, sizes)
    note = wd.disk_file_step(tmp_path, None, T0 + 15 * 86400, {}, dry_run=False, paths={"docker": None, "wsl": PATHS["wsl"]},
                             size_of=sizes)
    got = rows(tmp_path)
    assert len(got) == 1 and got[0]["docker_gb"] is None and got[0]["free_gb"] is None and got[0]["wsl_gb"] == 40.0
    assert note["warn"] == []


def test_the_paths_follow_dockers_settings_and_the_distros_base_path(tmp_path):
    docker = tmp_path / "wsl-data" / "disk"
    docker.mkdir(parents=True)
    (docker / "docker_data.vhdx").write_bytes(b"x")
    distro = tmp_path / "Ubuntu"
    distro.mkdir()
    (distro / "ext4.vhdx").write_bytes(b"x")
    settings = tmp_path / "appdata" / "Docker"
    settings.mkdir(parents=True)
    (settings / "settings-store.json").write_text(json.dumps({"CustomWslDistroDir": str(tmp_path / "wsl-data")}), encoding="utf-8")
    found = wd.disk_file_paths({"APPDATA": str(tmp_path / "appdata"), "LOCALAPPDATA": str(tmp_path / "none")},
                               wsl_base=lambda: "\\\\?\\" + str(distro))
    assert found["docker"] == docker / "docker_data.vhdx" and found["wsl"] == distro / "ext4.vhdx"
    missing = wd.disk_file_paths({"APPDATA": str(tmp_path / "nothing"), "LOCALAPPDATA": str(tmp_path / "none")},
                                 wsl_base=lambda: str(tmp_path / "no-distro"))
    assert missing == {"docker": None, "wsl": None}
