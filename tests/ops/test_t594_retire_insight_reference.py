from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_retired_units_are_removed_and_installers_disable_existing_copies():
    units = ROOT / "mia" / "deploy" / "systemd"
    assert not (units / "mia-insight-reference.service.in").exists()
    assert not (units / "mia-insight-compare.service.in").exists()
    assert not (units / "mia-insight-compare.timer").exists()

    for installer in ("scripts/install-suite.sh", "mia/scripts/bootstrap-wsl.sh"):
        source = read(installer)
        assert 'systemctl disable --now "$unit"' in source
        assert 'rm -f "/etc/systemd/system/$unit"' in source
        for line in source.splitlines():
            assert not re.search(r"systemctl\s+(?:enable|start).*mia-insight-(?:reference|compare)", line), line
    bootstrap = read("mia/scripts/bootstrap-wsl.sh")
    assert "mia-insight-reference.service.in" not in bootstrap
    assert "mia-insight-compare.service.in" not in bootstrap
    for line in bootstrap.splitlines():
        assert not re.search(r"systemctl\s+(?:enable|start).*mia-insight-(?:reference|compare)", line), line


def test_watchdog_verify_and_readiness_no_longer_probe_the_retired_port():
    paths = (
        "scripts/watchdog.sh",
        "scripts/verify.py",
        "scripts/post-update.sh",
        "scripts/coldstart_drill.sh",
        "scripts/marketmind.sh",
        "scripts/Start-MarketMind.ps1",
        "mia/athena/app/ai/src/controllers/system_controller.py",
    )
    for path in paths:
        source = read(path)
        assert "4174" not in source, path
        assert "mia-insight-reference" not in source, path
        assert "mia-insight-compare" not in source, path


def test_current_operator_docs_describe_only_the_kite_insight_service():
    paths = (
        "docs/ARCHITECTURE.md",
        "docs/CODEX-ONBOARDING.md",
        "docs/MONDAY_RUNBOOK.md",
        "docs/OPERATIONS.md",
        "docs/PROJECT_CONTEXT.md",
        "docs/RUN-AND-DEBUG.md",
        "mia/CLAUDE.md",
        "mia/SKILL.md",
        "mia/SERVICE_RESPONSIBILITIES.md",
        "mia/.claude/agents/mia-architecture.md",
    )
    for path in paths:
        source = read(path)
        assert "4174" not in source, path
        assert "mia-insight-reference" not in source, path
        assert "mia-insight-compare" not in source, path
    assert "Insight reference copy" not in read("docs/OPERATIONS.md")


def test_installer_retirement_is_idempotent_and_logged():
    for installer in ("scripts/install-suite.sh", "mia/scripts/bootstrap-wsl.sh"):
        source = read(installer)
        block = source[source.index("# T-594 (D-34)"):]
        block = block[: block.index("\nfi\n") + 4]
        # Only installed units are touched; nothing fails when they are already gone.
        assert 'if [ -e "/etc/systemd/system/$unit" ]' in block, installer
        assert 'systemctl disable --now "$unit" >>"$LOG" 2>&1 || true' in block, installer
        assert 'rm -rf "/etc/systemd/system/$unit.d"' in block, installer
        # Every unit is named, the timer goes before its service, and the outcome is logged either way.
        assert block.index("mia-insight-compare.timer") < block.index("mia-insight-compare.service")
        assert "mia-insight-reference.service" in block
        assert 'info "Retired Insight comparison units removed (D-34):' in block, installer
        assert "already absent" in block and '>>"$LOG"' in block, installer
        assert source.index("# T-594 (D-34)") < source.rindex("systemctl daemon-reload"), installer


def test_t901_the_insight_reference_folder_is_deleted():
    """T-901 / R-107 (17 Oct 2026): the friend's Insight copy is deleted, not just documented as retired."""
    assert not (ROOT / "mia" / "insight-reference").exists()
