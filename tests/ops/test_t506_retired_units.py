"""T-506 (D-34): retired systemd units stay retired.

deploy/retired-units.txt is the one list of retired units. No installer, updater or deploy file may install, render,
enable or start one again; the installers that once installed them keep an idempotent removal loop for every one; the
leftover evidence is archived (copied, verified, never deleted); the vasun WSL check is read-only.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "deploy" / "retired-units.txt"
ARCHIVER = ROOT / "scripts" / "archive-retired-insight.sh"
VASUN_CHECK = ROOT / "scripts" / "Test-VasunWslCopy.ps1"
# Installers that once installed a retired unit: they must remove it on upgrade (machines installed before D-34).
REMOVING_INSTALLERS = ("scripts/install-suite.sh", "mia/scripts/bootstrap-wsl.sh")
# Everything that installs, updates, starts or watches units. Files that only clean up leftovers are allowed to name them.
SCANNED_DIRS = ("scripts", "mia/scripts", "deploy", "mia/deploy")
SCANNED_SUFFIXES = {".sh", ".ps1", ".py", ".in", ".service", ".timer", ".target", ".conf", ".cmd", ".json", ".txt"}
ALLOWED_TO_NAME = {"deploy/retired-units.txt", "scripts/archive-retired-insight.sh"}
LOOP = re.compile(r"^\s*for unit in ((?:[\w.@-]+\s+)+)?([\w.@-]+);\s*do\s*$")


def retired_units() -> list[str]:
    units = []
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            units.append(line)
    return units


def base_names(units: list[str]) -> set[str]:
    return {re.sub(r"\.(service|timer|socket|path|target)$", "", u) for u in units}


def strip_comment(line: str) -> str:
    s = line.lstrip()
    return "" if s.startswith("#") else line


def is_removal_loop(line: str, units: list[str]) -> bool:
    m = LOOP.match(line)
    if not m:
        return False
    tokens = ((m.group(1) or "") + " " + m.group(2)).split()
    return all(t in units for t in tokens)


def offending_lines(text: str, units: list[str]) -> list[str]:
    """Lines that mention a retired unit for any purpose other than the idempotent removal loop."""
    names = base_names(units)
    bad = []
    for raw in text.splitlines():
        line = strip_comment(raw)
        # T-899: a whole unit name, not a prefix of a live one (mia-insight must not match mia-insight-data)
        if not any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", line) for n in names):
            continue
        if is_removal_loop(line, units):
            continue
        bad.append(raw.strip())
    return bad


def scanned_files():
    for d in SCANNED_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(ROOT).as_posix()
            if (not p.is_file() or p.suffix not in SCANNED_SUFFIXES or "__pycache__" in rel or "/tests/" in f"/{rel}"
                    or "/.docker-context/" in f"/{rel}"   # git-ignored build cache (T-901); the gate never has it
                    or rel in ALLOWED_TO_NAME):
                continue
            yield rel, p


def test_registry_lists_the_d34_units():
    units = retired_units()
    assert {"mia-insight-reference.service", "mia-insight-compare.service", "mia-insight-compare.timer"} <= set(units)
    assert len(units) == len(set(units))
    for u in units:
        assert re.fullmatch(r"[\w@-]+(?:[.-][\w@-]+)*\.(service|timer|socket|path)", u), u


def test_no_unit_template_exists_for_a_retired_unit():
    for d in ("deploy/systemd", "mia/deploy/systemd"):
        for u in retired_units():
            for candidate in (u, u + ".in"):
                assert not (ROOT / d / candidate).exists(), f"{d}/{candidate}: retired unit template is back"


def test_no_installer_updater_or_deploy_file_installs_a_retired_unit():
    units = retired_units()
    problems = []
    for rel, p in scanned_files():
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        problems += [f"{rel}: {line}" for line in offending_lines(text, units)]
    assert not problems, "retired unit installed/enabled/started again:\n" + "\n".join(problems)


def test_detector_fails_on_the_pre_t594_installer_lines():
    # Exact lines from mia/scripts/bootstrap-wsl.sh before caae16d (T-594): the detector must flag each one.
    old = "\n".join([
        'for pair in "mia-insight|mia-insight.service.in" "mia-insight-reference|mia-insight-reference.service.in"; do',
        'render "$APP_DIR/deploy/systemd/mia-insight-compare.service.in" > /etc/systemd/system/mia-insight-compare.service',
        'install -m 0644 "$APP_DIR/deploy/systemd/mia-insight-compare.timer" /etc/systemd/system/mia-insight-compare.timer',
        'systemctl enable mia.target "${UNITS[@]/%/.service}" mia-recorder.timer mia-insight-compare.timer >>"$LOG" 2>&1',
        'systemctl start mia-recorder.timer mia-insight-compare.timer mia-insight-archive.timer >>"$LOG" 2>&1',
        'timer_units="mia-ban-list.timer mia-insight-compare.timer aiad-warm.timer"',
    ])
    assert len(offending_lines(old, retired_units())) == 6
    # A removal loop that sneaks in a live unit is not a removal loop.
    # T-899: mia-insight is retired now, so the live example is mia-insight-data
    assert offending_lines("for unit in mia-insight-reference.service mia-insight-data.service; do", retired_units())
    # Comments and the pure removal loop are allowed.
    ok = "# mia-insight-reference was retired\nfor unit in mia-insight-compare.timer mia-insight-reference.service; do"
    assert offending_lines(ok, retired_units()) == []


def test_installers_remove_every_retired_unit_idempotently():
    units = retired_units()
    for installer in REMOVING_INSTALLERS:
        text = (ROOT / installer).read_text(encoding="utf-8")
        loops = [line for line in text.splitlines() if is_removal_loop(line, units)]
        assert loops, f"{installer}: no removal loop for retired units"
        covered = set()
        for line in loops:
            m = LOOP.match(line)
            covered |= set(((m.group(1) or "") + " " + m.group(2)).split())
        assert set(units) <= covered, f"{installer}: removal loop misses {sorted(set(units) - covered)}"
        start = text.index(loops[0])
        body = text[start:text.index("\ndone", start)]
        assert 'if [ -e "/etc/systemd/system/$unit" ]' in body, installer  # only installed units are touched
        assert 'systemctl disable --now "$unit"' in body and "|| true" in body, installer
        assert 'rm -f "/etc/systemd/system/$unit"' in body, installer
        assert start < text.rindex("systemctl daemon-reload"), f"{installer}: removal must precede daemon-reload"


# ---- archive of the leftover evidence (copy + sha256 verify, then remove from the old place) ----

def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture()
def machine(tmp_path: Path):
    if not shutil.which("git") or not shutil.which("bash") or not shutil.which("sha256sum"):
        pytest.skip("needs bash, git and sha256sum (run in WSL)")
    suite, units, archive = tmp_path / "suite", tmp_path / "units", tmp_path / "archive"
    ev = suite / "evidence" / "insight-reference"
    ev.mkdir(parents=True)
    units.mkdir()
    (ev / "README.md").write_text("tracked\n")
    _git(suite, "init", "-q")
    _git(suite, "add", "-A")
    _git(suite, "commit", "-q", "-m", "init")
    run = ev / "compare-2026-10-05T092010"
    (run / "kite").mkdir(parents=True)
    (run / "report.md").write_text("report\n")
    (run / "kite" / "signals.json").write_text('{"a": 1}\n')
    (units / "mia-insight-reference.service.bak-20261008221054").write_text("[Unit]\n")
    (units / "mia-insight.service.bak-20261008221054").write_text("[Unit] live unit backup\n")
    env = {**os.environ, "MM_SUITE_DIR": str(suite), "MM_UNIT_DIR": str(units), "MM_RETIRED_ARCHIVE": str(archive)}
    return suite, units, archive, run, env


def _archive(env, *args):
    return subprocess.run(["bash", str(ARCHIVER), *args], env=env, capture_output=True, text=True)


def test_archiver_dry_run_changes_nothing(machine):
    suite, units, archive, run, env = machine
    r = _archive(env)
    assert r.returncode == 0, r.stderr
    assert "ARCHIVE: DRY RUN" in r.stdout and "compare-2026-10-05T092010" in r.stdout
    assert run.is_dir() and (units / "mia-insight-reference.service.bak-20261008221054").exists()
    assert not archive.exists()


def test_archiver_copies_verifies_then_clears_and_is_idempotent(machine):
    suite, units, archive, run, env = machine
    r = _archive(env, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ARCHIVE: OK (2 item(s), 3 file(s) verified by sha256)" in r.stdout
    (dest,) = list(archive.iterdir())
    assert (dest / "evidence/compare-2026-10-05T092010/kite/signals.json").read_text() == '{"a": 1}\n'
    assert (dest / "systemd/mia-insight-reference.service.bak-20261008221054").exists()
    check = subprocess.run(["sha256sum", "-c", "MANIFEST.sha256"], cwd=dest, capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
    # Originals left their old place; tracked files and live-unit backups are untouched.
    assert not run.exists()
    assert not (units / "mia-insight-reference.service.bak-20261008221054").exists()
    assert (suite / "evidence/insight-reference/README.md").read_text() == "tracked\n"
    assert (units / "mia-insight.service.bak-20261008221054").exists()
    # Second run: nothing left, no new archive, exit 0.
    r2 = _archive(env, "--apply")
    assert r2.returncode == 0 and "ARCHIVE: NOTHING TO DO" in r2.stdout
    assert len(list(archive.iterdir())) == 1


def test_archiver_never_deletes_without_a_verified_copy():
    src = ARCHIVER.read_text(encoding="utf-8")
    assert "\r" not in src
    verify = src.index('if [ "$verify_fail" -ne 0 ]')
    first_rm = src.index("rm -rf --")
    assert verify < first_rm, "originals must only be removed after the sha256 check"
    assert src.count("rm -rf") == 1 and src.count("rm -f --") == 1
    assert "git rm" not in src and "git clean" not in src


# ---- vasun WSL check: read-only, three outcomes ----

def test_vasun_check_is_read_only_and_reports_one_line():
    src = VASUN_CHECK.read_text(encoding="utf-8")
    code = src[src.index("#>") + 2:]
    for verb in ("Unregister-ScheduledTask", "Register-ScheduledTask", "Remove-Item", "Set-ItemProperty", "New-Item",
                 "Set-Content", "Out-File", "Disable-ScheduledTask", "Stop-", "--unregister", "--export", "--terminate",
                 "wsl.exe", "Start-Process"):
        assert verb not in code, f"Test-VasunWslCopy.ps1 must stay read-only ({verb})"
    for outcome in ("VASUN-WSL: CLEAN", "VASUN-WSL: NOT CLEAN", "VASUN-WSL: UNKNOWN"):
        assert outcome in code
    # Unreadable is never reported as clean.
    assert "Unknown \"'$Account' profile not readable" in code
    assert "docs/handoffs/T-506-retire-insight-copy-and-vasun-wsl.md" in src
    assert (ROOT / "docs/handoffs/T-506-retire-insight-copy-and-vasun-wsl.md").is_file()
