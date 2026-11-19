"""T-3734: the git-history secret scan finds a credential that was added and later removed (it is still in the history),
shows it masked, and leaves placeholders and environment lookups alone. Fake credentials are built at run time so this
file carries none."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("secret_scan_t3734", ROOT / "scripts" / "secret_scan.py")
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

AWS = "AKIA" + "Q7ZP4WM2XN8T5R3K"
LITERAL = "k8Jf92LmQp0zXv7Tn4Rb1Ys6"


def git(repo, *args, env):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(repo), *args],
                   check=True, capture_output=True, env=env)


def test_lines_with_real_shapes_are_found_masked_and_placeholders_are_clean():
    assert ss.scan_line("aws_key = " + AWS) == [("AWS access key id", "AKIA***")]
    assert ss.scan_line("access_token = '" + LITERAL + "'") == [("credential assigned a literal", "k8Jf***")]
    assert ss.scan_line("-----BEGIN RSA " + "PRIVATE KEY-----")[0][0] == "private key block"
    for clean in ("access_token = os.environ['KITE_TOKEN_VALUE_X']", "api_key: ${KITE_API_KEY_VALUE_X}",
                  "access_token=[REDACTED]", "password = " + "a" * 30, "api_secret = <your api secret here>",
                  "token_count = 1234567890123456789012"):
        assert ss.scan_line(clean) == [], clean


def test_history_scan_finds_a_secret_that_a_later_commit_removed(tmp_path):
    from git_env import sandbox_git_env
    env = sandbox_git_env(tmp_path / "home")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", env=env)
    (repo / "config.py").write_text('ACCESS_TOKEN = "' + LITERAL + '"\nname = "x"\n', encoding="utf-8")
    git(repo, "add", "config.py", env=env)
    git(repo, "commit", "-q", "-m", "oops", env=env)
    (repo / "config.py").write_text('name = "x"\n', encoding="utf-8")
    git(repo, "commit", "-q", "-am", "remove it", env=env)
    findings, commits = ss.scan_history(repo)
    assert commits == 2 and len(findings) == 1
    f = findings[0]
    assert f["file"] == "config.py" and f["kind"] == "credential assigned a literal" and f["masked"] == "k8Jf***"
    assert LITERAL not in str(findings)
    clean = tmp_path / "clean"
    clean.mkdir()
    git(clean, "init", "-q", env=env)
    (clean / "a.txt").write_text("nothing here\n", encoding="utf-8")
    git(clean, "add", "a.txt", env=env)
    git(clean, "commit", "-q", "-m", "a", env=env)
    assert ss.scan_history(clean) == ([], 1)
