"""8 Oct 2026: Update MarketMind deployed a local commit whose release gate was still running. The Windows update tool
refuses when this checkout is ahead of GitHub, before anything is deployed."""
from pathlib import Path

PS1 = (Path(__file__).resolve().parents[2] / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_refuses_commits_not_on_github_before_the_deploy_step():
    check = PS1.index('rev-list --count "origin/$branch..HEAD"')
    assert PS1.index('Step "git pull ($branch)"') < check < PS1.index('Step "Deploy inside WSL')
    block = PS1[check:PS1.index('Step "Deploy inside WSL')]
    assert "if ($ahead -gt 0)" in block and "Done 1" in block and "Nothing was deployed" in block
