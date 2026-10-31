from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_retired_units_are_gone_and_no_installer_installs_them():
    """21 Oct 2026 (T-1162/T-1178): the systemd tier is retired, so no unit template remains and the WSL bootstrap
    installs no units (the old per-unit removal loops went with it)."""
    units = ROOT / "core" / "deploy" / "systemd"
    assert not (units / "mia-insight-reference.service.in").exists()
    assert not (units / "mia-insight-compare.service.in").exists()
    assert not (units / "mia-insight-compare.timer").exists()
    bootstrap = read("core/scripts/bootstrap-wsl.sh")
    assert "mia-insight" not in bootstrap
    for line in bootstrap.splitlines():
        assert not re.search(r"systemctl\s+(?:enable|start)", line), line


def test_watchdog_verify_and_readiness_no_longer_probe_the_retired_port():
    paths = (
        "core/broker/src/controllers/system_controller.py",
    )
    for path in paths:
        source = read(path)
        assert "4174" not in source, path
        assert "mia-insight-reference" not in source, path
        assert "mia-insight-compare" not in source, path


def test_current_operator_docs_describe_only_the_kite_insight_service():
    paths = (
        "docs/ARCHITECTURE.md",   # T-2529: also holds the folded service-responsibility and contract docs
        "docs/CODEX_PROMPT.md",
        "docs/OPERATIONS.md",     # T-2529: also holds the folded session-day runbook
        "README.md",              # T-2529: also holds the folded owner guide and project context
        "core/CLAUDE.md",
        "core/AGENTS.md",
    )
    for path in paths:
        source = read(path)
        assert "4174" not in source, path
        assert "mia-insight-reference" not in source, path
        assert "mia-insight-compare" not in source, path
    assert "Insight reference copy" not in read("docs/OPERATIONS.md")


def test_t901_the_insight_reference_folder_is_deleted():
    """T-901 / R-107 (17 Oct 2026): the friend's Insight copy is deleted, not just documented as retired."""
    assert not (ROOT / "core" / "insight-reference").exists()
