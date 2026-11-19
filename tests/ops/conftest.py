"""T-1628: no ops test may follow an inherited GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE / GIT_COMMON_DIR into the real
repository (25 Oct: a test fixture's `git init` + `git config` rewrote the shared .git/config).
Every GIT_* variable is removed for the whole session here, before any test module is imported, and a test that
creates or changes a git repository also uses `git_sandbox` (HOME and global config in a temp dir, no system config).
The environment comes from scripts/git_env.py only; tests/ops/test_t1628_git_env_isolation.py guards both."""
import importlib.util
import os
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("marketmind_git_env", Path(__file__).resolve().parents[2] / "scripts" / "git_env.py")
git_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(git_env)

_clean = git_env.strip_git_env()
for _name in [k for k in os.environ if k not in _clean]:
    del os.environ[_name]

# T-3888: inside the session hold a pytest run of a whole suite is refused before anything is collected (one rule,
# scripts/session_run_guard.py; named test files and the runners that hold a heavy-run slot always run)
_guard_spec = importlib.util.spec_from_file_location("marketmind_session_run_guard",
                                                     Path(__file__).resolve().parents[2] / "scripts" / "session_run_guard.py")
session_run_guard = importlib.util.module_from_spec(_guard_spec)
_guard_spec.loader.exec_module(session_run_guard)
session_run_guard.check()


@pytest.fixture
def git_sandbox(tmp_path_factory, monkeypatch):
    env = git_env.sandbox_git_env(tmp_path_factory.mktemp("git-home"))
    for name in [k for k in os.environ if k not in env]:
        monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return env


def pytest_configure(config):
    # T-1709: the timing marker (registered for core/ in core/conftest.py too)
    config.addinivalue_line("markers", "timing: asserts wall-clock time; the release gate runs the file in its serial phase")
