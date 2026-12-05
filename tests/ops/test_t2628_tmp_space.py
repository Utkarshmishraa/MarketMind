"""T-2628 (1 Nov 2026, T-2614: a guard test timed out with no reason while /dev/shm, the RAM every agent's archive copy,
build and test temp folder shares, was full): the test runners (guards.sh, impact-gate.sh, hotfix-check.sh) check the
free space of their temp dir before they start (scripts/heavy-run.sh heavy_tmp_space, one helper) and stop at once with
one plain line naming the dir and its free MB; each removes only the folders it made, also when it is stopped.
Fixed inputs (a fake `df` output through MM_DF_OUTPUT); no elapsed-time assertion (T-1709)."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from gate_harness import BASH, LINUX, ROOT

HEAVY = ROOT / "scripts" / "heavy-run.sh"
GUARDS = ROOT / "scripts" / "guards.sh"
# owner, 11 Nov 2026: the impact gate's copy is on disk (IMPACT_WORK_BASE), its tests' temp dir under TMPDIR ($WT)
RUNNERS = {"scripts/impact-gate.sh": ('S="$W/src"; mkdir -p', 'export TMPDIR="$WT"\n'),
           "scripts/hotfix-check.sh": ('WORK="$(mktemp -d', 'export TMPDIR="$WORK/tmp"\n')}


def _df(tmp_path, free_mb) -> str:
    f = tmp_path / "df.txt"
    f.write_text("Filesystem     1M-blocks  Used Available Capacity Mounted on\n"
                 f"none                5982  5000 {free_mb}  90% /dev/shm\n", encoding="utf-8")
    return str(f)


def _space(tmp_path, free_mb, **env) -> subprocess.CompletedProcess:
    full = {**os.environ, "MM_DF_OUTPUT": _df(tmp_path, free_mb), **env}
    return subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_tmp_space /dev/shm guards'], capture_output=True,
                          text=True, env=full, timeout=30)


@pytest.mark.parametrize("free, ok", [(5000, True), (1024, True), (1023, False), (0, False)])
def test_a_temp_dir_below_the_floor_stops_the_run_with_its_dir_and_free_mb(tmp_path, free, ok):
    r = _space(tmp_path, free)
    assert (r.returncode == 0) is ok, r.stdout + r.stderr
    if ok:
        assert r.stdout == ""
    else:
        assert r.stdout.startswith(f"guards: only {free} MB free in the temp dir /dev/shm, below the 1024 MB"), r.stdout
        assert "HEAVY_TMP_MIN_FREE_MB" in r.stdout and "tmp-report /dev/shm" in r.stdout


@pytest.mark.parametrize("df_text", ["", "df: /nowhere: No such file or directory\n", "Filesystem 1M-blocks\nnone x y z\n"])
def test_an_unreadable_free_space_fails_closed(tmp_path, df_text):
    f = tmp_path / "df.txt"
    f.write_text(df_text, encoding="utf-8")
    r = subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_tmp_space /dev/shm guards'], capture_output=True,
                       text=True, env={**os.environ, "MM_DF_OUTPUT": str(f)}, timeout=30)
    assert r.returncode == 1 and "cannot read the free space of the temp dir /dev/shm" in r.stdout, r.stdout


def test_the_floor_can_be_set_for_one_run(tmp_path):
    assert _space(tmp_path, 300, MM_TMP_MIN_FREE_MB="256").returncode == 0
    assert _space(tmp_path, 300, MM_TMP_MIN_FREE_MB="512").returncode == 1


def test_the_report_lists_entries_largest_first_and_removes_nothing(tmp_path):
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "f").write_bytes(b"x" * 3 * 2**20)
    (tmp_path / "small").write_bytes(b"x")
    r = subprocess.run([BASH, str(HEAVY), "tmp-report", str(tmp_path)], capture_output=True, text=True, timeout=30)
    lines = r.stdout.splitlines()
    assert r.returncode == 0 and lines[0].startswith(f"{tmp_path}: ") and "MB free" in lines[0], r.stdout + r.stderr
    assert lines[1].split()[0] == "3" and lines[1].endswith(f"{tmp_path}/big"), lines
    assert any(ln.endswith(f"{tmp_path}/small") for ln in lines[2:]), lines
    assert (tmp_path / "big" / "f").exists() and (tmp_path / "small").exists()


def _tree(tmp_path, test_body: str = "def test_g():\n    pass\n"):
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py",
                "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_g.py\n", encoding="utf-8")
    (t / "tests" / "test_g.py").write_text(test_body, encoding="utf-8")
    return t


def _env(tmp_path, **extra) -> dict:
    # owner, 11 Nov 2026: `guards.sh --tar` now takes a heavy-run slot; these runs stay off the machine-wide slots
    return {**os.environ, "CORE_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"), "GUARDS_JOBS": "1",
            "MM_DEV_MEMORY_GUARD": "0", **extra}


def test_guards_stop_before_unpacking_into_a_full_ram_disk(tmp_path):
    """Old behaviour: the archive was unpacked into the full /dev/shm and a test then failed or hung with no reason."""
    tree = _tree(tmp_path)
    archive = tmp_path / "c.tar"
    subprocess.run(["tar", "-cf", str(archive), "-C", str(tree), "."], check=True)
    shm = tmp_path / "shm"
    shm.mkdir()
    r = subprocess.run([BASH, str(GUARDS), "--tar", str(archive), "lbl"], capture_output=True, text=True,
                       env=_env(tmp_path, GUARDS_SHM=str(shm), MM_DF_OUTPUT=_df(tmp_path, 200)), timeout=120)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"guards: only 200 MB free in the temp dir {shm}" in r.stdout and "GUARDS FAILED lbl: temp space" in r.stdout
    assert list(shm.iterdir()) == []                      # nothing unpacked


def test_guards_on_a_tree_check_their_own_temp_dir(tmp_path):
    tree = _tree(tmp_path)
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    r = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), str(tree), "lbl"], capture_output=True, text=True,
                       env=_env(tmp_path, TMPDIR=str(tmp), MM_DF_OUTPUT=_df(tmp_path, 10)), timeout=120)
    assert r.returncode == 1 and f"only 10 MB free in the temp dir {tmp}" in r.stdout, r.stdout + r.stderr
    assert list(tmp.iterdir()) == []
    r = subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), str(tree), "lbl"], capture_output=True, text=True,
                       env=_env(tmp_path, TMPDIR=str(tmp), MM_DF_OUTPUT=_df(tmp_path, 4000)), timeout=120)
    assert r.returncode == 0 and "GUARDS PASSED lbl" in r.stdout, r.stdout + r.stderr
    assert list(tmp.iterdir()) == []


def test_stopped_guards_remove_their_own_folders_and_only_those(tmp_path):
    """Old behaviour: a TERM to `guards.sh --tar` ended it before its `rm -rf`, leaving the unpacked archive (~100 MB)
    and its temp folder in /dev/shm."""
    started = tmp_path / "started"
    tree = _tree(tmp_path, f"import pathlib, time\ndef test_g():\n    pathlib.Path({str(started)!r}).touch()\n"
                           "    time.sleep(120)\n")
    archive = tmp_path / "c.tar"
    subprocess.run(["tar", "-cf", str(archive), "-C", str(tree), "."], check=True)
    shm = tmp_path / "shm"
    (shm / "another-run").mkdir(parents=True)           # someone else's folder: never touched
    proc = subprocess.Popen([BASH, str(GUARDS), "--tar", str(archive), "lbl"], env=_env(tmp_path, GUARDS_SHM=str(shm)),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 120
        while not started.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), "the guard test never started"
        assert len(list(shm.iterdir())) == 3            # the run's archive folder and its .tmp beside another-run
        os.killpg(proc.pid, signal.SIGTERM)              # what stopping the run sends to all of it
        assert proc.wait(timeout=60) != 0
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
    assert [p.name for p in shm.iterdir()] == ["another-run"]


def _runner_block(rel: str) -> str:
    text = (ROOT / rel).read_text(encoding="utf-8")
    start_at, end_at = RUNNERS[rel]
    start = text.index("# T-2628")
    return text[start:text.index(end_at, text.index(start_at)) + len(end_at)]


@pytest.mark.parametrize("rel", sorted(RUNNERS))
def test_each_runner_checks_its_temp_dir_with_the_one_helper_before_its_work_dir(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    block = _runner_block(rel)
    assert "heavy_tmp_space" in block and text.count("heavy_tmp_space") == 1, rel
    assert block.index("heavy_tmp_space") < block.index("mktemp -d"), rel
    assert "df " not in text.replace("heavy_tmp_space", ""), rel      # no copy of the check


@pytest.mark.parametrize("rel", sorted(RUNNERS))
@pytest.mark.parametrize("free", [100, 4000])
def test_each_runner_fails_fast_or_keeps_its_temp_files_in_its_own_work_dir(tmp_path, rel, free):
    tmp = tmp_path / "tmp"
    (tmp / "another-run").mkdir(parents=True)
    script = tmp_path / "run.sh"
    script.write_text(f'set -u\nREPO="{ROOT}"; sha8=abcd1234; LOG="{tmp_path}/log"; export TMPDIR="{tmp}"\n'
                      + _runner_block(rel) + '\necho "temp=$TMPDIR"; touch "$TMPDIR/x"\n', encoding="utf-8")
    r = subprocess.run([BASH, str(script)], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "MM_DF_OUTPUT": _df(tmp_path, free)})
    if free < 1024:
        assert r.returncode == 2 and f"only {free} MB free in the temp dir {tmp}" in r.stdout, r.stdout + r.stderr
        assert "temp=" not in r.stdout
    else:
        assert r.returncode == 0, r.stdout + r.stderr
        temp = r.stdout.split("temp=")[1].split()[0]
        assert temp.startswith(f"{tmp}/") and temp != f"{tmp}/another-run", temp   # under the run's own work dir
    assert [p.name for p in tmp.iterdir()] == ["another-run"]                       # its own dir gone on exit
