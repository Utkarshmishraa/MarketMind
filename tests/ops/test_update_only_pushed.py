"""Update MarketMind deploys only GitHub's main (8 Oct 2026): develop gets a quick gate during development, main the
full release gate; the live machine never runs a commit that only passed the quick gate or is not on GitHub."""
from pathlib import Path

PS1 = (Path(__file__).resolve().parents[2] / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_update_deploys_the_exact_github_main_commit():
    i = PS1.index("refs/remotes/origin/main")
    assert PS1.index("Step 'Release source (origin/main)'") < i < PS1.index('Step "Deploy inside WSL')
    assert "marketmind update $deploySha" in PS1
    assert "marketmind update $branch" not in PS1
