"""Docker images carry no git: the commit comes from MARKETMIND_BUILD_SHA (15 Oct: decisions said 'unknown')."""
import importlib
import subprocess


def test_build_sha_is_used_when_git_is_unavailable(monkeypatch):
    from market_observability import version
    monkeypatch.setenv("MARKETMIND_BUILD_SHA", "909c2897")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no git")))
    reloaded = importlib.reload(version)
    try:
        assert reloaded.build_info("orchestrator")["commit"] == "909c2897"
    finally:
        monkeypatch.undo()
        importlib.reload(version)
