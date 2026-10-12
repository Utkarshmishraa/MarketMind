"""The Windows updater must fetch and deploy main without mutating the shared checkout."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PS1 = (ROOT / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_updater_fetches_main_and_deploys_its_exact_sha():
    assert "Step 'Release source (origin/main)'" in PS1
    assert "fetch --quiet origin 'refs/heads/main:refs/remotes/origin/main'" in PS1
    assert "$deploySha = $mainSha" in PS1
    assert "marketmind update $deploySha" in PS1


def test_updater_never_targets_or_rewrites_the_active_branch():
    assert "rev-parse --abbrev-ref HEAD" not in PS1
    assert "git pull" not in PS1
    assert "stash push" not in PS1
    assert "reset --hard" not in PS1
    assert "checkout main" not in PS1


def test_updater_explains_checkout_is_preserved():
    assert "checkout '" in PS1
    assert "local files left untouched" in PS1


def test_branch_policy_has_only_main_and_develop_and_one_release_pr():
    collaboration = " ".join((ROOT / "docs/COLLABORATION.md").read_text(encoding="utf-8").split())
    process = " ".join((ROOT / "docs/PROCESS.md").read_text(encoding="utf-8").split())
    assert "Only two shared Git branches are maintained: `main` and `develop`." in collaboration
    assert "one pull request with `develop` as the head and `main` as the base" in collaboration
    assert "Do not create per-agent, per-ticket, release, backup, or testing branches." in collaboration
    assert "MarketMind Update" in process and "fetches and deploys `origin/main`" in process
