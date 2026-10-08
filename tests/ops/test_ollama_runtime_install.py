"""Ollama runtime upkeep in the installer (8 Oct 2026, live laptop).

- Model pulls returned HTTP 500 because Ollama's Go resolver timed out on WSL's DNS proxy; the installer now
  writes a systemd drop-in with GODEBUG=netdns=cgo and reports the pull's own error text.
- Update upgrades an older Ollama to GitHub's latest stable release (scripts/ollama-upgrade.sh).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UPGRADE = ROOT / "scripts" / "ollama-upgrade.sh"


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_installer_writes_the_dns_dropin_and_reports_the_pull_error():
    suite = text("scripts/install-suite.sh")
    assert "/etc/systemd/system/ollama.service.d/marketmind.conf" in suite
    assert 'Environment="GODEBUG=netdns=cgo"' in suite
    # restart only when the drop-in changes, so a routine Update does not unload the session model
    assert '!= "$want" ]; then' in suite
    pull = suite[suite.index("127.0.0.1:11434/api/pull"):][:900]
    assert "curl -sS -m 10800" in suite and "curl -fsS -m 3600 http://127.0.0.1:11434/api/pull" not in suite
    assert ".error // empty" in pull and '"status":"success"' in pull


def test_installer_runs_the_upgrade_only_for_an_installed_ollama():
    suite = text("scripts/install-suite.sh")
    block = suite[suite.index('STEP="local AI runtime"'):suite.index('STEP="AI machine settings"')]
    install, upgrade = block.index("Installing Ollama (official installer)"), block.index("scripts/ollama-upgrade.sh")
    assert install < upgrade and "else" in block[install:upgrade]


needs_shell = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("curl") and shutil.which("sort")),
                                 reason="needs bash, curl and sort")


def _run(tmp_path: Path, installed: str, release: dict | None, installer_ok: bool = True):
    state = tmp_path / "version"
    state.write_text(installed, encoding="ascii")
    fake = tmp_path / "ollama"
    fake.write_text(f'#!/usr/bin/env bash\necho "ollama version is $(cat {state.as_posix()})"\n', encoding="ascii")
    fake.chmod(0o755)
    installer = tmp_path / "install.sh"
    body = f'echo "$OLLAMA_VERSION" > {state.as_posix()}\n' if installer_ok else "exit 7\n"
    installer.write_text(body, encoding="ascii")
    api = tmp_path / "latest.json"
    if release is not None:
        api.write_text(json.dumps(release), encoding="ascii")
    env = {"PATH": "/usr/bin:/bin", "OLLAMA_BIN": fake.as_posix(), "OLLAMA_GUARD_NOW": "2026-10-10T12:00:00+05:30",
           "OLLAMA_RELEASES_API": f"file://{api.as_posix()}", "OLLAMA_INSTALL_URL": f"file://{installer.as_posix()}"}
    out = subprocess.run(["bash", UPGRADE.as_posix()], env=env, capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout, state.read_text(encoding="ascii").strip()


@needs_shell
def test_older_ollama_is_upgraded_to_the_latest_stable(tmp_path):
    rc, out, now = _run(tmp_path, "0.40.0", {"tag_name": "v0.40.1", "prerelease": False})
    assert rc == 0 and now == "0.40.1" and "0.40.0 -> 0.40.1" in out


@needs_shell
@pytest.mark.parametrize("installed", ["0.40.1", "0.41.0"])
def test_current_or_newer_ollama_is_left_alone(tmp_path, installed):
    rc, out, now = _run(tmp_path, installed, {"tag_name": "v0.40.1", "prerelease": False})
    assert rc == 0 and now == installed and "UPGRADE" not in out


@needs_shell
def test_version_compare_is_numeric_not_text(tmp_path):
    rc, _out, now = _run(tmp_path, "0.9.6", {"tag_name": "v0.40.1", "prerelease": False})
    assert rc == 0 and now == "0.40.1"


@needs_shell
@pytest.mark.parametrize("release", [None, {"message": "API rate limit exceeded"},
                                     {"tag_name": "v0.41.0-rc1", "prerelease": True},
                                     {"tag_name": "v0.41.0", "prerelease": True}])
def test_offline_unknown_or_prerelease_skips_with_a_warning(tmp_path, release):
    rc, out, now = _run(tmp_path, "0.40.0", release)
    assert rc == 3 and now == "0.40.0" and out.startswith("WARN:")


@needs_shell
def test_failed_installer_keeps_the_old_version_and_says_so(tmp_path):
    rc, out, now = _run(tmp_path, "0.40.0", {"tag_name": "v0.40.1", "prerelease": False}, installer_ok=False)
    assert rc == 1 and now == "0.40.0" and "FAIL" in out


def test_installer_pulls_and_pins_the_benchmarked_models():
    suite = text("scripts/install-suite.sh")
    assert 'MODELS="qwen3.5:9b"; [ "${VRAM_MB:-0}" -ge 10000 ] && MODELS="qwen3.5:9b qwen3.5:9b-q8_0"' in suite
    assert "qwen3:8b qwen3:14b" not in suite
    # pinned only when unset or still "auto": a tag the user chose is kept
    assert "grep -qE '^AIAD_PREFERRED_LOCAL_MODEL=(auto)?$'" in suite
    assert "setenv_a AIAD_PREFERRED_LOCAL_MODEL qwen3.5:9b-q8_0" in suite
    # specialist decision 8 Oct: a fixed 6 threads (no longer half of nproc), see test_ai_resource_guard.py
    assert "$(nproc" not in suite[suite.index('STEP="AI machine settings"'):]


@needs_shell
@pytest.mark.parametrize(("before", "vram", "after"), [
    ("", 12227, "qwen3.5:9b-q8_0"), ("AIAD_PREFERRED_LOCAL_MODEL=auto\n", 12227, "qwen3.5:9b-q8_0"),
    ("AIAD_PREFERRED_LOCAL_MODEL=qwen3:14b\n", 12227, "qwen3:14b"), ("", 6144, "auto")])
def test_preferred_model_setting_block(tmp_path, before, vram, after):
    suite = text("scripts/install-suite.sh")
    start = suite.index("setenv_a() {")
    block = suite[start:suite.index("# Market session (user, 5 Oct)")]
    env = tmp_path / "aiad.env"
    env.write_text(before, encoding="ascii")
    script = f'ENVA="{env.as_posix()}"; VRAM_MB={vram}\n' + block
    subprocess.run(["bash", "-c", script], check=True, timeout=30)
    assert f"AIAD_PREFERRED_LOCAL_MODEL={after}" in env.read_text(encoding="ascii").splitlines()


def test_mia_aiad_token_is_reissued_when_aiad_rejects_it():
    """8 Oct 2026: the stored token was rejected (401) all day and nothing re-registered MIA."""
    from pathlib import Path
    sh = (Path(__file__).resolve().parents[2] / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
    block = sh[sh.index('STEP="register MIA with AIAD"'):]
    assert "aiad_rejected" in block and "AIAD HTTP 401" in block and "/ai/status" in block
    assert block.index("aiad_rejected") < block.index("client add mia")
    assert "echo \"$tok\"" not in block and "$tok\" >&" not in block   # the token is never printed
