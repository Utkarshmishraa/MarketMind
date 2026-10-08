"""User 8 Oct 2026: WSL held 14 GB of page cache (AI model files) and Windows had ~3.5 GB free. The installer writes
autoMemoryReclaim=gradual into a new .wslconfig and adds it once (with a backup) to an existing one; no automatic restart
of an existing install (it takes effect at the next WSL restart)."""
from pathlib import Path

PS1 = (Path(__file__).resolve().parents[2] / "mia" / "bootstrap.ps1").read_text(encoding="utf-8")


def test_new_wslconfig_has_auto_memory_reclaim():
    assert "[experimental]`nautoMemoryReclaim=gradual" in PS1


def test_existing_wslconfig_gains_it_once_with_a_backup_and_no_shutdown():
    block = PS1[PS1.index("if ($cfg -notmatch 'autoMemoryReclaim')"):PS1.index("Pass '.wslconfig'")]
    assert "Copy-Item $wslConfig" in block and ".bak-" in block
    assert "wsl.exe --shutdown" not in block
