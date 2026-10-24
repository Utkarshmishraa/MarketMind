"""Owner, 18 Oct 2026: agents kept losing track of which command works in which shell. docs/COMMANDS.md is the one
verified command list (R-109, one source); other docs link to it. This fails when a script it names is gone, when the
verification date is missing, or when another agent doc grows its own copy of test / gate / deploy commands."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = ROOT / "docs" / "COMMANDS.md"
LINKING_DOCS = ["CLAUDE.md", "AGENTS.md", "docs/OWNER-GUIDE.md", "docs/CODEX-ONBOARDING.md"]


def test_the_command_list_is_dated_and_every_script_it_names_exists():
    text = COMMANDS.read_text(encoding="utf-8")
    assert re.search(r"\*\*Last verified: \d{1,2} [A-Z][a-z]{2} 20\d\d\.\*\*", text)
    named = set(re.findall(r"(?<![\w/.-])((?:scripts|deploy/docker)/[\w./-]+\.(?:sh|py|ps1))", text))
    assert named, "no scripts found: the pattern or the doc changed"
    missing = sorted(p for p in named if not (ROOT / p).is_file())
    assert not missing, f"docs/COMMANDS.md names scripts that no longer exist: {missing}"


def test_agent_docs_link_to_the_list_instead_of_copying_commands():
    for rel in LINKING_DOCS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "COMMANDS.md" in text, f"{rel} does not point to docs/COMMANDS.md"
        blocks = re.findall(r"```(?:powershell|bash|sh)?\n(.*?)```", text, flags=re.S)
        copies = [b for b in blocks if re.search(r"wsl(\.exe)? -d|release-gate\.sh|run-gate\.sh|Run-Docker\.ps1|pytest", b)]
        assert not copies, f"{rel} has its own command block; move it to docs/COMMANDS.md"


def test_current_state_discloses_its_historical_snapshot_and_current_runbooks():
    text = (ROOT / "docs" / "CURRENT_STATE.md").read_text(encoding="utf-8")
    assert "Last checked 24 Oct 2026 against develop `2e72b119`" in text
    assert "This is a historical hand-off snapshot, not the current runbook" in text
    assert "[docs/COMMANDS.md](COMMANDS.md)" in text and "[docs/OPERATIONS.md](OPERATIONS.md)" in text
