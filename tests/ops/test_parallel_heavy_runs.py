"""Owner, 16 Nov 2026: "work on optimization and performance of the system so every work can happen in parallel without
blocking anything", and "make sure no running process is left idle; a lot of tail and sleep processes fill up memory".
That evening (off-market, VM 17 GB free, load ~12 of 22 CPUs) the perf probe waited for "all 2 heavy-run slots", four
`mm guards` of one commit each ran the whole manifest, and 16 orphaned Git Bash `tail.exe -f` followed finished logs.
Each test fails on the old behaviour:
  1. scripts/heavy-run.sh heavy_run_slots: off-market the slot count follows memory and CPUs (was a fixed 2);
  2. scripts/guards.sh --tar: one run per tree + manifest; a recorded pass answers at once, a second caller waits for
     the running one's result, a failure is never recorded (each call ran the whole manifest);
  3. scripts/perf-probe.sh: off-market it takes no slot (it waited behind test runs);
  4. scripts/agent-scratch-cleanup.sh: ends orphaned Git Bash tail / sleep and wsl wrappers on Windows (nothing did);
  5. scripts/wsl-run.sh: ends a wrapped script after its limit (it ran forever)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from gate_harness import BASH, NM_SCRIPTS, ROOT, nm_cached_install

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

HEAVY = ROOT / "scripts" / "heavy-run.sh"
OFF_MARKET = "2026-11-15T20:00:00+05:30"   # a Sunday
IN_SESSION = "2026-11-17T10:00:00+05:30"   # a Tuesday session, inside the 08:15-15:45 freeze


def _env(tmp_path: Path, now: str, conf: str = "", free_mb: int = 20000, cpus: int = 22, **extra) -> dict:
    (tmp_path / "ops.conf").write_text("DEV_MEMORY_GUARD=1\nHEAVY_RUN_SLOTS=2\nHEAVY_RUN_SLOTS_MAX=6\n"
                                       "HEAVY_RUN_SLOT_MB=2500\nHOLD_MAX_MIN=15\n" + conf, encoding="utf-8")
    (tmp_path / "meminfo").write_text(f"MemTotal: 23068672 kB\nMemAvailable: {free_mb * 1024} kB\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_HEAVY", "MM_DEV"))}
    env.update(MM_OPS_CONF=str(tmp_path / "ops.conf"), MM_MEMINFO=str(tmp_path / "meminfo"), MM_NPROC=str(cpus),
               MM_HEAVY_LOCK_DIR=str(tmp_path / "lock"), MM_HEAVY_WORK_FILE=str(tmp_path / "heavy-work.json"),
               MM_HEAVY_POLL_S="0.1", MM_TEST_CLOCK="1", MM_NOW=now)
    env.update(extra)
    return env


def _slots(env: dict, *args: str) -> str:
    r = subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_run_slots {" ".join(args)}'], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


# ── 1. slots sized by the machine off-market, today's fixed limit in session ─────────────────────────────────────
@pytest.mark.parametrize("free_mb, cpus, want", [(20000, 22, 5), (40000, 40, 6), (6000, 22, 2), (1000, 22, 1),
                                                 (20000, 4, 1)])
def test_off_market_the_slots_follow_free_memory_and_cpus(tmp_path, free_mb, cpus, want):
    assert _slots(_env(tmp_path, OFF_MARKET, free_mb=free_mb, cpus=cpus)) == str(want)


def test_in_session_and_beside_a_backtest_the_fixed_limit_stays_with_one_plain_line(tmp_path):
    assert _slots(_env(tmp_path, IN_SESSION)) == "2"
    line = _slots(_env(tmp_path, OFF_MARKET), "-v")
    assert line.startswith("heavy-run slots: 5 (off-market") and "CPUs 5 (22 / 4)" in line and "20000 MB free" in line
    (tmp_path / "heavy-work.json").write_text(f'{{"at_epoch": {int(time.time())}, "backtest": true}}', encoding="utf-8")
    assert "a backtest runs" in _slots(_env(tmp_path, OFF_MARKET), "-v")
    assert _slots(_env(tmp_path, OFF_MARKET)) == "2"


def test_a_copy_without_the_session_reader_fails_closed_to_the_fixed_limit(tmp_path):
    (tmp_path / "s" / "scripts").mkdir(parents=True)
    shutil.copy(HEAVY, tmp_path / "s" / "scripts" / "heavy-run.sh")
    r = subprocess.run([BASH, "-c", f'source "{tmp_path}/s/scripts/heavy-run.sh"; heavy_run_slots'],
                       env=_env(tmp_path, OFF_MARKET), capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "2"


def _hold(env: dict, tmp_path: Path, name: str, heavy: Path = HEAVY) -> subprocess.Popen:
    script = (f'source "{heavy}"; heavy_run_acquire 1 "{name}"; touch "{tmp_path}/{name}.got"; '
              f'while [ ! -f "{tmp_path}/{name}.stop" ]; do sleep 0.1; done')
    return subprocess.Popen([BASH, "-c", script], env=env, stderr=subprocess.PIPE, text=True)


def _got(tmp_path: Path, name: str, within: float) -> bool:
    end = time.time() + within
    while time.time() < end:
        if (tmp_path / f"{name}.got").exists():
            return True
        time.sleep(0.05)
    return False


def test_off_market_a_third_and_fourth_run_start_beside_two_running_ones(tmp_path):
    env = _env(tmp_path, OFF_MARKET)
    procs = [_hold(env, tmp_path, n) for n in ("A", "B", "C", "D")]
    try:
        assert all(_got(tmp_path, n, 15) for n in ("A", "B", "C", "D"))   # old: C and D waited for the 2 slots
    finally:
        for n in ("A", "B", "C", "D"):
            (tmp_path / f"{n}.stop").touch()
        for p in procs:
            p.wait(timeout=20)
    assert "slot(s) now, off-market" in procs[0].stderr.read()


# ── 2. guards: one run per tree and manifest ──────────────────────────────────────────────────────────────────────
def _tree(tmp_path: Path, test_body: str) -> Path:
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py",
                "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_g.py\n", encoding="utf-8")
    (t / "tests" / "test_g.py").write_text(
        f"import os, time\ndef test_g():\n    open(os.environ['RUNS'], 'a').write('run\\n')\n    {test_body}\n",
        encoding="utf-8")
    return t


def _tar(tmp_path: Path, tree: Path) -> Path:
    out = tmp_path / "tree.tar"
    with tarfile.open(out, "w") as tf:
        for p in sorted(tree.rglob("*")):
            tf.add(p, arcname=str(p.relative_to(tree)), recursive=False)
    return out


def _guards_env(tmp_path: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("MM_ARCH_DIFF", "GUARDS_TREE_KEY")}
    (tmp_path / "ops.conf").write_text("DEV_MEMORY_GUARD=0\n", encoding="utf-8")   # no slots, no dated reuse switch
    env.update(MIA_PY=sys.executable, GATE_CACHE=str(tmp_path / "cache"), GUARDS_JOBS="1", TMPDIR=str(tmp_path),
               GUARDS_SHM=str(tmp_path), GUARDS_TMP=str(tmp_path), MM_TMP_MIN_FREE_MB="1",
               MM_OPS_CONF=str(tmp_path / "ops.conf"), RUNS=str(tmp_path / "runs.txt"))
    return env


def _start(tree: Path, tar: Path, env: dict, label: str) -> subprocess.Popen:
    return subprocess.Popen([BASH, str(tree / "scripts" / "guards.sh"), "--tar", str(tar), label, "0123abcd"],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _runs(tmp_path: Path) -> int:
    f = tmp_path / "runs.txt"
    return f.read_text().count("run") if f.exists() else 0


def test_a_second_caller_waits_for_the_running_guards_and_a_pass_answers_at_once(tmp_path):
    tree = _tree(tmp_path, "time.sleep(4)")
    tar, env = _tar(tmp_path, tree), _guards_env(tmp_path)
    first = _start(tree, tar, env, "abcd1234")
    time.sleep(1.5)
    second = _start(tree, tar, env, "abcd1234")
    out1, out2 = first.communicate(timeout=120)[0], second.communicate(timeout=120)[0]
    assert first.returncode == 0 and "GUARDS PASSED abcd1234 (" in out1
    assert second.returncode == 0 and "waiting for that run's result" in out2, out2
    assert "GUARDS PASSED abcd1234 (recorded " in out2
    assert _runs(tmp_path) == 1                                     # old: each caller ran the manifest
    t0 = time.time()
    third = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), "--tar", str(tar), "abcd1234", "0123abcd"],
                           env=env, capture_output=True, text=True, timeout=60)
    assert third.returncode == 0 and "GUARDS PASSED abcd1234 (recorded 20" in third.stdout
    assert time.time() - t0 < 10 and _runs(tmp_path) == 1
    (tree / "tests" / "guards.txt").write_text("tests/test_g.py\n# another manifest\n", encoding="utf-8")
    other = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), "--tar", str(_tar(tmp_path, tree)), "abcd1234",
                            "0123abcd"], env=env, capture_output=True, text=True, timeout=120)
    assert other.returncode == 0 and "recorded" not in other.stdout and _runs(tmp_path) == 2   # same tree id, new manifest


def test_a_failure_reaches_the_waiting_caller_and_is_never_recorded(tmp_path):
    tree = _tree(tmp_path, "time.sleep(4); assert False")
    tar, env = _tar(tmp_path, tree), _guards_env(tmp_path)
    first = _start(tree, tar, env, "abcd1234")
    time.sleep(1.5)
    second = _start(tree, tar, env, "abcd1234")
    out1, out2 = first.communicate(timeout=120)[0], second.communicate(timeout=120)[0]
    assert first.returncode == 1 and "GUARDS FAILED abcd1234" in out1
    assert second.returncode == 1 and "the run of the same tree that was running failed" in out2, out2
    assert _runs(tmp_path) == 1
    again = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), "--tar", str(tar), "abcd1234", "0123abcd"],
                           env=env, capture_output=True, text=True, timeout=120)
    assert again.returncode == 1 and _runs(tmp_path) == 2           # a later call runs again
    assert not list((tmp_path / "cache" / "guards-passed").glob("0123abcd*"))


def test_mm_guards_gives_each_caller_its_own_archive():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    assert '"mm-guards-$sha8-$PID.tar"' in mm and "@('--tar', $wslTar, $sha8, $tree)" in mm


# ── 3. the perf probe off-market: its own light class ─────────────────────────────────────────────────────────────
def test_the_perf_probe_takes_no_slot_off_market_and_runs_beside_full_slots(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "deploy").mkdir()
    for n in ("perf-probe.sh", "heavy-run.sh", *(Path(r).name for r in NM_SCRIPTS)):
        (repo / "scripts" / n).write_bytes((ROOT / "scripts" / n).read_bytes().replace(b"\r\n", b"\n"))
    nm_cached_install(repo, repo / "nmcache")
    (repo / "scripts" / "post-deploy-smoke.cjs").write_text(
        "require('fs').writeFileSync(require('path').join(__dirname, 'ran'), 'yes')\n", encoding="utf-8")
    (repo / "deploy" / "ops.conf").write_text("DEV_MEMORY_GUARD=1\nHEAVY_RUN_SLOTS=2\nHOLD_MAX_MIN=15\n", encoding="utf-8")
    guard = repo / "scripts" / "market_hours_guard.py"
    # 1000 MB free: off-market the machine count is 2 too (2 in use + 0), so a probe that took a slot would wait
    env = _env(tmp_path, OFF_MARKET, free_mb=1000, NM_CACHE_ROOT=str(repo / "nmcache"))
    env["MM_OPS_CONF"] = str(repo / "deploy" / "ops.conf")
    copy_heavy = repo / "scripts" / "heavy-run.sh"                  # no session reader in the copy yet: in session
    holders = [_hold(env, tmp_path, n, copy_heavy) for n in ("A", "B")]
    try:
        assert _got(tmp_path, "A", 15) and _got(tmp_path, "B", 15)
        guard.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")   # the session reader: not held (off-market)
        t0 = time.time()
        r = subprocess.run([BASH, str(repo / "scripts" / "perf-probe.sh")], env=env, capture_output=True, text=True,
                           timeout=60)
        assert r.returncode == 0 and (repo / "scripts" / "ran").exists(), r.stdout + r.stderr
        assert "off-market: runs beside the heavy test runs" in r.stdout and "waits" not in r.stderr
        assert time.time() - t0 < 20
    finally:
        for n in ("A", "B"):
            (tmp_path / f"{n}.stop").touch()
        for p in holders:
            p.wait(timeout=20)


# ── 4. the Windows orphan reaper ──────────────────────────────────────────────────────────────────────────────────
def test_the_reaper_ends_only_orphaned_git_bash_tail_sleep_and_wsl_wrappers(tmp_path):
    rows = [
        (100, 4, 900, "bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe", "bash"),
        (101, 100, 300, "tail.exe", r"C:\Program Files\Git\usr\bin\tail.exe", "tail -f a.log"),     # parent alive
        (102, 555, 1440, "tail.exe", r"C:\Program Files\Git\usr\bin\tail.exe", "tail -f b.log"),    # orphan, a day
        (103, 556, 45, "sleep.exe", r"C:\Program Files\Git\usr\bin\sleep.exe", "sleep 600"),        # orphan
        (104, 557, 10, "sleep.exe", r"C:\Program Files\Git\usr\bin\sleep.exe", "sleep 600"),        # young: kept
        (105, 200, 60, "tail.exe", r"C:\Program Files\Git\usr\bin\tail.exe", "tail -f c.log"),      # pid reused:
        (200, 7, 5, "chrome.exe", r"C:\x\chrome.exe", "chrome"),                                     # younger parent
        (106, 558, 120, "wsl.exe", r"C:\WINDOWS\system32\wsl.exe", "wsl.exe -d Ubuntu-22.04 -- tail -f /var/log/x"),
        (107, 559, 120, "wsl.exe", r"C:\WINDOWS\system32\wsl.exe",
         "wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh scripts/run-gate.sh"),  # kept
        (108, 560, 500, "node.exe", r"C:\node\node.exe", "node server.js"),                         # never
        (109, 561, 500, "tail.exe", r"C:\Tools\tail.exe", "tail -f d.log"),                          # not Git Bash
    ]
    table = tmp_path / "table.tsv"
    table.write_text("".join("\t".join(map(str, r)) + "\n" for r in rows), encoding="utf-8")
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "uptime").write_text("100.0 1.0\n")
    env = {**os.environ, "REAP_PROC": str(proc), "WIN_PROC_TABLE": str(table), "MM_DEV_MEMORY_GUARD": "1",
           "MM_HEAVY_LOCK_DIR": str(tmp_path / "lock"), "REAP_LOG": str(tmp_path / "reap.log")}
    out = subprocess.run([BASH, str(ROOT / "scripts" / "agent-scratch-cleanup.sh"), "--processes"], env=env,
                         capture_output=True, text=True, timeout=60).stdout
    lines = [ln for ln in out.splitlines() if ln.startswith("would stop") and "Windows pid" in ln]
    stopped = {int(ln.split("Windows pid ")[1].split(" ")[0]) for ln in lines}
    assert stopped == {102, 103, 105, 106}, out
    assert any("pid 102 (tail.exe), its parent process 555 is gone, running 1440 min (limit 30)" in ln for ln in lines)
    assert not (tmp_path / "reap.log").exists()                     # a fixture table is never ended or logged
    off = subprocess.run([BASH, str(ROOT / "scripts" / "agent-scratch-cleanup.sh"), "--processes"],
                         env={**env, "MM_DEV_MEMORY_GUARD": "0"}, capture_output=True, text=True, timeout=60).stdout
    assert "Windows pid" not in off
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "win|tail.exe,sleep.exe|\\\\usr\\\\bin\\\\|parent-gone|30;" in conf


# ── 4b. owner 16 Nov 2026 "idle processes: check if there are any others": one REAPER_RULES list in ops.conf ─────────
REAPER = ROOT / "scripts" / "agent-scratch-cleanup.sh"


def _fake(tmp_path: Path, name: str, body: str) -> Path:
    f = tmp_path / name
    f.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    f.chmod(0o755)
    return f


def _reap(env: dict, *args: str) -> str:
    r = subprocess.run([BASH, str(REAPER), "--processes", *args], env=env, capture_output=True, text=True, timeout=120)
    return r.stdout + r.stderr


def _base_env(tmp_path: Path, proc: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("WIN_PROC_TABLE", "WIN_TASKKILL", "REAP_DOCKER", "REAPER_RULES")}
    env.update(REAP_PROC=str(proc), MM_DEV_MEMORY_GUARD="1", MM_HEAVY_LOCK_DIR=str(tmp_path / "lock"),
               GATE_RUNS=str(tmp_path / "gates"), REAP_LOG=str(tmp_path / "reap.log"))
    return env


def test_the_reaper_ends_a_17_hour_task_wait_loop_and_orphans_but_keeps_live_loops_and_docker(tmp_path):
    tasks = tmp_path / "claude" / "proj" / "sess" / "tasks"
    tasks.mkdir(parents=True)
    (tasks / "done.output").write_text("...\nexited with code 0\n", encoding="utf-8")
    (tasks / "busy.output").write_text("still running\n", encoding="utf-8")
    loop = "bash.exe -c \"until grep -q 'exited with code' {}; do sleep 15; done\""
    gb = r"C:\Program Files\Git\usr\bin\bash.exe"
    rows = [
        (10, 4, 2000, "claude.exe", r"C:\x\claude.exe", "claude"),                                   # alive
        (11, 10, 1020, "bash.exe", gb, loop.format(tasks / "busy.output")),                         # 17 h: ended
        (12, 10, 10, "bash.exe", gb, loop.format(tasks / "busy.output")),                           # 10 min, live
        (13, 10, 20, "bash.exe", gb, loop.format(tasks / "done.output")),                           # task ended
        (14, 10, 1020, "bash.exe", gb, "bash.exe -l"),                                              # a shell: kept
        (20, 4, 3000, "com.docker.backend.exe", r"C:\Docker\com.docker.backend.exe", "backend"),
        (21, 20, 3000, "wsl.exe", r"C:\WINDOWS\system32\wsl.exe", "wsl.exe -d docker-desktop"),
        (22, 21, 3000, "wslhost.exe", r"C:\WINDOWS\system32\wslhost.exe", "wslhost.exe {abc}"),   # Docker's: kept
        (23, 900, 120, "wslhost.exe", r"C:\WINDOWS\system32\wslhost.exe", "wslhost.exe {def}"),   # orphan: ended
        (24, 901, 120, "conhost.exe", r"C:\WINDOWS\system32\conhost.exe", "conhost.exe 0x4"),      # orphan, but
        (25, 901, 120, "node.exe", r"C:\node\node.exe", "node a.js"),                              # serves this one
        (26, 902, 420, "robocopy.exe", r"C:\WINDOWS\system32\robocopy.exe", "robocopy a b /MIR"),  # 7 h: ended
        (27, 903, 60, "robocopy.exe", r"C:\WINDOWS\system32\robocopy.exe", "robocopy c d /MIR"),   # 1 h: kept
    ]
    table = tmp_path / "table.tsv"
    table.write_text("".join("\t".join(map(str, r)) + "\n" for r in rows), encoding="utf-8")
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "uptime").write_text("100.0 1.0\n")
    killed = tmp_path / "killed"
    taskkill = _fake(tmp_path, "taskkill", f'echo "$*" >> "{killed}"\n')
    env = {**_base_env(tmp_path, proc), "WIN_PROC_TABLE": str(table), "WIN_TASKKILL": str(taskkill)}

    dry = _reap(env, "--dry-run")
    assert not killed.exists(), dry                                  # the dry run ends nothing ...
    assert not (tmp_path / "reap.log").exists()
    would = {int(ln.split("Windows pid ")[1].split(" ")[0]) for ln in dry.splitlines() if ln.startswith("would stop")}
    assert would == {11, 13, 23, 26}, dry                            # ... and prints what it would end

    out = _reap(env)
    ended = {int(ln.split()[1]) for ln in killed.read_text().splitlines()}
    assert ended == {11, 13, 23, 26}, out
    assert all("/T /F" in ln for ln in killed.read_text().splitlines())   # with its children
    log = (tmp_path / "reap.log").read_text()
    assert "Windows pid 11 (bash.exe), a wait loop on a Claude task file, running 1020 min (limit 360)" in log
    assert "Windows pid 13 (bash.exe), a wait loop whose task already ended" in log
    assert "Windows pid 26 (robocopy.exe), its parent process 902 is gone, running 420 min (limit 360)" in log


def _proc_entry(proc: Path, pid: int, comm: str, ppid: int, age_min: int, cmd: str, cwd: Path, cgroup: str = "0::/") -> None:
    d = proc / str(pid)
    d.mkdir()
    hz = int(subprocess.run(["getconf", "CLK_TCK"], capture_output=True, text=True).stdout.strip() or 100)
    start = (100000 - age_min * 60) * hz
    fields = ["S", str(ppid)] + ["0"] * 17 + [str(start)]
    (d / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
    (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode() + b"\0")
    (d / "cgroup").write_text(cgroup + "\n")
    (d / "cwd").symlink_to(cwd)


def test_the_reaper_ends_wsl_test_runners_whose_wrapper_is_gone_never_a_container_or_under_a_gate(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "uptime").write_text("100000.0 1.0\n")
    work = tmp_path / "work"
    work.mkdir()
    _proc_entry(proc, 1, "systemd", 0, 1600, "/sbin/init", work)
    _proc_entry(proc, 50, "bash", 1, 120, "bash wsl-run.sh t.sh", work)
    _proc_entry(proc, 51, "python", 50, 60, "python -m pytest tests", work)                 # wrapper alive: kept
    _proc_entry(proc, 60, "python", 1, 60, "python -m pytest tests/ops", work)              # orphan: ended
    _proc_entry(proc, 61, "sleep", 1, 300, "sleep 600", work)                               # orphan: ended
    _proc_entry(proc, 62, "python", 1, 10, "python -m pytest x", work)                      # young: kept
    _proc_entry(proc, 63, "python", 1, 300, "python -m pytest y", work, "0::/docker/abc")   # container: kept
    _proc_entry(proc, 64, "python", 1, 300, "python server.py", work)                       # not a test: kept
    env = _base_env(tmp_path, proc)
    out = _reap(env)
    would = {int(ln.split("WSL pid ")[1].split(" ")[0]) for ln in out.splitlines() if "WSL pid" in ln}
    assert would == {60, 61}, out
    assert "WSL pid 60 (python), its wrapper is gone, running 60 min (limit 45)" in out
    (tmp_path / "gates" / "run.1").mkdir(parents=True)
    (tmp_path / "gates" / "run.1" / "gate.pid").write_text("50\n")                   # a live release gate
    paused = _reap(env)
    assert "WSL pid" not in paused and "paused, a release gate runs" in paused


def test_the_reaper_removes_one_off_containers_and_unused_replay_volumes_never_prod(tmp_path):
    import datetime as dt
    now = dt.datetime.now().astimezone()
    at = lambda h: (now - dt.timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S %z %Z")   # noqa: E731
    ps = "\\n".join([f"marketmind-prod-web\\t{at(30)}\\tmarketmind-prod", f"marketmind-prod-collector\\t{at(30)}\\tmarketmind-prod-feed",
                     f"marketmind-dev-web\\t{at(30)}\\tmarketmind-dev", f"mm-t3704-replay\\t{at(4)}\\t",
                     f"mm-lane-replay-a\\t{at(1)}\\t", f"happy_turing\\t{at(5)}\\t", f"mm-slot-held\\t{at(9)}\\t"])
    log = tmp_path / "docker.log"
    docker = _fake(tmp_path, "docker", f'''case "$1 $2" in
  "ps -a") if [ "${{3:-}}" = -q ]; then [ "$5" = volume=mm-t3704-data ] && echo abc; exit 0; fi; printf '{ps}\\n';;
  "volume ls") printf 'mm-lane-replay-a\\nmm-t3704-data\\nmarketmind-prod-safety\\nmarketmind-dev-replay-data\\n';;
  "rm -f") echo "rm $3" >> "{log}";;
  "volume rm") echo "volume rm $3" >> "{log}";;
esac
''')
    (tmp_path / "lock").mkdir()
    (tmp_path / "lock" / "slot.1.owner").write_text(f"{os.getpid()} replay mm-slot-held\n")
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "uptime").write_text("100.0 1.0\n")
    env = {**_base_env(tmp_path, proc), "REAP_DOCKER": str(docker)}
    dry = _reap(env, "--dry-run")
    assert not log.exists(), dry                                     # the dry run ends nothing
    _reap(env)
    assert sorted(log.read_text().splitlines()) == ["rm happy_turing", "rm mm-t3704-replay", "volume rm mm-lane-replay-a"]
    assert "container mm-t3704-replay, a one-off container (not part of a stack)" in (tmp_path / "reap.log").read_text()


# ── 5. wsl-run.sh ends a stuck script ─────────────────────────────────────────────────────────────────────────────
def _wsl_run(tmp_path: Path, name: str, body: str, conf: str, **extra) -> tuple[subprocess.CompletedProcess, float]:
    script = tmp_path / name
    script.write_text(body, encoding="utf-8")
    (tmp_path / "ops.conf").write_text(conf, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "MM_WSL_RUN_MAX_MIN"}
    env.update(MM_OPS_CONF=str(tmp_path / "ops.conf"), MM_KEEP_CACHE="1", **extra)
    t0 = time.time()
    r = subprocess.run([BASH, str(ROOT / "scripts" / "wsl-run.sh"), str(script)], env=env, capture_output=True,
                       text=True, timeout=120)
    return r, time.time() - t0


def test_wsl_run_ends_a_stuck_script_and_its_children_after_the_limit(tmp_path):
    body = f'sleep 300 &\necho $! > "{tmp_path}/child"\nwait\n'
    conf = 'WSL_RUN_MAX_MINUTES=0.05\nWSL_RUN_LONG_MAX_MINUTES=0\nWSL_RUN_LONG_SCRIPTS="run-gate.sh"\n'
    r, took = _wsl_run(tmp_path, "stuck.sh", body, conf)
    assert r.returncode == 124 and took < 30, (r.stdout, r.stderr)
    assert "ended stuck.sh after its 0.05 min limit" in r.stderr
    child = int((tmp_path / "child").read_text())
    time.sleep(0.5)
    assert not Path(f"/proc/{child}").exists() or "Z" in Path(f"/proc/{child}/stat").read_text().split(") ")[1][:1]
    ok, _ = _wsl_run(tmp_path, "quick.sh", "exit 3\n", conf)
    assert ok.returncode == 3                                       # a script's own exit code passes through
    own, _ = _wsl_run(tmp_path, "stuck.sh", "sleep 5\n", conf, MM_WSL_RUN_MAX_MIN="0")
    assert own.returncode == 0                                      # 0 = no limit for one run


def test_the_gates_get_the_long_limit():
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    assert "\nWSL_RUN_MAX_MINUTES=45\n" in conf and "\nWSL_RUN_LONG_MAX_MINUTES=240\n" in conf
    assert "run-gate.sh" in conf.split("WSL_RUN_LONG_SCRIPTS=")[1].splitlines()[0]
