"""T-3890: the collector (its own project and image, changed only by `mm deploy collector`) can run older shared code
and config than the app after an in-session PARTIAL deploy. scripts/collector_drift.py lists the files the two share
that differ between the commit the collector runs and the new one; this guard also fails when the release's collector
skip rule (deploy/docker/ReleaseSteps.ps1 Get-MmCollectorReleaseSkip) stops covering a file the collector is built from.
Temporary git repositories only; no Docker."""
from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cd = _load("collector_drift_t3890", ROOT / "scripts" / "collector_drift.py")
fc = _load("feed_context_t3890", ROOT / "scripts" / "feed_context.py")


def test_the_release_skip_rule_covers_every_file_the_collector_is_built_from():
    """The release deploys the collector only when a path its rule names changed; a closure module or config file the
    rule missed would leave the collector on an older copy for good. The rule: any core/ path except core/web/*,
    core/docs/* and tests."""
    text = (ROOT / "deploy" / "docker" / "ReleaseSteps.ps1").read_text(encoding="utf-8").replace("\r\n", "\n")
    body = text[text.index("function Get-MmCollectorReleaseSkip"):]
    body = body[:body.index("\n}\n")]
    assert "$_ -like 'core/*'" in body
    excluded = re.findall(r"\$_ -notlike '([^']+)'", body)
    assert sorted(excluded) == ["core/docs/*", "core/web/*"], excluded   # a narrower rule must update this guard
    assert "$_ -notmatch '/tests/'" in body
    inputs = [f"core/{rel}" for rel in fc.closure(ROOT / "core")]
    inputs += [p.relative_to(ROOT).as_posix() for d in fc.ALWAYS_DIRS for p in (ROOT / "core" / d).rglob("*") if p.is_file()]
    assert any(i.startswith("core/shared/") for i in inputs) and any(i.startswith("core/config/") for i in inputs)
    missed = [i for i in inputs if i.startswith(("core/web/", "core/docs/")) or "/tests/" in i]
    assert not missed, missed


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True, text=True)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def _write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _write(repo, "core/collector/__init__.py", "")
    _write(repo, "core/collector/__main__.py", "from shared.contracts import bars\n")
    _write(repo, "core/shared/__init__.py", "")
    _write(repo, "core/shared/contracts/__init__.py", "")
    _write(repo, "core/shared/contracts/bars.py", "VERSION = 1\n")
    _write(repo, "core/shared/contracts/bars_schema.json", "{}\n")
    _write(repo, "core/shared/other.py", "X = 1\n")            # not imported by the collector
    _write(repo, "core/config/signal_engine.yaml", "a: 1\n")
    _write(repo, "core/requirements/runtime.lock.txt", "x==1\n")
    _write(repo, "core/ideas/api.py", "Y = 1\n")
    _write(repo, "core/shared/contracts/tests/test_bars.py", "")
    _git(repo, "add", "-A")
    return repo, _git(repo, "commit", "-q", "-m", "a")


def test_a_change_to_shared_code_or_config_the_collector_runs_is_drift_and_nothing_else_is(tmp_path, capsys):
    repo, running = _repo(tmp_path)
    for rel, text in (("core/collector/__main__.py", "from shared.contracts import bars\nZ = 2\n"),
                      ("core/shared/contracts/bars.py", "VERSION = 2\n"),
                      ("core/shared/contracts/bars_schema.json", "{\"v\": 2}\n"),
                      ("core/shared/other.py", "X = 2\n"),
                      ("core/config/signal_engine.yaml", "a: 2\n"),
                      ("core/requirements/runtime.lock.txt", "x==2\n"),
                      ("core/ideas/api.py", "Y = 2\n"),
                      ("core/shared/contracts/tests/test_bars.py", "# t\n")):
        _write(repo, rel, text)
    _git(repo, "add", "-A")
    target = _git(repo, "commit", "-q", "-m", "b")
    assert cd.drift(repo, running, target) == ["core/config/signal_engine.yaml", "core/shared/contracts/bars.py",
                                               "core/shared/contracts/bars_schema.json"]
    assert cd.main(["--repo", str(repo), "--running", running, "--target", target]) == cd.EXIT_DRIFT
    out = capsys.readouterr().out
    assert "core/shared/contracts/bars.py" in out and "core/ideas/api.py" not in out


def test_no_shared_change_is_no_drift_and_an_unknown_commit_is_unknown_never_none(tmp_path, capsys):
    repo, running = _repo(tmp_path)
    _write(repo, "core/collector/__main__.py", "from shared.contracts import bars\nZ = 3\n")
    _write(repo, "core/ideas/api.py", "Y = 3\n")
    _git(repo, "add", "-A")
    target = _git(repo, "commit", "-q", "-m", "c")
    assert cd.drift(repo, running, target) == []
    assert cd.main(["--repo", str(repo), "--running", running, "--target", target]) == 0
    assert "none" in capsys.readouterr().out
    assert cd.drift(repo, "0" * 40, target) is None
    assert cd.main(["--repo", str(repo), "--running", "0" * 40, "--target", target]) == 2
