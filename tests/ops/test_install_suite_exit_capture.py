"""9 Oct 2026 (live): inside the freeze ollama-upgrade.sh exits 3 (a deliberate skip); install-suite.sh runs under
`set -Eeuo pipefail` with an ERR trap, so `up="$(...)"; rc=$?` aborted the install and failed every hotfix-lane deploy
(and its rollback). Exit codes of helper scripts must be captured with `|| rc=$?`."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_command_substitution_followed_by_bare_rc_capture():
    src = (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in src and "trap " in src
    bad = [line for line in src.splitlines() if re.search(r'=\"\$\(.*\)\"; *rc=\$\?', line)]
    assert bad == [], bad


def test_ollama_upgrade_exit_is_captured_safely():
    src = (ROOT / "scripts" / "install-suite.sh").read_text(encoding="utf-8")
    assert 'rc=0; up="$(bash "$SUITE_DIR/scripts/ollama-upgrade.sh" 2>>"$LOG")" || rc=$?' in src
