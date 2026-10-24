"""T-1511 (23 Oct 2026): Windows memory reached 96 % while WSL itself used ~3 GB; the rest was cache from test and
build runs that WSL returns to Windows slowly. scripts/wsl-run.sh (the one way to run a WSL script) reclaims after
every run and keeps the script's exit code.

T-1671 (24 Oct 2026, RECURRING): vmmemWSL stayed at 11.5 GB while Linux used ~4 GB, because the free memory was in
pieces smaller than WSL's 128 KB hand-back size, held apart by kernel slab that drop_caches=1 never frees. The one
reclaim step (deploy/docker/wsl-cache-drop.sh) drops page cache and slab (3), then compacts."""
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "scripts" / "wsl-run.sh"
DROP = ROOT / "deploy" / "docker" / "wsl-cache-drop.sh"
needs_sh = pytest.mark.skipif(os.name == "nt", reason="needs sh")

TOTAL_KB = 18_000_000
# 24 Oct 10:20 shape: most free memory in order-2/3 blocks (16/32 KB), below the order-5 reporting size
FRAGMENTED = ("Node 0, zone    DMA32      0      0      0      0      0      0      0      0      0      0      0\n"
              "Node 0, zone   Normal   8334  25983 135677  65420  21479   6148   1885    566    121     80     10\n")
WHOLE = ("Node 0, zone   Normal      0      0      0      0      0     10     10     10     10     10   3000\n")


def fake_proc(tmp_path, cached_kb, buddy):
    (tmp_path / "meminfo").write_text(f"MemTotal: {TOTAL_KB} kB\nCached: {cached_kb} kB\n")
    (tmp_path / "buddyinfo").write_text(buddy)
    (tmp_path / "order").write_text("5\n")
    vm = tmp_path / "vm"
    vm.mkdir()
    (vm / "drop_caches").write_text("")
    (vm / "compact_memory").write_text("")
    return {**os.environ, "MM_MEMINFO": str(tmp_path / "meminfo"), "MM_BUDDYINFO": str(tmp_path / "buddyinfo"),
            "MM_REPORT_ORDER": str(tmp_path / "order"), "MM_VM_DIR": str(vm)}, vm


def written(vm):
    return (vm / "drop_caches").read_text().strip(), (vm / "compact_memory").read_text().strip()


@needs_sh
def test_stranded_free_memory_drops_slab_and_compacts(tmp_path):
    env, vm = fake_proc(tmp_path, cached_kb=700_000, buddy=FRAGMENTED)   # small page cache: the old rule did nothing
    subprocess.run(["sh", str(DROP)], env=env, check=True)
    assert written(vm) == ("3", "1")


@needs_sh
def test_large_page_cache_still_reclaims(tmp_path):
    env, vm = fake_proc(tmp_path, cached_kb=TOTAL_KB // 3, buddy=WHOLE)
    subprocess.run(["sh", str(DROP)], env=env, check=True)
    assert written(vm) == ("3", "1")


@needs_sh
def test_quiet_machine_is_left_alone(tmp_path):
    env, vm = fake_proc(tmp_path, cached_kb=700_000, buddy=WHOLE)
    subprocess.run(["sh", str(DROP)], env=env, check=True)
    assert written(vm) == ("", "")


@needs_sh
def test_wsl_run_reclaims_after_the_run_and_keeps_the_exit_code(tmp_path):
    env, vm = fake_proc(tmp_path, cached_kb=700_000, buddy=WHOLE)       # --always: no threshold after a run
    script = tmp_path / "s.sh"
    script.write_text("exit 7\n")
    assert subprocess.run(["bash", str(RUN), str(script)], env=env).returncode == 7
    assert written(vm) == ("3", "1")


@needs_sh
def test_wsl_run_keep_cache_skips_the_reclaim(tmp_path):
    env, vm = fake_proc(tmp_path, cached_kb=700_000, buddy=WHOLE)
    script = tmp_path / "s.sh"
    script.write_text("exit 0\n")
    assert subprocess.run(["bash", str(RUN), str(script)], env={**env, "MM_KEEP_CACHE": "1"}).returncode == 0
    assert written(vm) == ("", "")


def test_wsl_run_has_no_inline_cache_drop_of_its_own():
    src = RUN.read_text(encoding="utf-8")
    assert "exec bash" not in src  # exec would leave no step after the script
    assert "drop_caches 2>" not in src and 'wsl-cache-drop.sh" --always' in src
