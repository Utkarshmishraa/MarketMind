"""T-507/T-549 (user 9 Oct 2026): the owner's WSL keep-alive logon task may be named 'MarketMind-WSL-KeepAlive'
(the old machine-wide 'MarketInteliAssist-WSL' is held by a former owner's task); Start-MarketMind accepts both."""
from pathlib import Path

START = Path(__file__).resolve().parents[2] / "scripts" / "Start-MarketMind.ps1"


def test_start_marketmind_accepts_the_new_and_the_old_keepalive_task_name():
    src = START.read_text(encoding="utf-8")
    assert "'MarketMind-WSL-KeepAlive'" in src and "'MarketInteliAssist-WSL'" in src
    assert "Start-ScheduledTask -TaskName $task.TaskName" in src
