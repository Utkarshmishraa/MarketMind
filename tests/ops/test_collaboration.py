"""Exercise coordination in disposable Git repos, without providers or live APIs."""
import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from pathlib import PureWindowsPath
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("collaboration", ROOT / "scripts/collaboration.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


@pytest.fixture
def c(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    m.git(repo, "init", "-b", "main")
    m.git(repo, "config", "user.name", "Fixture")
    m.git(repo, "config", "user.email", "fixture@example.invalid")
    (repo / ".gitignore").write_text(".collaboration/\n.worktrees/\n")
    (repo / "a.txt").write_text("base\n")
    m.git(repo, "add", "--", ".gitignore", "a.txt")
    m.git(repo, "commit", "-m", "fixture", "--", ".gitignore", "a.txt")
    obj = m.Coordinator(repo)
    obj.init("weekend", "HEAD")
    return obj


def add(c, key="T-1", scopes=("a.txt",), **kw):
    return c.add(key, "weekend", "fixture task", "observable acceptance", scopes,
                 tests=("tests/test_fixture.py",), **kw)


def start(c, key="T-1", agent="codex"):
    task = c.claim(agent, key)
    return c.start(key, task["lease"])


def commit(task, content="changed\n", name="a.txt"):
    path = Path(task["worktree"]) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    m.git(task["worktree"], "add", "--", name)
    m.git(task["worktree"], "commit", "-m", "fixture change", "--", name)
    return m.git(task["worktree"], "rev-parse", "HEAD")


def finish(c, task):
    sha = m.git(task["worktree"], "rev-parse", "HEAD")
    with c.db() as db:
        for level in ("fast", "service"):
            db.execute("INSERT INTO validations VALUES(?,?,?,'PASS',0,'fixture-only')", (task["id"], sha, level))
    return c.complete(task["id"], task["lease"], "Controlled fixture validation; not product validation")


def stale(c, task, **fields):
    with c.db() as db:
        current = c.get(db, "tasks", task["id"])
        current.update(heartbeat=time.time() - 1000, pid=99999999, **fields)
        c.put(db, current)


def test_atomic_claim_only_one_winner(c):
    add(c)
    def claim(agent):
        try:
            return m.Coordinator(c.repo).claim(agent)["id"]
        except m.Refused:
            return None
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        assert list(pool.map(claim, ["claude", "codex"])).count("T-1") == 1


def test_disjoint_workers_get_independent_native_worktrees(c):
    add(c)
    add(c, "T-2", scopes=("b.txt",))
    a, b = start(c), start(c, "T-2", "claude")
    assert a["worktree"] != b["worktree"]
    commit(a)
    assert not (Path(b["worktree"]) / "b.txt").exists()
    assert (Path(b["worktree"]) / "a.txt").read_text() == "base\n"


@pytest.mark.parametrize("mode", ["scope", "contract"])
def test_reservations_block_conflicting_work(c, mode):
    add(c, scopes=("docs",), contracts=("api",))
    add(c, "T-2", scopes=("docs/readme.md",) if mode == "scope" else ("other",), contracts=("api",) if mode == "contract" else ())
    c.claim("codex")
    with pytest.raises(m.Refused, match="no eligible"):
        c.claim("claude")


def test_dependency_waits_for_integration(c):
    add(c)
    add(c, "T-2", scopes=("b.txt",), dependencies=("T-1",))
    task = start(c)
    commit(task)
    finish(c, task)
    with pytest.raises(m.Refused):
        c.claim("claude", "T-2")
    c.integrate("weekend")
    assert c.claim("claude", "T-2")["id"] == "T-2"


def test_supersede_stopped_ticket_only_after_integrated_replacement(c):
    add(c, "T-new", scopes=("new.txt",))
    replacement = start(c, "T-new")
    replacement_sha = commit(replacement, name="new.txt")
    finish(c, replacement)
    c.integrate("weekend")

    add(c, "T-old", scopes=("old.txt",))
    old = start(c, "T-old", "claude")
    stale(c, old)
    assert c.recover(confirmed_stopped=True)[0]["status"] == "REASSIGNABLE"

    result = c.supersede("T-old", "T-new", "Replaced by the tested integrated revision")
    assert result["status"] == "SUPERSEDED"
    assert result["superseded_by"] == "T-new"
    assert result["superseded_sha"] == replacement_sha
    assert c.task("T-old")["supersede_reason"] == "Replaced by the tested integrated revision"
    with c.db() as db:
        event = db.execute("SELECT event,data FROM events WHERE task='T-old' ORDER BY seq DESC LIMIT 1").fetchone()
    assert event["event"] == "SUPERSEDED"
    assert json.loads(event["data"])["by"] == "T-new"
    assert json.loads(event["data"])["sha"] == replacement_sha
    with pytest.raises(m.Refused, match="no eligible"):
        c.claim("codex", "T-old")


def test_supersede_refuses_dirty_worktree_or_unintegrated_replacement(c):
    add(c, "T-new", scopes=("new.txt",))
    add(c, "T-old", scopes=("old.txt",))
    old = start(c, "T-old")
    with pytest.raises(m.Refused, match="only stopped"):
        c.supersede("T-old", "T-new", "Worker is still active")
    stale(c, old)
    assert c.recover(confirmed_stopped=True)[0]["status"] == "REASSIGNABLE"
    with pytest.raises(m.Refused, match="replacement.*integrated"):
        c.supersede("T-old", "T-new", "Not yet safe")

    (Path(old["worktree"]) / "old.txt").write_text("uncommitted\n")
    add(c, "T-ready", scopes=("ready.txt",))
    ready = start(c, "T-ready", "claude")
    commit(ready, name="ready.txt")
    finish(c, ready)
    c.integrate("weekend")
    with pytest.raises(m.Refused, match="uncommitted work preserved"):
        c.supersede("T-old", "T-ready", "Must preserve changes")


def test_supersede_allows_missing_worktree_and_retains_checkpoint(c):
    add(c, "T-new", scopes=("new.txt",))
    replacement = start(c, "T-new")
    commit(replacement, name="new.txt")
    finish(c, replacement)
    c.integrate("weekend")

    add(c, "T-old", scopes=("old.txt",))
    old = start(c, "T-old")
    old_sha = commit(old, name="old.txt")
    stale(c, old)
    assert c.recover(confirmed_stopped=True)[0]["status"] == "REASSIGNABLE"
    m.git(c.repo, "worktree", "remove", "--force", old["worktree"])

    result = c.supersede("T-old", "T-new", "Replacement is integrated")

    assert result["status"] == "SUPERSEDED"
    assert result["sha"] == old_sha
    assert result["worktree"] == old["worktree"]
    assert "Recorded worktree path is absent" in result["superseded_preserved"]
    assert result["superseded_by"] == "T-new"


def test_restart_reads_durable_ownership(c):
    add(c)
    task = c.claim("codex")
    other = m.Coordinator(c.repo)
    assert other.task("T-1")["lease"] == task["lease"]
    with pytest.raises(m.Refused):
        other.claim("claude")


def test_slow_live_supervisor_is_not_reassigned(c):
    add(c)
    task = start(c)
    stale(c, task, child_pid=os.getpid())
    assert c.recover() == []


def test_stopped_clean_worker_preserves_checkpoint_and_original_base(c):
    add(c)
    task = start(c)
    sha = commit(task)
    stale(c, task, session="codex-session", session_agent="codex")
    assert c.recover()[0]["sha"] == sha
    replacement = start(c, agent="claude")
    assert replacement["base"] == task["base"]
    assert not replacement.get("session")
    assert m.git(replacement["worktree"], "rev-parse", "HEAD") == sha
    assert c.scope_check(replacement) == ["a.txt"]
    with pytest.raises(m.Refused, match="expired lease"):
        c.heartbeat("T-1", task["lease"])


def test_dirty_interrupted_work_is_preserved_and_blocked(c):
    add(c)
    task = start(c)
    file = Path(task["worktree"]) / "a.txt"
    file.write_text("unfinished")
    stale(c, task)
    assert c.recover()[0]["status"] == "BLOCKED"
    assert file.read_text() == "unfinished"
    with pytest.raises(m.Refused, match="uncommitted"):
        c.retry("T-1")


def test_interactive_session_requires_explicit_stopped_confirmation(c):
    add(c)
    task = start(c)
    stale(c, task)
    with c.db() as db:
        current = c.get(db, "tasks", "T-1")
        current["pid"] = None
        c.put(db, current)
    assert not c.recover()
    assert c.recover(confirmed_stopped=True)[0]["status"] == "REASSIGNABLE"


def test_recover_releases_a_confirmed_stopped_task_whose_worktree_is_already_absent(c, tmp_path):
    """T-1378: recover refused AUDIT-20261021-R3 because its recorded worktree and branch no longer existed."""
    import shutil
    add(c)
    add(c, "T-2", scopes=("b.txt",))
    task = start(c)
    other = start(c, "T-2", agent="claude")
    recorded_sha, recorded_tree = task["sha"], task["worktree"]
    shutil.rmtree(recorded_tree, ignore_errors=True)
    stale(c, task)
    with c.db() as db:
        current = c.get(db, "tasks", "T-1")
        current["pid"] = None                                 # an interactive session: no pid to probe
        c.put(db, current)
    assert c.recover() == []                                  # still needs the explicit confirmation
    out = c.recover(confirmed_stopped=True)
    assert [t["id"] for t in out] == ["T-1"]
    assert out[0]["status"] == "REASSIGNABLE" and out[0]["lease"] is None
    assert out[0]["checkpoint_missing"] is True
    assert out[0]["sha"] == recorded_sha and out[0]["worktree"] == recorded_tree   # metadata preserved
    assert "absent" in out[0]["failures"][-1]["reason"]
    with c.db() as db:
        assert c.get(db, "tasks", "T-2")["lease"] == other["lease"]          # nobody else touched
    assert Path(other["worktree"]).exists()


def test_failed_task_does_not_block_unrelated_work(c):
    add(c)
    add(c, "T-2", scopes=("b.txt",))
    task = c.claim("codex")
    c.fail("T-1", task["lease"], "provider rate limit")
    assert c.claim("claude")["id"] == "T-2"
    assert c.task("T-1")["failures"][0]["reason"] == "provider rate limit"


def test_scope_check_rejects_even_reverted_unowned_commit(c):
    add(c)
    task = start(c)
    commit(task, name="unowned.txt")
    m.git(task["worktree"], "revert", "--no-edit", "HEAD")
    with pytest.raises(m.Refused, match="outside approved scope"):
        c.scope_check(task)


def test_completed_requires_validation_for_current_sha(c):
    add(c)
    task = start(c)
    commit(task)
    with pytest.raises(m.Refused, match="evidence missing"):
        c.complete("T-1", task["lease"], "done")
    finish(c, task)
    commit(task, "new change\n")
    with pytest.raises(m.Refused, match="changed after validation"):
        c.integrate("weekend")


def test_integration_is_idempotent_and_never_changes_main(c):
    add(c)
    task = start(c)
    commit(task)
    finish(c, task)
    main = m.git(c.repo, "rev-parse", "main")
    assert c.integrate("weekend") == ["T-1"]
    assert c.integrate("weekend") == []
    assert m.git(c.repo, "rev-parse", "main") == main


def test_conflict_preserves_source_branch_and_release_head(c):
    add(c)
    first = start(c)
    commit(first, "first\n")
    finish(c, first)
    add(c, "T-2")
    second = start(c, "T-2", "claude")
    commit(second, "second\n")
    finish(c, second)
    assert c.integrate("weekend") == ["T-1"]
    assert c.task("T-2")["status"] == "BLOCKED"
    assert (Path(second["worktree"]) / "a.txt").read_text() == "second\n"
    release = c.release("weekend")
    assert (Path(release["worktree"]) / "a.txt").read_text() == "first\n"
    m.clean(release["worktree"])


def test_crash_after_git_merge_is_reconciled_without_duplicate(c):
    add(c)
    task = start(c)
    sha = commit(task)
    finish(c, task)
    release = c.release("weekend")
    pre = m.git(release["worktree"], "rev-parse", "HEAD")
    with c.db() as db:
        db.execute("INSERT INTO integrations VALUES(?,?,?,'PENDING',NULL)", ("T-1", pre, sha))
    m.git(release["worktree"], "merge", "--no-ff", sha, "-m", f"recovery\n\nCollaboration-Task: T-1\nSource-SHA: {sha}")
    assert c.integrate("weekend") == []
    assert c.task("T-1")["status"] == "INTEGRATED"


def test_frozen_release_queues_new_completed_work(c):
    add(c)
    task = start(c)
    commit(task)
    finish(c, task)
    c.freeze("weekend")
    with pytest.raises(m.Refused, match="frozen"):
        c.integrate("weekend")
    assert c.task("T-1")["status"] == "COMPLETED"


def test_frozen_ref_tampering_invalidates_validation(c):
    release = c.freeze("weekend")
    commit(release, "tampered\n")
    with pytest.raises(m.Refused, match="changed"):
        c.validate_release("weekend")


def test_failed_validation_and_skip_are_not_pass(c):
    sha = m.git(c.repo, "rev-parse", "HEAD")
    for index, command in enumerate(["raise SystemExit(1)", "print('[SKIP] unavailable')"]):
        result = c.validation(f"fixture-{index}", c.repo, sha, "fast", [[sys.executable, "-c", command]])
        assert result["status"] == "FAIL"


def test_exact_sha_pass_is_cached_without_rerun(c):
    sha = m.git(c.repo, "rev-parse", "HEAD")
    result = c.validation("fixture", c.repo, sha, "fast", [[sys.executable, "-c", "print('verified')"]])
    cached = c.validation("fixture", c.repo, sha, "fast", [[sys.executable, "-c", "raise SystemExit(1)"]])
    assert result == cached


def test_os_lock_prevents_second_integrator(c):
    with m.file_lock(c.state / "integration.lock"):
        with pytest.raises(m.Refused, match="another integration"):
            c.freeze("weekend")


def test_rejects_secret_paths_and_unapproved_critical_scope(c):
    for path in (".env", "mia/.env.prod", "../file", ".git/config", "keys/private.pem"):
        with pytest.raises(m.Refused):
            add(c, scopes=(path,))
    with pytest.raises(m.Refused, match="owner approval"):
        add(c, scopes=("mia/signal_engine",))


def test_only_two_provider_commands_and_explicit_sessions():
    codex = m.worker_command("codex", Path("result.json"), "known-session")
    claude = m.worker_command("claude", Path("result.json"), "known-session")
    assert codex[-3:] == ["resume", "known-session", "-"]
    assert claude[-2:] == ["--resume", "known-session"]
    assert "--strict-mcp-config" in claude and "--permission-mode" in claude
    assert "--last" not in codex and "--dangerously-skip-permissions" not in claude


def test_child_environment_does_not_inherit_broker_tokens(monkeypatch):
    monkeypatch.setenv("KITE_ACCESS_TOKEN", "fixture-only")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")
    assert "KITE_ACCESS_TOKEN" not in m.child_env()
    assert "OPENAI_API_KEY" not in m.child_env()


def test_duplicate_add_is_idempotent_but_scope_change_is_refused(c):
    assert add(c) == add(c)
    with pytest.raises(m.Refused, match="different approved scope"):
        add(c, scopes=("other.txt",))


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_provider_unavailability_releases_clean_checkpoint_with_cooldown(c, monkeypatch, agent):
    import io
    add(c)
    class Unavailable:
        pid = 99999999
        returncode = 1
        stdin = io.StringIO()
        stdout = []
        def wait(self):
            return self.returncode
    original_popen = m.subprocess.Popen
    monkeypatch.setattr(m.subprocess, "Popen", lambda argv, **kw:
                        Unavailable() if argv[0] in ("claude", "codex") else original_popen(argv, **kw))
    result = m.worker(c, agent)
    assert result["status"] == "FAIL"
    assert c.task("T-1")["status"] == "REASSIGNABLE"
    assert c.status()["workers"][0]["retry_after"] > time.time()
    other = "codex" if agent == "claude" else "claude"
    assert c.claim(other)["id"] == "T-1"


def test_full_failure_is_recorded_without_touching_main(c, monkeypatch):
    release = c.freeze("weekend")
    main = m.git(c.repo, "rev-parse", "main")
    monkeypatch.setattr(c, "wsl", lambda *a: [sys.executable, "-c", "raise SystemExit(1)"])
    assert c.validate_release("weekend")["status"] == "FAIL"
    assert c.release("weekend")["status"] == "VALIDATION_FAILED"
    assert m.git(c.repo, "rev-parse", "main") == main


def test_existing_single_pr_is_reused(c, monkeypatch):
    release = c.freeze("weekend")
    calls = []
    original_git = m.git
    original_run = m.run
    def git(root, *args):
        if args[0] == "push":
            calls.append(args)
            return ""
        return original_git(root, *args)
    def gh(argv, cwd=None, env=None):
        if argv[0] != "gh":
            return original_run(argv, cwd, env)
        calls.append(argv)
        if argv[:3] == ["gh", "pr", "list"]:
            return json.dumps([dict(number=1, headRefName=release["branch"], url="https://example.invalid/pr/1")])
        return ""
    monkeypatch.setattr(m, "git", git)
    monkeypatch.setattr(m, "run", gh)
    assert c.publish("weekend") == "https://example.invalid/pr/1"
    assert any(call[:3] == ["gh", "pr", "edit"] for call in calls)
    assert not any(call[:3] == ["gh", "pr", "create"] for call in calls)


def test_github_outage_preserves_frozen_candidate(c, monkeypatch):
    release = c.freeze("weekend")
    original = m.run
    def unavailable(argv, cwd=None, env=None):
        if argv[0] == "gh":
            raise m.Refused("GitHub temporarily unavailable")
        return original(argv, cwd, env)
    monkeypatch.setattr(m, "run", unavailable)
    with pytest.raises(m.Refused, match="temporarily unavailable"):
        c.publish("weekend")
    assert c.release("weekend")["frozen"] == release["frozen"]
    assert c.release("weekend")["pr"] is None


def test_owner_rejection_preserves_code_and_prevents_publication(c):
    release = c.freeze("weekend")
    c.reject("weekend", "owner rejects proposed scope")
    with pytest.raises(m.Refused, match="owner rejected"):
        c.publish("weekend")
    assert m.git(release["worktree"], "rev-parse", "HEAD") == release["frozen"]


def test_stale_lock_file_does_not_block_restart(c):
    (c.state / "integration.lock").write_bytes(b"stale")
    assert m.Coordinator(c.repo).freeze("weekend")["frozen"]


def test_both_agents_completed_work_reaches_one_release(c):
    add(c)
    add(c, "T-2", scopes=("b.txt",))
    first, second = start(c), start(c, "T-2", "claude")
    commit(first)
    commit(second, name="b.txt")
    finish(c, first)
    finish(c, second)
    assert c.integrate("weekend") == ["T-1", "T-2"]
    release = c.release("weekend")
    assert (Path(release["worktree"]) / "b.txt").exists()


def test_fast_failure_marks_task_failed_with_checkpoint_preserved(c, monkeypatch):
    add(c)
    task = start(c)
    sha = commit(task)
    command = [sys.executable, "-c", "raise SystemExit(1)"]
    monkeypatch.setattr(c, "wsl", lambda *a: command)
    monkeypatch.setattr(c, "targeted", lambda *a: command)
    assert c.validate("T-1", task["lease"], "fast")["status"] == "FAIL"
    assert c.task("T-1")["status"] == "FAILED"
    assert m.git(task["worktree"], "rev-parse", "HEAD") == sha


def test_nested_python_tests_reach_wsl_with_posix_separators(c, monkeypatch):
    # Exercise Windows path semantics even in the Linux release gate.
    root = c.state / 'snapshots' / 'T-path-fixture12345'
    root.mkdir(parents=True)
    monkeypatch.setattr(m, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(m, 'Path', PureWindowsPath)
    monkeypatch.setattr(m, 'wsl_path', lambda path: '/mnt/c/fixture')
    task = {'id': 'T-path', 'tests': ['mia/server/tests/test_fixture.py']}
    command = c.targeted(task, 'fixture12345')
    assert command[-1] == 'server/tests/test_fixture.py'
    assert command[:5] == ['wsl.exe', '-d', 'Ubuntu-22.04', '--exec', 'bash']


def test_client_e2e_targeted_tests_use_isolated_playwright_runner(c):
    root = c.state / 'snapshots' / 'T-browser-fixture12345'
    root.mkdir(parents=True)
    task = {'id': 'T-browser', 'tests': ['mia/web/tests/e2e/sample.spec.ts']}
    command = c.targeted(task, 'fixture12345')
    assert any('collaboration-targeted-playwright.sh' in str(part) for part in command)
    assert command[-1] == 'tests/e2e/sample.spec.ts'


def test_client_e2e_targeted_tests_reject_paths_outside_client_e2e(c):
    root = c.state / 'snapshots' / 'T-browser-fixture12345'
    root.mkdir(parents=True)
    task = {'id': 'T-browser', 'tests': ['mia/web/package.json']}
    with pytest.raises(m.Refused, match='targeted test runner not configured'):
        c.targeted(task, 'fixture12345')


def test_wsl_paths_bypass_shell_reconstruction(monkeypatch):
    calls = []
    monkeypatch.setattr(m, "run", lambda argv: calls.append(argv) or "/mnt/c/fixture")
    assert m.wsl_path(Path("C:/fixture")) == "/mnt/c/fixture"
    assert calls[0][3:6] == ["--exec", "wslpath", "-a"]


def test_wsl_validation_explicitly_enforces_full_checks_and_resource_budget():
    argv = m.wsl_validation_command("bridge.sh", "objects", "a" * 40, "release-gate.sh")
    assert argv[3:5] == ["--exec", "env"]
    for flag in ("GATE_FULL=1", "GATE_JOBS=2", "GATE_ALLOW_NO_BROWSER=0", "MUTATION_FLOOR_SKIP=0", "UPDATE_SNAPSHOTS=0"):
        assert flag in argv


def test_explicit_unpublished_revision_preserves_frozen_history(c):
    release = c.freeze("weekend")
    revised = c.revise("weekend", "fix candidate validation configuration")
    assert revised["frozen"] is None
    assert revised["superseded"][0]["sha"] == release["frozen"]
    assert m.git(release["worktree"], "rev-parse", "HEAD") == release["frozen"]


def test_revision_refuses_active_validation_or_published_pr(c):
    c.freeze("weekend")
    with m.file_lock(c.state / "heavy.lock"):
        with pytest.raises(m.Refused):
            c.revise("weekend", "reason")
    with c.db() as db:
        release = c.get(db, "releases", "weekend")
        release["pr"] = "https://example.invalid/pr/1"
        db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), "weekend"))
    with pytest.raises(m.Refused, match="unpublished"):
        c.revise("weekend", "reason")


