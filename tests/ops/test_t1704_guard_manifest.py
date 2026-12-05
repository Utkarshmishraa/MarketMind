"""T-1704: one guard manifest (tests/guards.txt), one runner (scripts/guards.sh), `mm guards [worktree|sha]`.

Architect review 24 Oct 2026: every gate failure that day was a repo-wide guard no agent could run before hand-back. The
manifest lists every repo-wide check; this file keeps it complete by itself (a test that walks the repository, directly
or through the code index, and is not listed fails here), runs scripts/guards.sh on fake trees (pass, fail, bad entry),
and pins that the dev gate's lane and the release gate's step 0 run the manifest and stop on a failure."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


from architecture.source_scan import list_test_files, manifest_entries, manifest_lines, repo_wide

ROOT = Path(__file__).resolve().parents[2]
GUARDS = ROOT / "scripts" / "guards.sh"
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
DEV = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")


def _covered(rel: str, entries: list[str]) -> bool:
    return any(rel == e or rel.startswith(e.rstrip("/") + "/") for e in entries)


def test_every_manifest_entry_exists_and_none_is_listed_twice():
    entries, errors = manifest_entries(ROOT)
    assert errors == []
    overlap = [e for e in entries if _covered(e, [o for o in entries if o != e])]
    assert overlap == [], f"listed twice (an entry inside another entry): {overlap}"
    assert all(e.startswith(("core/", "ai/", "tests/")) for e in entries), entries


def test_every_repo_walking_test_is_in_the_manifest():
    entries, _ = manifest_entries(ROOT)
    missing = [rel for rel in list_test_files(ROOT)
               if repo_wide((ROOT / rel).read_text(encoding="utf-8", errors="replace")) and not _covered(rel, entries)]
    assert missing == [], ("these tests walk the repository (rglob / os.walk / recursive glob from __file__, or the code "
                           "index): add them to tests/guards.txt so `mm guards` and step 0 run them:\n" + "\n".join(missing))


def test_the_old_architecture_lane_and_these_checks_stay_listed():
    lines = manifest_lines(ROOT)
    for entry in ("tests/ops/architecture", "core/ideas/tests/test_settings_registry.py",
                  "core/ideas/tests/test_settings_enforcement.py", "core/ideas/tests/test_t400_no_test_limits.py",
                  "tests/ops/test_t1530_one_set_per_concept.py", "tests/ops/test_t1704_guard_manifest.py",
                  "tests/ops/test_t1709_timing_marker.py"):
        assert entry in lines, entry


def test_the_dev_gate_lane_and_release_gate_step_0_run_the_manifest_and_stop_on_failure():
    lane = DEV.index('bash "$WORK/src/scripts/guards.sh" "$WORK/src"')
    assert lane < DEV.index('bash "$WORK/src/scripts/syntax-check.sh"')
    assert '-gt "$ARCH_LANE_BUDGET_S"' in DEV and 'ARCH_LANE_BUDGET_S="${ARCH_LANE_BUDGET_S:-' in DEV
    step0 = GATE.index('bash "$WORK/scripts/guards.sh" "$WORK" "$sha"')
    assert step0 < GATE.index("# ---------------------------------------------------------------- job table")
    assert 'echo "RELEASE GATE FAILED for $sha: guards — do not push."\n  exit 1' in GATE[step0:step0 + 600]
    # the suites leave the manifest's files out (they ran in step 0), never the other way round
    assert 'done < <(guard_ignores "$dir" "$target")' in GATE and "is_guard \"$f\" && continue" in GATE


def _tree(tmp_path: Path, tests: dict[str, str], manifest: str) -> Path:
    tree = tmp_path / "tree"
    (tree / "tests" / "ops" / "architecture").mkdir(parents=True)
    (tree / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "gate_shards.py", tree / "scripts" / "gate_shards.py")
    shutil.copy(ROOT / "scripts" / "heavy-run.sh", tree / "scripts" / "heavy-run.sh")   # T-2628: the temp-space check
    shutil.copy(ROOT / "tests" / "ops" / "architecture" / "source_scan.py", tree / "tests" / "ops" / "architecture")
    for name, body in tests.items():
        (tree / name).write_text(body, encoding="utf-8")
    (tree / "tests" / "guards.txt").write_text(manifest, encoding="utf-8")
    return tree


def _guards(tree: Path, tmp_path: Path, *extra: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "CORE_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"), "GUARDS_JOBS": "2",
           "TMPDIR": str(tmp_path)}
    env.pop("MM_ARCH_DIFF", None)   # MM_ARCH_DIFF is the gate's own branch record (T-3267); a fixture tree has no arch_docs_check.py, so it is not passed on
    return subprocess.run([BASH, str(GUARDS), *extra], env=env, capture_output=True, text=True, timeout=120)


def test_guards_sh_passes_a_clean_tree_and_counts_every_test(tmp_path):
    tree = _tree(tmp_path, {"tests/ops/test_g1.py": "def test_a():\n    pass\n\ndef test_b():\n    pass\n",
                            "tests/ops/test_g2.py": "def test_c():\n    pass\n"},
                 "# guards\ntests/ops/test_g1.py\ntests/ops/test_g*.py   # pattern\n")
    out = _guards(tree, tmp_path, str(tree), "abc12345")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "GUARDS PASSED abc12345" in out.stdout and "3 passed" in out.stdout


def test_guards_sh_fails_on_a_failing_guard_and_on_a_bad_entry(tmp_path):
    tree = _tree(tmp_path, {"tests/ops/test_g1.py": "def test_a():\n    assert 1 == 2\n"}, "tests/ops/test_g1.py\n")
    out = _guards(tree, tmp_path, str(tree), "bad")
    assert out.returncode == 1 and "GUARDS FAILED bad" in out.stdout and "test_a" in out.stdout, out.stdout
    (tree / "tests" / "guards.txt").write_text("tests/ops/test_g1.py\ntests/ops/test_gone.py\n", encoding="utf-8")
    out = _guards(tree, tmp_path, str(tree), "bad")
    assert out.returncode == 1 and "test_gone.py: matches nothing" in out.stdout + out.stderr
    assert _guards(tmp_path / "nowhere", tmp_path, str(tmp_path / "nowhere")).returncode == 2


def test_guards_sh_runs_an_archive_from_ram_and_removes_it(tmp_path):
    tree = _tree(tmp_path, {"tests/ops/test_g1.py": "def test_a():\n    pass\n"}, "tests/ops/test_g1.py\n")
    archive = tmp_path / "c.tar"
    subprocess.run(["tar", "-cf", str(archive), "-C", str(tree), "."], check=True)
    shm = tmp_path / "shm"
    shm.mkdir()
    env_out = subprocess.run([BASH, str(GUARDS), "--tar", str(archive), "c0ffee00"],
                             env={**{k: v for k, v in os.environ.items() if k != "MM_ARCH_DIFF"},
                                  "CORE_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"),
                                  "GUARDS_SHM": str(shm)}, capture_output=True, text=True, timeout=120)
    assert env_out.returncode == 0 and "GUARDS PASSED c0ffee00" in env_out.stdout, env_out.stdout + env_out.stderr
    assert list(shm.iterdir()) == []


def test_release_gate_step_0_stops_the_gate_on_a_failing_guard(tmp_path):
    tree = _tree(tmp_path, {"tests/ops/test_g1.py": "def test_a():\n    assert False\n"}, "tests/ops/test_g1.py\n")
    shutil.copy(GUARDS, tree / "scripts" / "guards.sh")
    start = GATE.index("# ---------------------------------------------------------------- step 0")
    end = GATE.index("# Test files that assert on wall-clock time")
    script = "\n".join([f'WORK="{tree}"; LOGS="{tmp_path}"; TMPS="{tmp_path}"; GATE_CACHE="{tmp_path}/c"',
                        f'CORE_PY="{sys.executable}"; sha=fake0000', GATE[start:end], 'echo "SUITES WOULD START"'])
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=120)
    assert out.returncode == 1, out.stdout + out.stderr
    assert "RELEASE GATE FAILED for fake0000: guards" in out.stdout and "SUITES WOULD START" not in out.stdout


def test_mm_guards_archives_with_lf_into_ram_and_agents_hand_back_the_guards_line():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    block = mm[mm.index("    'guards' {"):mm.index("    'precheck' {")]
    assert "-c core.eol=lf archive" in block and "InWsl 'scripts/guards.sh' @('--tar'" in block
    assert "guards [worktree|sha]" in mm
    skill = (ROOT / ".claude" / "skills" / "mm-merge-agents" / "SKILL.md").read_text(encoding="utf-8")
    assert "GUARDS PASSED <sha>" in skill and "mm.ps1 guards" in skill
    commands = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    assert "| `guards [worktree\\|sha]` |" in commands
