"""4 Nov 2026 08:38 IST: `scripts\\mm.ps1 start` printed "collector start FAILED (Run-Docker exit 1)" while
marketmind-prod-collector was running healthy on collector:49de133f, and stopped before the health wait, the readiness
checks and the Kite-login prompt.

Root cause: the morning start always ran Run-Docker -Action feed-up -StartOnly; inside the change freeze Run-Docker
refused -StartOnly for a RUNNING collector (`-not ($StartOnly -and -not $FeedRunning)`), and the start reported the
refusal as a failed start, quoting the PowerShell throw's last line (its FullyQualifiedErrorId) instead of the reason.

Fixed clocks and a fake docker (no container is started, no Kite, no secret). Fails on the old code: the collector
was started again (feed-up ran) and the start returned 1."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_collector_start", ROOT / "deploy" / "docker" / "rest_cycle.py")
IST = rc.POLICY.session_module().IST
WED = date(2026, 11, 4)
WANT_ID, OTHER_ID = "sha256:" + "a" * 64, "sha256:" + "b" * 64
FREEZE_THROW = ("T-2123: the collector is not changed 08:15-15:45 IST on trading day 2026-11-04 (no override)\n"
                "At D:\\MarketMind\\deploy\\docker\\Run-Docker.ps1:141 char:9\n"
                "+         throw \"T-2123: the collector is not changed ...\"\n"
                "    + CategoryInfo          : OperationStopped: (T-2123: ...:String) [], RuntimeException\n"
                "    + FullyQualifiedErrorId : T-2123: the collector is not changed")


class FakeDocker:
    """The docker CLI and Run-Docker as the morning start sees them."""

    def __init__(self, *, collector: str | None, image: str = WANT_ID, health: str = "healthy", feed_exit: int = 0,
                 feed_out: str = "done", starts_collector: bool = False):
        self.collector, self.image, self.health = collector, image, health
        self.feed_exit, self.feed_out, self.starts_collector = feed_exit, feed_out, starts_collector
        self.commands, self.lines = [], []
        self.clock = datetime(2026, 11, 4, 8, 38, tzinfo=IST).astimezone(timezone.utc)

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        joined = " ".join(map(str, argv))
        if "Run-Docker.ps1" in joined and "feed-up" in argv:
            if self.starts_collector:
                self.collector = "running"
            return self.feed_exit, self.feed_out
        if "Run-Docker.ps1" in joined or "mm.ps1" in joined:
            return 0, "done"
        if argv[:4] == ["docker", "inspect", "--type", "container"]:
            if self.collector != "running":
                return 1, "Error: No such container: marketmind-prod-collector"
            return 0, json.dumps([{"State": {"Running": True, "Health": {"Status": self.health}}, "Image": self.image}])
        if argv[:3] == ["docker", "image", "inspect"]:
            return 0, WANT_ID + "\n"
        if argv[:2] == ["docker", "ps"]:
            return 0, "\n".join(f"{s} Up 40 minutes (healthy)" for s in rc.TIER1)
        if any(str(a).endswith("go_no_go.py") for a in argv):
            return 0, "MORNING GO / NO-GO"
        return 0, "POLICY OK"

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        raise AssertionError("no process is started in these tests")

    def now(self):
        return self.clock

    def sleep(self, seconds):
        raise AssertionError("every service is healthy at once")

    def say(self, line):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines)

    def feed_ups(self):
        return [c for c in self.commands if "feed-up" in c]


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "49de133f2aaaaaaa")
    monkeypatch.setattr(rc, "desired_stack", lambda *a, **k: {"collector": "49de133f"} if (
        len(a) > 1 and a[1] == rc.DESIRED_COLLECTOR_FILE) else {})
    monkeypatch.setattr(rc, "deploy_lock", lambda *a, **k: "")
    (tmp_path / "watchdog").mkdir()
    return tmp_path / "watchdog"


def test_a_collector_running_healthy_on_its_recorded_image_is_ok_and_never_started_again(state):
    host = FakeDocker(collector="running")
    assert rc.do_start(host, state_dir=state, wait_login=False) == 0
    assert host.feed_ups() == []                                         # old code: feed-up -StartOnly, refused, exit 1
    text = host.text()
    assert "collector: already running on marketmind/collector:49de133f (healthy): nothing to start" in text
    assert "FAILED" not in text and "NEXT: log in to Kite" in text      # the readiness steps after it ran


def test_a_running_collector_on_another_image_is_reported_not_failed_and_not_changed(state):
    host = FakeDocker(collector="running", image=OTHER_ID)
    assert rc.do_start(host, state_dir=state, wait_login=False) == 0
    assert host.feed_ups() == []
    assert "NOT on marketmind/collector:49de133f" in host.text() and "deploy collector <sha>, off-market" in host.text()


def test_a_stopped_collector_is_started_from_its_record_with_start_only(state):
    host = FakeDocker(collector=None, starts_collector=True)
    assert rc.do_start(host, state_dir=state, wait_login=False) == 0
    (up,) = host.feed_ups()
    assert up[up.index("-Ref") + 1] == "49de133f" and "-StartOnly" in up
    assert "starting the collector" in host.text()


def test_a_failed_start_of_a_stopped_collector_still_fails_with_the_reason_not_the_powershell_trailer(state):
    host = FakeDocker(collector=None, feed_exit=1, feed_out=FREEZE_THROW)
    assert rc.do_start(host, state_dir=state, wait_login=False) == 1
    line = next(ln for ln in host.lines if "collector start FAILED" in ln)
    assert "the collector is not changed 08:15-15:45 IST" in line and "FullyQualifiedErrorId" not in line


def test_a_start_that_races_the_watchdogs_own_start_counts_the_running_collector(state):
    host = FakeDocker(collector=None, feed_exit=1, feed_out=FREEZE_THROW)
    original = host.run

    def run(argv, timeout=3600):   # the watchdog's morning start brought it up while this start ran
        out = original(argv, timeout)
        if "feed-up" in argv:
            host.collector = "running"
        return out

    host.run = run
    assert rc.do_start(host, state_dir=state, wait_login=False) == 0
    assert "Run-Docker exit 1 ignored" in host.text()


def test_error_line_skips_the_powershell_throw_trailer():
    assert rc.error_line(FREEZE_THROW).startswith("T-2123: the collector is not changed")
    assert rc.error_line("") == "" and rc.error_line("one\ntwo") == "two"


def test_run_docker_never_refuses_start_only_for_a_running_collector():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "if ($feedHold.Held -and -not $StartOnly) {" in text
    assert "-not ($StartOnly -and -not $FeedRunning)" not in text
    # -StartOnly still never recreates: a running collector is skipped, a stopped one gets --no-recreate
    block = text.split("            if ($StartOnly) {", 1)[1].split("            } else {", 1)[0]
    assert "$skipCompose = $true" in block and "'--no-recreate'" in block