@pytest.mark.parametrize("level", ["fast", "service"])
def test_fast_validation_does_not_wait_for_full_regression(c, monkeypatch, level):
    add(c)
    task = start(c)
    commit(task)
    command = [sys.executable, "-c", "print('fixture PASS')"]
    monkeypatch.setattr(c, "wsl", lambda *a: command)
    monkeypatch.setattr(c, "targeted", lambda *a: command)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        with m.file_lock(c.state / "heavy.lock"):
            future = pool.submit(c.validate, "T-1", task["lease"], level)
            try:
                result = future.result(timeout=2)
            except concurrent.futures.TimeoutError:
                pytest.fail("fast checks were unnecessarily blocked by full regression")
            assert result["status"] == "PASS"


def test_owner_authorized_draft_revision_preserves_same_pr(c, monkeypatch):
    release = c.freeze("weekend")
    url = "https://example.invalid/pr/1"
    with c.db() as db:
        release["pr"] = url
        db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), "weekend"))
    original = m.run
    remote = {"state": "OPEN", "isDraft": True, "headRefOid": release["frozen"],
              "headRefName": release["branch"], "baseRefName": "main"}
    monkeypatch.setattr(m, "run", lambda argv, *a, **kw:
                        json.dumps(remote) if argv[0] == "gh" else original(argv, *a, **kw))
    revised = c.revise("weekend", "repair strict gate", approval="owner approves repair scope")
    assert revised["pr"] == url
    assert revised["frozen"] is None
    assert revised["superseded"][-1]["sha"] == release["frozen"]
    assert revised["superseded"][-1]["approval"] == "owner approves repair scope"
    assert m.git(release["worktree"], "rev-parse", "HEAD") == release["frozen"]


@pytest.mark.parametrize("change", [
    {"state": "CLOSED"}, {"state": "MERGED"}, {"isDraft": False},
    {"headRefOid": "0" * 40}, {"headRefName": "other"}, {"baseRefName": "develop"},
])
def test_authorized_revision_refuses_changed_or_review_ready_pr(c, monkeypatch, change):
    release = c.freeze("weekend")
    with c.db() as db:
        release["pr"] = "https://example.invalid/pr/1"
        db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), "weekend"))
    remote = dict(state="OPEN", isDraft=True, headRefOid=release["frozen"],
                  headRefName=release["branch"], baseRefName="main")
    remote.update(change)
    monkeypatch.setattr(m, "run", lambda *a, **kw: json.dumps(remote))
    with pytest.raises(m.Refused, match="draft PR"):
        c.revise("weekend", "reason", approval="owner authorizes revision")
    assert c.release("weekend")["frozen"] == release["frozen"]
