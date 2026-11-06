"""T-2603: the host watchdog's memory series. Before it no per-container memory history existed (ideas grew 432 MiB ->
1.3 GB over 14-21 Oct unseen). Fake `docker stats` output, a fixed clock; Docker is never called."""
import importlib.util
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t2603", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

NOW = datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc).timestamp()   # Mon 2 Nov 09:30 IST
CFG = wd.memory_series_conf({})
ROWS = [{"name": "marketmind-prod-ideas", "service": "ideas", "status": "running", "health": "healthy"},
        {"name": "marketmind-prod-feed-collector", "service": "collector", "status": "running", "health": "healthy"},
        {"name": "marketmind-prod-trades", "service": "trades", "status": "exited", "health": None}]
IDS = {"ideas": {"started_at": "2026-11-02T03:45:00Z"}, "collector": {"started_at": "2026-11-01T03:00:00Z"},
       "trades": {"started_at": "2026-11-01T03:00:00Z"}}
STATS = "marketmind-prod-ideas\t463.2MiB / 4GiB\t12.50%\nmarketmind-prod-feed-collector\t1.2GiB / 2GiB\t40.00%\n"


class FakeDocker:
    def __init__(self, out=STATS):
        self.calls, self.out = [], out

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, self.out, "")


def test_docker_stats_sizes_are_read_in_mb():
    assert wd.mem_mb("463.2MiB") == 463.2 and wd.mem_mb("4GiB") == 4096.0 and wd.mem_mb("1.3GB") == 1331.2
    assert wd.mem_mb("512KiB") == 0.5 and wd.mem_mb("--") is None
    assert wd.parse_stats(STATS + "bad line\n") == {"marketmind-prod-ideas": (463.2, 4096.0, 12.5),
                                                    "marketmind-prod-feed-collector": (1228.8, 2048.0, 40.0)}


def test_a_sample_at_each_container_start_then_hourly_and_never_for_a_stopped_one():
    assert wd.memory_due(ROWS, IDS, {}, NOW) == {"ideas": "start", "collector": "start"}
    last = {"ideas": {"at": NOW - 3599, "started_at": IDS["ideas"]["started_at"]},
            "collector": {"at": NOW - 3600, "started_at": IDS["collector"]["started_at"]}}
    assert wd.memory_due(ROWS, IDS, last, NOW) == {"collector": "hourly"}
    restarted = {**IDS, "ideas": {"started_at": "2026-11-02T03:59:00Z"}}
    assert wd.memory_due(ROWS, restarted, last, NOW) == {"ideas": "start", "collector": "hourly"}


def test_the_step_appends_names_and_numbers_only_and_waits_an_hour(tmp_path):
    docker, state, new = FakeDocker(), {}, {}
    note = wd.memory_series_step(ROWS, IDS, state, new, NOW, CFG, state_dir=tmp_path, dry_run=False, docker=docker)
    assert note["sampled"] == ["collector", "ideas"]
    assert docker.calls == [("stats", "--no-stream", "--format", "{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}",
                             "marketmind-prod-feed-collector", "marketmind-prod-ideas")]
    rows = [json.loads(x) for x in (tmp_path / "memory.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {tuple(sorted(r)) for r in rows} == {("at", "cpu_pct", "limit_mb", "name", "service", "started_at", "used_mb", "why")}
    assert [(r["service"], r["used_mb"], r["limit_mb"], r["why"]) for r in rows] == [
        ("collector", 1228.8, 2048.0, "start"), ("ideas", 463.2, 4096.0, "start")]
    assert [r["cpu_pct"] for r in rows] == [40.0, 12.5]   # T-2991
    # the next minute: nothing is due, Docker is not asked
    again = FakeDocker()
    wd.memory_series_step(ROWS, IDS, new, {}, NOW + 60, CFG, state_dir=tmp_path, dry_run=False, docker=again)
    assert again.calls == []
    # an hour later both are sampled again and appended
    later = {}
    wd.memory_series_step(ROWS, IDS, new, later, NOW + 3600, CFG, state_dir=tmp_path, dry_run=False, docker=FakeDocker())
    assert len((tmp_path / "memory.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    assert later["memory_series"]["ideas"]["at"] == NOW + 3600


def test_rows_older_than_the_kept_days_are_trimmed_once_a_day(tmp_path):
    old = datetime.fromtimestamp(NOW - 15 * 86400, timezone.utc).isoformat()
    kept = datetime.fromtimestamp(NOW - 13 * 86400, timezone.utc).isoformat()
    (tmp_path / "memory.jsonl").write_text(json.dumps({"at": old, "service": "ideas"}) + "\n"
                                           + json.dumps({"at": kept, "service": "ideas"}) + "\n", encoding="utf-8")
    new = {}
    wd.memory_series_step(ROWS, IDS, {}, new, NOW, CFG, state_dir=tmp_path, dry_run=False, docker=FakeDocker())
    lines = (tmp_path / "memory.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["at"] for x in lines][0] == kept and len(lines) == 3
    assert new["memory_series_trimmed"] == "2026-11-02"


def test_a_dry_run_asks_nothing_and_writes_nothing(tmp_path):
    docker = FakeDocker()
    note = wd.memory_series_step(ROWS, IDS, {}, {}, NOW, CFG, state_dir=tmp_path, dry_run=True, docker=docker)
    assert note["due"] == ["collector", "ideas"] and docker.calls == [] and not (tmp_path / "memory.jsonl").exists()


def test_the_warn_limits_reach_the_status_file_ideas_reads():
    report = {"at": "20261102T040000Z", "actions": [], "disk": {"level": "ok"},
              "memory_series_limits": {"warn_pct": 75.0, "growth_mb_per_hour": 50.0}}
    assert wd.status_body(report, interval_seconds=60)["memory_series_limits"] == {"warn_pct": 75.0, "growth_mb_per_hour": 50.0}
    assert wd.memory_series_conf({"MEMORY_SERIES_WARN_PCT": "80", "MEMORY_SERIES_KEEP_DAYS": "x"})["warn_pct"] == 80.0


def test_t2926_every_sample_write_replaces_the_file_so_a_bind_mount_sees_it(tmp_path):
    """T-2926: the second sample of a day was appended in place (same file), which the ideas container's Windows bind
    mount kept serving from a cached copy (2-3 h old rows). Now each write is a new file (os.replace)."""
    state, new = {}, {}
    wd.memory_series_step(ROWS, IDS, state, new, NOW, CFG, state_dir=tmp_path, dry_run=False, docker=FakeDocker())
    first = (tmp_path / "memory.jsonl").stat().st_ino
    later = {}
    wd.memory_series_step(ROWS, IDS, new, later, NOW + 3600, CFG, state_dir=tmp_path, dry_run=False, docker=FakeDocker())
    assert (tmp_path / "memory.jsonl").stat().st_ino != first          # old code: the same inode (appended)
    assert len((tmp_path / "memory.jsonl").read_text(encoding="utf-8").splitlines()) == 4
    assert not (tmp_path / "memory.jsonl.tmp").exists()
