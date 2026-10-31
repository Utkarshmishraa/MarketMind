"""T-2315 (c), owner 29 Oct 2026: the unused "build once, test the artifact" path (T-1921, GATE_BUILD_ONCE=0) is deleted.

The change-impact gate builds nothing, so the gate image record, its scripts, its ops.conf keys and their settings rows
are gone; the T-1416 commit-tagged reuse and the T-1707 same-tree reuse stay.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DELETED_FILES = (
    "deploy/docker/GateImages.ps1",
    "deploy/docker/tests/Test-GateImages.ps1",
    "tests/ops/test_t1921_build_once.py",
    "scripts/client-e2e-image.sh",
    "scripts/gate-image-code.sh",
)
GONE_NAMES = (
    "GateImages.ps1", "GateBuildOnce", "Test-MmGateBuildOnce", "Invoke-MmGateBuildOnce", "Test-MmGateImageRecord",
    "GATE_BUILD_ONCE", "GATE_IMAGE_WEB_MB", "GATE_IMAGE_TAG", "CLIENT_E2E_IMAGE", "client-e2e-image.sh",
    "gate-image-code.sh", "ORCHESTRATOR_STUB_PORT", "-ImageTag",
)
CHECKED = (
    "scripts/mm.ps1", "deploy/docker/Run-Docker.ps1", "scripts/run-gate.sh", "scripts/release-gate.sh",
    "scripts/client-e2e.sh", "deploy/ops.conf", "core/config/settings_registry.yaml", "docs/COMMANDS.md",
    "core/web/tests/e2e/support/orchestrator-stub.cjs",
)


def test_build_once_files_are_deleted():
    assert [f for f in DELETED_FILES if (ROOT / f).exists()] == []


def test_build_once_names_are_gone():
    found = [(f, n) for f in CHECKED for n in GONE_NAMES if n in (ROOT / f).read_text(encoding="utf-8-sig")]
    assert found == []


def test_settings_rows_are_gone():
    registry = (ROOT / "core/config/settings_registry.yaml").read_text(encoding="utf-8")
    assert "ops.gate_build_once" not in registry and "ops.gate_image_web_mb" not in registry


def test_commit_tagged_and_same_tree_reuse_stay():
    run_docker = (ROOT / "deploy/docker/Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "Restore-MmShaImages -Services $imageServices -Sha8 $sha8" in run_docker   # T-1416
    assert "Find-MmSameTreeSha8 -Services $imageServices" in run_docker                # T-1707
    assert "Find-MmSameTreeSha8 -Services $dryServices" in run_docker                  # the dry run says the same
