#!/usr/bin/env python3
"""Two developers, one durable queue and one release PR. Standard library only.

No command in this program merges main, deploys, restarts a service, or calls a
broker. See docs/COLLABORATION.md for trust boundaries and operator commands.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import importlib.util
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402  T-1628: one helper builds every git environment

ACTIVE = {"CLAIMED", "IN_PROGRESS", "VALIDATING"}
AGENTS = {"claude", "codex"}
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
HOST = f"{socket.gethostname()}:{sys.platform}"
CRITICAL = ("mia/config/", "mia/orchestrator/ideas/", "mia/signal_engine/",
            "mia/trade_tracker/", "mia/deploy/", "deploy/")


class Refused(RuntimeError):
    pass


def run(argv, cwd=None, env=None):
    # T-1628: an inherited GIT_DIR / GIT_WORK_TREE beats `git -C <dir>`; never let one redirect a run.
    env = git_env.strip_git_env(env)
    p = subprocess.run(list(map(str, argv)), cwd=cwd, env=env, capture_output=True, text=True)
    if p.returncode:
        # Only Git/gh diagnostics; never include subprocess agent output here.
        raise Refused(f"{argv[0]} exited {p.returncode}: {p.stderr.strip()[:600]}")
    return p.stdout.strip()


def git(root, *args):
    return run(["git", "-C", root, *args])


def wsl_path(path):
    # --exec bypasses WSL's shell string reconstruction; use drive/forward paths.
    return run(["wsl.exe", "-d", "Ubuntu-22.04", "--exec", "wslpath", "-a", Path(path).as_posix()])


def wsl_validation_command(bridge, objects, sha, script, *args):
    # Arbitrary Windows environment values are not inherited without WSLENV.
    # Pass the mandatory settings through Linux env, not shell interpolation.
    return ["wsl.exe", "-d", "Ubuntu-22.04", "--exec", "env", "GATE_FULL=1", "GATE_JOBS=2",
            "GATE_ALLOW_NO_BROWSER=0", "MUTATION_FLOOR_SKIP=0", "UPDATE_SNAPSHOTS=0",
            "PYTHONDONTWRITEBYTECODE=1", "bash", bridge, objects, sha, script, *args]


def clean(root):
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise Refused(f"uncommitted work preserved in {root}")


def identifier(value):
    if not ID.fullmatch(value):
        raise Refused("identifier must contain only letters, numbers, '-' and '_'")
    return value


def safe_path(value):
    value = value.replace("\\", "/").rstrip("/")
    parts = value.split("/")
    if not value or any(p in ("", ".", "..", ".git") for p in parts) or ":" in value or value.startswith("/"):
        raise Refused("scope must be a repository-relative path")
    if any(p.startswith(".env") or p in (".aws", ".codex", ".claude", ".collaboration", ".worktrees")
           for p in parts) or value.endswith((".env", ".sqlite3", ".db", ".pem", ".key")):
        raise Refused("secrets, runtime state and agent configuration are excluded from task scope")
    return value


def overlaps(a, b):
    return a == b or a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/")


def alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) is not a portable Windows liveness probe.
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87  # Unknown/access-denied remains conservatively alive.
        try:
            code = ctypes.c_ulong()
            return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True  # A denial is not proof that a worker stopped.
    except (ProcessLookupError, OSError):
        return False


def child_env():
    # Provider CLIs use their existing OS-user authentication. Never copy broker
    # tokens, API keys, custom production paths or database overrides to tests.
    names = ("PATH", "HOME", "USERPROFILE", "USERNAME", "USER", "APPDATA", "LOCALAPPDATA",
             "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "LANG", "WSL_DISTRO_NAME")
    return {k: os.environ[k] for k in names if k in os.environ}


@contextlib.contextmanager
def file_lock(path, wait=False):
    """OS-owned lock: process death releases it, so stale lock files are harmless."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        while True:
            try:
                f.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (OSError, BlockingIOError):
                if not wait:
                    raise Refused("another integration/validation process holds the lock")
                time.sleep(1)
        try:
            yield
        finally:
            f.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_UN)


class Coordinator:
    def __init__(self, repo):
        self.repo = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
        common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        # All native worktrees resolve the same store outside versioned files.
        self.root = common.resolve().parent
        self.state = self.root / ".collaboration"
        self.state.mkdir(exist_ok=True)
        self.dbpath = self.state / "tasks.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, status TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS releases(id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, at REAL, task TEXT, event TEXT, data TEXT);
                CREATE TABLE IF NOT EXISTS validations(subject TEXT, sha TEXT, level TEXT, status TEXT,
                    elapsed REAL, log TEXT, PRIMARY KEY(subject,sha,level));
                CREATE TABLE IF NOT EXISTS integrations(task TEXT PRIMARY KEY, pre_sha TEXT, source_sha TEXT,
                    status TEXT, result_sha TEXT);
                CREATE TABLE IF NOT EXISTS workers(agent TEXT PRIMARY KEY, status TEXT, heartbeat REAL,
                    pid INTEGER, host TEXT, retry_after REAL);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            """)
            db.execute("BEGIN IMMEDIATE")  # executescript commits its enclosing transaction.
            host = db.execute("SELECT value FROM settings WHERE key='coordinator_host'").fetchone()
            if host and host[0] != HOST:
                raise Refused("run supervisors on the original OS host; Windows and WSL locks must not be mixed")
            db.execute("INSERT OR IGNORE INTO settings VALUES('coordinator_host',?)", (HOST,))

    @contextlib.contextmanager
    def db(self):
        db = sqlite3.connect(self.dbpath, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def event(self, db, task, event, data=None):
        db.execute("INSERT INTO events(at,task,event,data) VALUES(?,?,?,?)",
                   (time.time(), task, event, json.dumps(data or {})))

    def get(self, db, table, key):
        row = db.execute(f"SELECT data FROM {table} WHERE id=?", (key,)).fetchone()
        if not row:
            raise Refused(f"unknown {table} id: {key}")
        return json.loads(row[0])

    def put(self, db, task):
        db.execute("UPDATE tasks SET status=?,data=? WHERE id=?",
                   (task["status"], json.dumps(task), task["id"]))

    def task(self, key):
        with self.db() as db:
            return self.get(db, "tasks", key)

    def release(self, key):
        with self.db() as db:
            return self.get(db, "releases", key)

    def init(self, cycle, base="origin/develop"):
        identifier(cycle)
        with file_lock(self.state / "integration.lock"):
            with self.db() as db:
                existing = db.execute("SELECT data FROM releases WHERE id=?", (cycle,)).fetchone()
                if existing:
                    return json.loads(existing[0])
            sha = git(self.repo, "rev-parse", f"{base}^{{commit}}")
            branch = f"codex/release/{cycle}"
            tree = self.root / ".worktrees" / f"integration-{cycle}"
            if tree.exists() or git(self.repo, "branch", "--list", branch):
                raise Refused("release path/branch already exists; preserve and inspect it before adoption")
            git(self.repo, "worktree", "add", "-b", branch, tree, sha)
            release = dict(id=cycle, branch=branch, worktree=str(tree), base=sha, frozen=None,
                           status="OPEN", pr=None)
            with self.db() as db:
                db.execute("INSERT INTO releases VALUES(?,?)", (cycle, json.dumps(release)))
                self.event(db, cycle, "RELEASE_CREATED", release)
            return release

    def add(self, task_id, cycle, description, acceptance, scopes, dependencies=(), contracts=(),
            priority=2, assigned=None, areas=("ops",), tests=(), approval=None):
        identifier(task_id)
        self.release(cycle)
        if assigned is not None and assigned not in AGENTS:
            raise Refused("only claude and codex are development workers")
        scopes = [safe_path(p) for p in scopes]
        tests = [safe_path(p) for p in tests]
        if not scopes or not acceptance or not description or not tests or not areas:
            raise Refused("description, acceptance, approved scopes, targeted tests and areas are required")
        if set(areas) - {"client", "python", "ops", "all"}:
            raise Refused("unknown validation area")
        critical = any(overlaps(s, c.rstrip("/")) for s in scopes for c in CRITICAL)
        if critical and not approval:
            raise Refused("critical scope requires an explicit owner approval reference")
        task = dict(id=task_id, cycle=cycle, description=description, acceptance=acceptance,
                    scopes=scopes, dependencies=list(dependencies), contracts=list(contracts),
                    priority=priority, assigned=assigned, areas=list(areas), tests=tests,
                    approval=approval, status="READY", attempt=0, failures=[], lease=None,
                    branch=None, worktree=None, sha=None, heartbeat=None, pid=None, host=None)
        with self.db() as db:
            for dep in dependencies:
                self.get(db, "tasks", dep)  # Dependencies must already exist; prevents cycles on insertion.
            existing = db.execute("SELECT data FROM tasks WHERE id=?", (task_id,)).fetchone()
            if existing:
                old = json.loads(existing[0])
                fields = ("cycle", "description", "acceptance", "scopes", "dependencies", "contracts",
                          "priority", "assigned", "areas", "tests", "approval")
                if any(old[k] != task[k] for k in fields):
                    raise Refused("task id exists with different approved scope; create an explicit revision")
                return old
            db.execute("INSERT INTO tasks VALUES(?,?,?)", (task_id, task["status"], json.dumps(task)))
            self.event(db, task_id, "CREATED")
        return task

    def claim(self, agent, task_id=None, managed=False):
        if agent not in AGENTS:
            raise Refused("unknown worker")
        with self.db() as db:
            active = [json.loads(r[0]) for r in db.execute("SELECT data FROM tasks WHERE status IN ('CLAIMED','IN_PROGRESS','VALIDATING')")]
            if any(t["agent"] == agent for t in active):
                raise Refused("worker already owns an active task")
            candidates = [json.loads(r[0]) for r in db.execute("SELECT data FROM tasks WHERE status IN ('READY','REASSIGNABLE')")]
            candidates.sort(key=lambda t: (t["priority"], t["id"]))
            for task in candidates:
                if task_id and task["id"] != task_id:
                    continue
                if task["assigned"] and task["assigned"] != agent:
                    continue
                if any(self.get(db, "tasks", d)["status"] != "INTEGRATED" for d in task["dependencies"]):
                    continue
                if any(set(task["contracts"]) & set(t["contracts"]) or
                       any(overlaps(a, b) for a in task["scopes"] for b in t["scopes"]) for t in active):
                    continue
                task.update(status="CLAIMED", agent=agent, lease=uuid.uuid4().hex,
                            heartbeat=time.time(), pid=os.getpid() if managed else None, host=HOST,
                            attempt=task["attempt"] + 1)
                if task.get("session_agent") != agent:
                    task.pop("session", None)
                task["child_pid"] = None
                self.put(db, task)
                self.event(db, task["id"], "CLAIMED", {"agent": agent, "attempt": task["attempt"]})
                return task
        raise Refused("no eligible nonconflicting task")

    def owned(self, db, key, lease):
        task = self.get(db, "tasks", key)
        if task["lease"] != lease or task["status"] not in ACTIVE:
            raise Refused("expired lease or task no longer active")
        return task

    def heartbeat(self, key, lease):
        with self.db() as db:
            task = self.owned(db, key, lease)
            task["heartbeat"] = time.time()
            self.put(db, task)

    def start(self, key, lease):
        with file_lock(self.state / "integration.lock"):
            with self.db() as db:
                task = self.owned(db, key, lease)
                if task["status"] == "IN_PROGRESS":
                    return task
                release = self.get(db, "releases", task["cycle"])
                base = task.get("sha") or git(release["worktree"], "rev-parse", "HEAD")
                branch = f"{task['agent']}/{key}-{task['attempt']}"
                tree = self.root / ".worktrees" / f"{task['agent']}-{key}-{task['attempt']}"
                if tree.exists() or git(self.repo, "branch", "--list", branch):
                    raise Refused("checkpoint path already exists; do not overwrite it")
                git(self.repo, "worktree", "add", "-b", branch, tree, base)
                task.update(status="IN_PROGRESS", branch=branch, worktree=str(tree), base=task.get("base") or base,
                            heartbeat=time.time())
                self.put(db, task)
                self.event(db, key, "STARTED", {"branch": branch, "worktree": str(tree)})
                return task

    def scope_check(self, task, sha=None):
        tree = task["worktree"]
        git(tree, "merge-base", "--is-ancestor", task["base"], sha or "HEAD")
        names = set(git(tree, "diff", "--name-only", task["base"], sha or "HEAD").splitlines())
        for commit in git(tree, "rev-list", f"{task['base']}..{sha or 'HEAD'}").splitlines():
            names.update(git(tree, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).splitlines())
        for name in names:
            safe_path(name)
            if not any(overlaps(name, s) and (name == s or name.startswith(s + "/")) for s in task["scopes"]):
                raise Refused(f"change outside approved scope: {name}")
        return sorted(names)

    def checkpoint(self, key, lease, evidence):
        with self.db() as db:
            task = self.owned(db, key, lease)
            task["sha"] = git(task["worktree"], "rev-parse", "HEAD")
            task["evidence"] = evidence
            task["heartbeat"] = time.time()
            self.put(db, task)
            self.event(db, key, "CHECKPOINT", {"sha": task["sha"]})
            return task

    def fail(self, key, lease, reason):
        with self.db() as db:
            task = self.owned(db, key, lease)
            task["failures"].append(dict(at=time.time(), reason=reason, attempt=task["attempt"]))
            task.update(status="FAILED", lease=None)
            self.put(db, task)
            self.event(db, key, "FAILED", {"reason": reason})

    def recover(self, age=300, confirmed_stopped=False):
        recovered = []
        with self.db() as db:
            for row in db.execute("SELECT data FROM tasks WHERE status IN ('CLAIMED','IN_PROGRESS','VALIDATING')").fetchall():
                task = json.loads(row[0])
                if time.time() - task["heartbeat"] < age or task["host"] != HOST:
                    continue
                if any(alive(task.get(p)) for p in ("pid", "child_pid")):
                    continue  # Slow valid task; never steal ownership on a heartbeat timeout alone.
                if not task["pid"] and not confirmed_stopped:
                    continue  # Interactive desktop sessions cannot be probed safely.
                dirty = False
                missing = bool(task["worktree"]) and not Path(task["worktree"]).exists()
                if task["worktree"] and not missing:
                    task["sha"] = git(task["worktree"], "rev-parse", "HEAD")
                    dirty = bool(git(task["worktree"], "status", "--porcelain", "--untracked-files=all"))
                # T-1378: a confirmed-stopped task whose recorded worktree is already gone (removed by hand or by the other
                # machine's cleanup) has nothing to inspect: keep every recorded field (sha, branch, worktree path), say
                # the checkpoint is missing, and release only this lease. No git command runs against a path that is absent.
                reason = ("worker interrupted; recorded worktree absent, last recorded checkpoint kept" if missing
                          else "worker interrupted; checkpoint preserved")
                task["failures"].append(dict(at=time.time(), reason=reason))
                task.update(status="BLOCKED" if dirty else "REASSIGNABLE", lease=None,
                            recovery_worktree=task["worktree"], assigned=None, checkpoint_missing=missing)
                self.put(db, task)
                self.event(db, task["id"], "RECOVERED", {"dirty": dirty, "sha": task["sha"], "checkpoint_missing": missing})
                recovered.append(task)
        return recovered

    def retry(self, key):
        with self.db() as db:
            task = self.get(db, "tasks", key)
            if task["status"] not in ("FAILED", "BLOCKED", "REASSIGNABLE"):
                raise Refused("only stopped failed/blocked tasks can be retried")
            if task.get("host") == HOST and any(alive(task.get(p)) for p in ("pid", "child_pid")):
                raise Refused("worker is still alive")
            if task["worktree"]:
                clean(task["worktree"])
                self.scope_check(task)
                task["sha"] = git(task["worktree"], "rev-parse", "HEAD")
            task.update(status="REASSIGNABLE", assigned=None, lease=None, child_pid=None, pid=None)
            self.put(db, task)
            self.event(db, key, "RETRY_REQUESTED")
            return task

    def supersede(self, key, replacement_id, reason, preserved=None):
        """Retire an inactive task only when an integrated task explicitly replaces it."""
        if not reason or not reason.strip():
            raise Refused("a supersession reason is required")
        if key == replacement_id:
            raise Refused("a task cannot supersede itself")
        with self.db() as db:
            task = self.get(db, "tasks", key)
            replacement = self.get(db, "tasks", replacement_id)
            if task["status"] not in ("FAILED", "BLOCKED", "REASSIGNABLE"):
                raise Refused("only stopped failed/blocked/reassignable tasks can be superseded")
            if task.get("lease") or any(alive(task.get(field)) for field in ("pid", "child_pid")):
                raise Refused("task worker is still active")
            if replacement["status"] != "INTEGRATED" or not replacement.get("sha"):
                raise Refused("replacement task must be integrated")
            if task.get("worktree"):
                worktree = Path(task["worktree"])
                if worktree.exists():
                    clean(task["worktree"])
                    self.scope_check(task)
                elif not preserved:
                    preserved = f"Recorded worktree path is absent; branch/checkpoint retained: {worktree}"
            task.update(status="SUPERSEDED", superseded_by=replacement_id,
                        superseded_sha=replacement["sha"], supersede_reason=reason.strip(),
                        superseded_at=time.time(), lease=None, superseded_preserved=preserved)
            self.put(db, task)
            self.event(db, key, "SUPERSEDED", {"by": replacement_id, "sha": replacement["sha"],
                                                 "reason": reason.strip(), "preserved": preserved})
            return task

    def import_board(self, path):
        """One-time migration to BACKLOG. Historical rows are never auto-assigned."""
        imported = 0
        parser_path = self.repo / "mia/server/src/services/development_workspace.py"
        spec = importlib.util.spec_from_file_location("collaboration_board_reader", parser_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        rows = module.parse_tracker(Path(path).read_text(encoding="utf-8"))
        with self.db() as db:
            for row in rows:
                key = row["id"]
                if not re.fullmatch(r"T-\d+", key):
                    continue
                if db.execute("SELECT 1 FROM tasks WHERE id=?", (key,)).fetchone():
                    continue
                task = dict(id=key, description=row["title"], acceptance=row.get("scope") or row.get("notes") or "Owner scope review required",
                            historical_status=row["reported_status"], status="BACKLOG", assigned=None,
                            scopes=[], dependencies=[], contracts=[], failures=[], priority=2,
                            cycle=None, areas=[], tests=[], approval=None, attempt=0,
                            lease=None, branch=None, worktree=None, sha=None, heartbeat=None, pid=None, host=None)
                db.execute("INSERT INTO tasks VALUES(?,?,?)", (key, "BACKLOG", json.dumps(task)))
                self.event(db, key, "BOARD_IMPORTED", {"source": str(path)})
                imported += 1
        return imported

    def adopt(self, key, lease, tree):
        tree = Path(tree).resolve()
        clean(tree)
        common = Path(git(tree, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        if common.parent != self.root:
            raise Refused("only a native worktree of this repository may be adopted")
        with self.db() as db:
            task = self.owned(db, key, lease)
            if task["status"] != "CLAIMED":
                raise Refused("adoption requires a new atomic claim")
            branch = git(tree, "branch", "--show-current")
            if not branch.startswith(task["agent"] + "/"):
                raise Refused("branch must belong to the claiming agent")
            task.update(status="IN_PROGRESS", branch=branch, worktree=str(tree),
                        base=self.get(db, "releases", task["cycle"])["base"], heartbeat=time.time())
            self.scope_check(task)
            self.put(db, task)
            self.event(db, key, "ADOPTED", {"worktree": str(tree)})
            return task

    def export(self):
        data = self.status()
        dest = self.state / "queue.json"
        tmp = dest.with_suffix(f".{uuid.uuid4().hex}.new")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, dest)
        return dest

    def rollover(self, cycle, next_cycle):
        release = self.release(cycle)
        if not release["pr"]:
            raise Refused("current cycle has no consolidated PR")
        pr = json.loads(run(["gh", "pr", "view", release["pr"], "--json", "state,headRefOid,mergeCommit"], self.repo))
        if pr["state"] != "MERGED" or pr["headRefOid"] != release["frozen"]:
            raise Refused("owner must merge the exact frozen PR before the next publication cycle")
        git(self.repo, "fetch", "origin", "main")
        sha = pr["mergeCommit"]["oid"]
        git(self.repo, "merge-base", "--is-ancestor", sha, "origin/main")
        result = self.init(next_cycle, sha)
        with self.db() as db:
            for row in db.execute("SELECT data FROM tasks").fetchall():
                task = json.loads(row[0])
                if task["cycle"] == cycle and task["status"] != "INTEGRATED":
                    task["cycle"] = next_cycle
                    self.put(db, task)
            self.event(db, next_cycle, "ROLLOVER", {"previous": cycle, "merged_sha": sha})
        return result

    def plan(self, key, cycle, scopes, tests, areas, contracts=(), approval=None):
        self.release(cycle)
        with self.db() as db:
            task = self.get(db, "tasks", key)
            if task["status"] != "BACKLOG":
                raise Refused("only unclaimed backlog scope can be planned")
            scopes = [safe_path(s) for s in scopes]
            if not scopes or not tests or set(areas) - {"client", "python", "ops", "all"}:
                raise Refused("approved scope, targeted regression tests and validation areas are required")
            if any(overlaps(s, c.rstrip('/')) for s in scopes for c in CRITICAL) and not approval:
                raise Refused("critical scope requires an owner approval reference")
            task.update(cycle=cycle, scopes=scopes, tests=[safe_path(t) for t in tests],
                        areas=areas, contracts=list(contracts), approval=approval, status="READY")
            self.put(db, task)
            self.event(db, key, "PLANNED")
            return task

    def targeted(self, task, sha):
        """Run specified regressions in a frozen archive, never in runtime paths."""
        if not task["tests"]:
            raise Refused("a targeted regression test is required")
        root = self.state / "snapshots" / f"{task['id']}-{sha[:12]}"
        if not root.exists():
            root.mkdir(parents=True)
            archive = root.with_suffix(".zip")
            git(task["worktree"], "archive", "--format=zip", f"--output={archive}", sha)
            with zipfile.ZipFile(archive) as z:
                if any(Path(i.filename).is_absolute() or '..' in Path(i.filename).parts for i in z.infolist()):
                    raise Refused("unsafe archive path")
                z.extractall(root)
            archive.unlink()
        # Infrastructure regression tests require only stdlib + pytest. Python
        # service tests keep their package CWD. UI unit tests use Vitest; a
        # browser-only task gets a production build of this exact archive.
        paths = task["tests"]
        if all(p.endswith(".py") for p in paths):
            cwd = root / "mia" if all(p.startswith("mia/") for p in paths) else root
            test_args = [Path(p).relative_to("mia").as_posix() if cwd != root else p for p in paths]
            if os.name == "nt":
                wcwd = wsl_path(cwd)
                return ["wsl.exe", "-d", "Ubuntu-22.04", "--exec", "bash", "-c",
                        'cd "$1" && shift && exec /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider "$@"',
                        "collaboration-tests", wcwd, *test_args]
            return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *[str(root / p) for p in paths]]
        client = "mia/web/"
        if all(p.startswith(client + "tests/") and p.endswith((".js", ".jsx", ".ts", ".tsx")) and "/e2e/" not in p for p in paths):
            wcwd = str(root / client)
            if os.name == "nt":
                wcwd = wsl_path(wcwd)
            cmd = ['bash', str(Path(__file__).with_name("collaboration-targeted.sh")), wcwd,
                   *[p[len(client):] for p in paths]]
            if os.name == "nt":
                cmd[1] = wsl_path(cmd[1])
            return (["wsl.exe", "-d", "Ubuntu-22.04", "--exec"] if os.name == "nt" else []) + cmd
        e2e_prefix = client + "tests/e2e/"
        if all(p.startswith(e2e_prefix) and p.endswith((".spec.js", ".spec.jsx", ".spec.ts", ".spec.tsx")) for p in paths):
            wcwd = str(root / client)
            script = str(Path(__file__).with_name("collaboration-targeted-playwright.sh"))
            if os.name == "nt":
                wcwd, script = wsl_path(wcwd), wsl_path(script)
            cmd = ["bash", script, wcwd, *[p[len(client):] for p in paths]]
            return (["wsl.exe", "-d", "Ubuntu-22.04", "--exec"] if os.name == "nt" else []) + cmd
        raise Refused("targeted test runner not configured for these paths; do not silently skip it")

    def wsl(self, tree, script, *args):
        if os.name == "nt":
            objects = wsl_path(self.root / ".git/objects")
            bridge = wsl_path(Path(__file__).with_name("collaboration-wsl-check.sh"))
            sha = git(tree, "rev-parse", "HEAD")
            return wsl_validation_command(bridge, objects, sha, script, *args)
        return ["bash", str(Path(tree) / "scripts" / script), *args]

    def validation(self, subject, tree, sha, level, commands):
        with self.db() as db:
            cached = db.execute("SELECT * FROM validations WHERE subject=? AND sha=? AND level=? AND status='PASS'",
                                (subject, sha, level)).fetchone()
            if cached:
                return dict(cached)
        logs = self.state / "logs"
        logs.mkdir(exist_ok=True)
        log = logs / f"{identifier(subject)}-{sha[:12]}-{level}-{uuid.uuid4().hex[:8]}.log"
        env = child_env()
        env.update(GATE_FULL="1", GATE_JOBS="2", GATE_ALLOW_NO_BROWSER="0", MUTATION_FLOOR_SKIP="0",
                   UPDATE_SNAPSHOTS="0", PYTHONDONTWRITEBYTECODE="1")
        started = time.monotonic()
        passed = True
        with log.open("w", encoding="utf-8") as out:
            for argv in commands:
                p = subprocess.run(argv, cwd=tree, env=env, stdout=out, stderr=subprocess.STDOUT)
                passed = passed and p.returncode == 0
        content = log.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\[(SKIP|WEEKEND-ADVISORY)\]", content, re.M):
            passed = False
        result = dict(subject=subject, sha=sha, level=level, status="PASS" if passed else "FAIL",
                      elapsed=round(time.monotonic() - started, 3), log=str(log))
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO validations VALUES(:subject,:sha,:level,:status,:elapsed,:log)", result)
            self.event(db, subject, "VALIDATED", {k: result[k] for k in ("sha", "level", "status", "elapsed")})
        return result

    def validate(self, key, lease, level):
        task = self.task(key)
        with self.db() as db:
            self.owned(db, key, lease)
        clean(task["worktree"])
        sha = git(task["worktree"], "rev-parse", "HEAD")
        if sha == task["base"]:
            raise Refused("task has no committed implementation")
        self.scope_check(task, sha)
        with self.db() as db:
            task = self.owned(db, key, lease)
            task["status"] = "VALIDATING"
            self.put(db, task)
        commands = [["git", "diff", "--check", task["base"], sha],
                    self.wsl(task["worktree"], "dev-gate.sh", sha, task["base"]), self.targeted(task, sha)] if level == "fast" else [
            self.wsl(task["worktree"], "precheck.sh", area) for area in task["areas"]]
        # Serialize lightweight work separately so a background full gate cannot
        # stall ordinary fast checks or ops-only tests. Builds stay serialized.
        lock = "light.lock" if level == "fast" or set(task["areas"]) == {"ops"} else "heavy.lock"
        with file_lock(self.state / lock, wait=True):
            result = self.validation(key, task["worktree"], sha, level, commands)
        clean(task["worktree"])
        if git(task["worktree"], "rev-parse", "HEAD") != sha:
            self.fail(key, lease, "HEAD changed during validation; evidence cannot complete this task")
            raise Refused("HEAD changed during validation")
        if not result["status"] == "PASS":
            self.fail(key, lease, f"{level} validation failed; see {result['log']}")
        return result

    def complete(self, key, lease, evidence):
        task = self.task(key)
        clean(task["worktree"])
        sha = git(task["worktree"], "rev-parse", "HEAD")
        self.scope_check(task, sha)
        if not evidence:
            raise Refused("completion evidence is mandatory")
        with self.db() as db:
            task = self.owned(db, key, lease)
            for level in ("fast", "service"):
                result = db.execute("SELECT status FROM validations WHERE subject=? AND sha=? AND level=?",
                                    (key, sha, level)).fetchone()
                if not result or result[0] != "PASS":
                    raise Refused(f"{level} evidence missing for exact task HEAD")
            task.update(status="COMPLETED", sha=sha, evidence=evidence, lease=None)
            self.put(db, task)
            self.event(db, key, "COMPLETED", {"sha": sha, "agent": task["agent"]})
        return task

    def reconcile(self, db, release):
        for job in db.execute("SELECT * FROM integrations WHERE status='PENDING'").fetchall():
            task = self.get(db, "tasks", job["task"])
            if task["cycle"] != release["id"]:
                continue
            tree = release["worktree"]
            head = git(tree, "rev-parse", "HEAD")
            message = git(tree, "log", "-1", "--format=%B")
            if f"Collaboration-Task: {task['id']}\n" in message and f"Source-SHA: {job['source_sha']}" in message:
                task["status"] = "INTEGRATED"
                self.put(db, task)
                db.execute("UPDATE integrations SET status='DONE',result_sha=? WHERE task=?", (head, task["id"]))
            elif head != job["pre_sha"] or Path(git(tree, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")).exists():
                raise Refused("unfinished integration preserved; explicit conflict/recovery review required")
            else:
                db.execute("DELETE FROM integrations WHERE task=?", (task["id"],))

    def integrate(self, cycle):
        with file_lock(self.state / "integration.lock"):
            with self.db() as db:
                release = self.get(db, "releases", cycle)
                if release["status"] == "REJECTED":
                    raise Refused("owner rejected this release")
                self.reconcile(db, release)
                if release["frozen"]:
                    raise Refused("release is frozen; completed tasks stay queued")
                rows = [json.loads(r[0]) for r in db.execute("SELECT data FROM tasks WHERE status='COMPLETED'")]
            integrated = []
            for task in sorted(rows, key=lambda t: (t["priority"], t["id"])):
                if task["cycle"] != cycle:
                    continue
                clean(task["worktree"])
                clean(release["worktree"])
                if git(task["worktree"], "rev-parse", "HEAD") != task["sha"]:
                    raise Refused("task changed after validation; resubmit it")
                with self.db() as db:
                    for level in ("fast", "service"):
                        row = db.execute("SELECT status FROM validations WHERE subject=? AND sha=? AND level=?",
                                         (task["id"], task["sha"], level)).fetchone()
                        if not row or row[0] != "PASS":
                            raise Refused("exact source SHA lacks passing validation")
                self.scope_check(task, task["sha"])
                git(release["worktree"], "merge-base", "--is-ancestor", task["base"], "HEAD")
                # A task must not smuggle merges or commits from unrelated branches.
                commits = git(task["worktree"], "rev-list", "--merges", f"{task['base']}..{task['sha']}")
                if commits:
                    raise Refused("task contains merge commits; explicit integration review required")
                pre = git(release["worktree"], "rev-parse", "HEAD")
                with self.db() as db:
                    db.execute("INSERT OR REPLACE INTO integrations VALUES(?,?,?,'PENDING',NULL)", (task["id"], pre, task["sha"]))
                try:
                    git(release["worktree"], "merge", "--no-ff", task["sha"], "-m",
                        f"Integrate {task['id']} ({task['agent']})\n\nCollaboration-Task: {task['id']}\nSource-SHA: {task['sha']}")
                except Refused:
                    # Abort only the merge this process started in its own integration tree.
                    merge_head = Path(git(release["worktree"], "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"))
                    if merge_head.exists():
                        git(release["worktree"], "merge", "--abort")
                    with self.db() as db:
                        task.update(status="BLOCKED")
                        task["failures"].append(dict(at=time.time(), reason="integration conflict; both branches preserved"))
                        self.put(db, task)
                        db.execute("UPDATE integrations SET status='CONFLICT' WHERE task=?", (task["id"],))
                    continue
                with self.db() as db:
                    self.reconcile(db, release)
                    self.event(db, task["id"], "INTEGRATED", {"source_sha": task["sha"]})
                integrated.append(task["id"])
            return integrated

    def freeze(self, cycle):
        with file_lock(self.state / "integration.lock"):
            with self.db() as db:
                release = self.get(db, "releases", cycle)
                if release["status"] == "REJECTED":
                    raise Refused("owner rejected this release")
                self.reconcile(db, release)
                clean(release["worktree"])
                sha = git(release["worktree"], "rev-parse", "HEAD")
                if release["frozen"] and release["frozen"] != sha:
                    raise Refused("frozen ref changed; validation and approval are invalid")
                release.update(frozen=sha, status="AWAITING_VALIDATION")
                db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), cycle))
                self.event(db, cycle, "FROZEN", {"sha": sha})
                return release

    def revise(self, cycle, reason, approval=None):
        if not reason.strip():
            raise Refused("an explicit candidate-revision reason is required")
        with file_lock(self.state / "integration.lock"), file_lock(self.state / "heavy.lock"), self.db() as db:
            release = self.get(db, "releases", cycle)
            if release["status"] == "REJECTED" or not release["frozen"]:
                raise Refused("only unpublished frozen candidates can be revised; preserve owner review")
            if release["pr"]:
                if not approval or not approval.strip():
                    raise Refused("only unpublished candidates can be revised without explicit owner approval")
                remote = json.loads(run(["gh", "pr", "view", release["pr"], "--json",
                                         "state,isDraft,headRefOid,headRefName,baseRefName"], self.repo))
                if (remote.get("state") != "OPEN" or not remote.get("isDraft")
                    or remote.get("headRefOid") != release["frozen"]
                    or remote.get("headRefName") != release["branch"] or remote.get("baseRefName") != "main"):
                    raise Refused("only the unchanged open draft PR may receive an owner-authorized revision")
            clean(release["worktree"])
            if git(release["worktree"], "rev-parse", "HEAD") != release["frozen"]:
                raise Refused("candidate changed; preserve frozen history")
            release.setdefault("superseded", []).append(dict(sha=release["frozen"], reason=reason, approval=approval))
            release.update(frozen=None, status="OPEN")
            db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), cycle))
            self.event(db, cycle, "OWNER_AUTHORIZED_REVISION" if release["pr"] else "UNPUBLISHED_CANDIDATE_REVISED",
                       {"reason": reason, "approval": approval, "pr": release["pr"]})
            return release

    def validate_release(self, cycle):
        release = self.release(cycle)
        if not release["frozen"]:
            raise Refused("freeze the candidate first")
        clean(release["worktree"])
        if git(release["worktree"], "rev-parse", "HEAD") != release["frozen"]:
            raise Refused("frozen release ref changed")
        with file_lock(self.state / "heavy.lock", wait=True):
            result = self.validation(cycle, release["worktree"], release["frozen"], "full",
                                     [self.wsl(release["worktree"], "release-gate.sh", release["frozen"])])
        with self.db() as db:
            release = self.get(db, "releases", cycle)
            if release["status"] == "REJECTED":
                raise Refused("owner rejected this release while validation ran")
            if git(release["worktree"], "rev-parse", "HEAD") != release["frozen"]:
                raise Refused("frozen HEAD moved during validation; no approval is valid")
            release["status"] = "AWAITING_OWNER_REVIEW" if result["status"] == "PASS" else "VALIDATION_FAILED"
            db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), cycle))
        return result

    def report(self, cycle):
        release = self.release(cycle)
        with self.db() as db:
            tasks = [json.loads(r[0]) for r in db.execute("SELECT data FROM tasks")]
            tests = [dict(r) for r in db.execute("SELECT * FROM validations")]
        tasks = [t for t in tasks if t["cycle"] == cycle]
        lines = [f"# MarketMind consolidated release {cycle}", "", f"Candidate: `{release['frozen'] or 'not frozen'}`",
                 f"Baseline: `{release['base']}` (existing develop work preserved)",
                 f"Status: **{release['status']}**", "", "The product owner is the sole mandatory reviewer. No automatic merge or deployment.",
                 "", "| Task | Agent | Status | Source commit |", "|---|---|---|---|"]
        lines += [f"| {t['id']} | {t.get('agent', t.get('assigned') or 'unassigned')} | {t['status']} | {t.get('sha') or '-'} |" for t in tasks]
        lines += ["", "## Validation", "", "| Subject | SHA | Level | Result | Seconds |", "|---|---|---|---|---|"]
        lines += [f"| {v['subject']} | {v['sha'][:12]} | {v['level']} | {v['status']} | {v['elapsed']} |" for v in tests
                  if v["subject"] == cycle or v["subject"] in {t["id"] for t in tasks}]
        lines += ["", "## Scope and completion evidence", ""]
        for t in tasks:
            lines += [f"- {t['id']}: {t['description']}", f"  Acceptance: {t['acceptance']}",
                      f"  Modules: {', '.join(t['scopes'])}; evidence: {t.get('evidence', 'pending')}"]
        lines += ["", "## Risks, deployment and rollback", "",
                  "- This private repository currently lacks enforceable main protection on its plan; local tooling is not an authorization boundary.",
                  "- Shared GitHub/OS credentials cannot distinguish the owner from an agent. Use a separate least-privilege automation identity before enabling automatic publication in scheduled workers.",
                  "- Full checks require installed WSL test dependencies; skips and missing tools fail release validation.",
                  "- Merge only after inspecting the exact frozen SHA and green full validation; preserve it in the owner's approval record.",
                  "- Production is a separate explicit owner action using docs/OPERATIONS.md section 4; verify deployed SHA and health. Roll back to the previous deployed SHA on failure."]
        report = self.state / f"release-{identifier(cycle)}.md"
        report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return report

    def publish(self, cycle):
        with file_lock(self.state / "integration.lock"):
            release = self.release(cycle)
            if release["status"] == "REJECTED":
                raise Refused("owner rejected this release; preserve it and prepare an explicit revision")
            if not release["frozen"]:
                raise Refused("freeze before publishing the single draft PR")
            clean(release["worktree"])
            if git(release["worktree"], "rev-parse", "HEAD") != release["frozen"]:
                raise Refused("candidate changed")
            prs = json.loads(run(["gh", "pr", "list", "--state", "open", "--base", "main", "--json",
                                  "number,headRefName,url"], self.repo))
            matching = [p for p in prs if p["headRefName"] == release["branch"]]
            if len(matching) > 1 or any(p["headRefName"] != release["branch"] for p in prs):
                raise Refused("another main PR exists; explicitly consolidate rather than duplicate it")
            report = self.report(cycle)
            git(release["worktree"], "push", "origin", f"HEAD:refs/heads/{release['branch']}")
            if matching:
                url = matching[0]["url"]
                run(["gh", "pr", "edit", str(matching[0]["number"]), "--body-file", report], self.repo)
            else:
                url = run(["gh", "pr", "create", "--draft", "--base", "main", "--head", release["branch"],
                           "--title", f"MarketMind consolidated release {cycle}", "--body-file", report], self.repo)
            with self.db() as db:
                release["pr"] = url
                db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), cycle))
                self.event(db, cycle, "DRAFT_PR", {"url": url})
            return url

    def reject(self, cycle, approval):
        if not approval.strip():
            raise Refused("owner rejection reference is required")
        with file_lock(self.state / "integration.lock"), self.db() as db:
            release = self.get(db, "releases", cycle)
            release.update(status="REJECTED", rejection=approval)
            db.execute("UPDATE releases SET data=? WHERE id=?", (json.dumps(release), cycle))
            self.event(db, cycle, "OWNER_REJECTED", {"reference": approval})
            return release

    def status(self):
        with self.db() as db:
            return dict(tasks=[json.loads(r[0]) for r in db.execute("SELECT data FROM tasks ORDER BY id")],
                        releases=[json.loads(r[0]) for r in db.execute("SELECT data FROM releases ORDER BY id")],
                        workers=[dict(r) for r in db.execute("SELECT * FROM workers")])


def worker_command(agent, result, session=None):
    if agent not in AGENTS:
        raise Refused("only Claude Code and Codex are supported")
    if agent == "codex":
        argv = ["codex", "exec", "-c", 'sandbox_mode="workspace-write"', "-c", 'approval_policy="never"', "--json",
                "--output-schema", str(Path(__file__).with_name("collaboration-result.schema.json")),
                "--output-last-message", str(result)]
        return argv + (["resume", session, "-"] if session else ["-"])
    # Restrict Claude to file editing; the deterministic supervisor owns Git/tests.
    argv = ["claude", "-p", "--output-format", "json", "--permission-mode", "dontAsk",
            "--tools", "Read,Edit,Write,Glob,Grep", "--allowedTools", "Read,Edit,Write,Glob,Grep",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--json-schema", Path(__file__).with_name("collaboration-result.schema.json").read_text()]
    return argv + (["--resume", session] if session else [])


def worker(c, agent, max_tasks=1):
    """Bounded worker loop. No third agent, model download, API key or auto-publication."""
    with file_lock(c.state / f"worker-{agent}.lock"):
        with c.db() as db:
            old = db.execute("SELECT retry_after FROM workers WHERE agent=?", (agent,)).fetchone()
            if old and old[0] and old[0] > time.time():
                raise Refused("worker cooling down after interruption/unavailability")
        for _ in range(max_tasks):
            try:
                task = c.claim(agent, managed=True)
            except Refused:
                return  # Quiet when there is no eligible work; do not consume tokens polling.
            task = c.start(task["id"], task["lease"])
            key, lease = task["id"], task["lease"]
            stop = threading.Event()

            def pulse():
                while not stop.wait(15):
                    try:
                        c.heartbeat(key, lease)
                    except Refused:
                        return

            thread = threading.Thread(target=pulse, daemon=True)
            thread.start()
            try:
                result_path = Path(task["worktree"]) / ".collaboration-result.json"
                prompt = (f"Implement task {key} only. {task['description']}\nAcceptance: {task['acceptance']}\n"
                          f"Owned paths: {task['scopes']}. Contracts reserved: {task['contracts']}.\n"
                          "Read CLAUDE.md and docs/COLLABORATION.md. Edit only your paths, add a regression, "
                          "and return structured evidence. Do not commit/push/create PRs/deploy, start services, "
                          "read secrets, use broker/network APIs, call another agent or change approved scope. "
                          "The supervisor commits and runs validation. Return BLOCKED if scope cannot be completed.")
                argv = worker_command(agent, result_path, task.get("session"))
                if agent == "claude" and not task.get("session"):
                    task["session"] = str(uuid.uuid4())
                    argv += ["--session-id", task["session"]]
                    with c.db() as db:
                        current = c.owned(db, key, lease)
                        current.update(session=task["session"], session_agent=agent)
                        c.put(db, current)
                with c.db() as db:
                    db.execute("INSERT OR REPLACE INTO workers VALUES(?,?,?,?,?,NULL)",
                               (agent, "RUNNING", time.time(), os.getpid(), HOST))
                p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     cwd=task["worktree"], env=child_env(), text=True)
                with c.db() as db:
                    current = c.owned(db, key, lease)
                    current["child_pid"] = p.pid
                    c.put(db, current)
                p.stdin.write(prompt)
                p.stdin.close()
                output_lines = []
                for line in p.stdout:
                    if agent == "claude":
                        output_lines.append(line)
                    else:
                        try:
                            event = json.loads(line)
                            if event.get("type") == "thread.started":
                                with c.db() as db:
                                    current = c.owned(db, key, lease)
                                    current["session"] = event.get("thread_id")
                                    current["session_agent"] = agent
                                    c.put(db, current)
                        except json.JSONDecodeError:
                            continue
                p.wait()
                # Never persist raw provider conversation/tool output. Only final
                # structured completion evidence is retained in the local store.
                if p.returncode:
                    raise Refused(f"provider interrupted or unavailable (exit {p.returncode}); no automatic retry")
                if agent == "codex":
                    result = json.loads(result_path.read_text())
                    task["session"] = c.task(key).get("session")
                else:
                    output = json.loads("".join(output_lines))
                    task["session"] = output.get("session_id")
                    result = output.get("structured_output") or {}
                with c.db() as db:
                    current = c.owned(db, key, lease)
                    current["session"] = task.get("session")
                    current["session_agent"] = agent
                    c.put(db, current)
                if result.get("status") != "READY" or not result.get("evidence"):
                    raise Refused("worker did not report scope-complete work")
                result_path.unlink(missing_ok=True)
                changed = git(task["worktree"], "diff", "--name-only", "HEAD").splitlines()
                changed += git(task["worktree"], "ls-files", "--others", "--exclude-standard").splitlines()
                if not changed:
                    raise Refused("worker produced no implementation")
                for name in changed:
                    safe_path(name)
                    if not any(name == s or name.startswith(s + "/") for s in task["scopes"]):
                        raise Refused(f"worker changed an unowned file: {name}")
                git(task["worktree"], "add", "--", *changed)
                git(task["worktree"], "commit", "-m", f"{key}: {result['summary']}", "--", *changed)
                c.checkpoint(key, lease, result["evidence"])
                for level in ("fast", "service"):
                    if c.validate(key, lease, level)["status"] != "PASS":
                        return {"status": "FAIL", "task": key}
                c.complete(key, lease, result["evidence"])
            except (Refused, OSError, ValueError) as exc:
                unavailable = isinstance(exc, OSError) or "provider interrupted or unavailable" in str(exc)
                with c.db() as db:
                    db.execute("INSERT OR REPLACE INTO workers VALUES(?,?,?,?,?,?)",
                               (agent, "UNAVAILABLE" if unavailable else "IDLE", time.time(), os.getpid(), HOST,
                                time.time() + 300 if unavailable else None))
                if alive(c.task(key).get("child_pid")):
                    # A pipe/read failure is not proof that the provider stopped.
                    # Keep its scope reservation; recover will probe both PIDs.
                    return {"status": "FAIL", "task": key, "reason": "provider still alive; lease preserved"}
                if c.task(key)["status"] in ACTIVE:
                    c.fail(key, lease, str(exc))
                if unavailable and not alive(c.task(key).get("child_pid")):
                    with c.db() as db:
                        stopped = c.get(db, "tasks", key)
                        stopped.update(pid=None, child_pid=None)
                        c.put(db, stopped)
                    try:
                        c.retry(key)  # Clean checkpoints only; dirty changes remain blocked.
                    except Refused:
                        pass
                return {"status": "FAIL", "task": key}
            finally:
                stop.set()
                thread.join(timeout=1)
        with c.db() as db:
            db.execute("INSERT OR REPLACE INTO workers VALUES(?,?,?,?,?,NULL)",
                       (agent, "IDLE", time.time(), os.getpid(), HOST))


def supervise(c, cycle, rounds=1, interval=30):
    """Deterministic scheduler, not another AI. Start only the two approved CLIs."""
    with file_lock(c.state / "supervisor.lock"):
        children = {}
        for turn in range(rounds):
            c.recover()
            status = c.status()
            for agent in sorted(AGENTS):
                if any(t.get("agent") == agent and t["status"] in ACTIVE for t in status["tasks"]):
                    continue
                previous = children.get(agent)
                if previous and previous.poll() is None:
                    continue
                worker_state = next((w for w in status["workers"] if w["agent"] == agent), {})
                if (worker_state.get("retry_after") or 0) > time.time():
                    continue
                if not any(t["cycle"] == cycle and t["status"] in ("READY", "REASSIGNABLE")
                           and t.get("assigned") in (None, agent) for t in status["tasks"]):
                    continue
                with (c.state / f"worker-{agent}.log").open("a") as out:
                    children[agent] = subprocess.Popen(
                        [sys.executable, str(Path(__file__).resolve()), "--repo", str(c.repo), "worker", agent],
                        env=child_env(), stdout=out, stderr=out,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                        start_new_session=os.name != "nt")
            if not c.release(cycle)["frozen"]:
                c.integrate(cycle)
            if turn + 1 < rounds:
                time.sleep(interval)
        return {"rounds": rounds, "workers": {a: p.pid for a, p in children.items()}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init"); p.add_argument("cycle"); p.add_argument("--base", default="origin/develop")
    p = sub.add_parser("add")
    p.add_argument("id"); p.add_argument("cycle"); p.add_argument("--description", required=True)
    p.add_argument("--acceptance", required=True); p.add_argument("--scope", nargs="+", required=True)
    p.add_argument("--dependencies", nargs="*", default=[]); p.add_argument("--contracts", nargs="*", default=[])
    p.add_argument("--priority", type=int, default=2); p.add_argument("--assigned", choices=sorted(AGENTS))
    p.add_argument("--areas", nargs="+", default=["ops"]); p.add_argument("--tests", nargs="*", default=[])
    p.add_argument("--approval")
    p = sub.add_parser("claim"); p.add_argument("agent", choices=sorted(AGENTS)); p.add_argument("--task")
    p = sub.add_parser("adopt"); p.add_argument("id"); p.add_argument("lease"); p.add_argument("worktree")
    p = sub.add_parser("import-board"); p.add_argument("path", default="docs/BOARD.md", nargs="?")
    p = sub.add_parser("plan"); p.add_argument("id"); p.add_argument("cycle")
    p.add_argument("--scope", nargs="+", required=True); p.add_argument("--tests", nargs="+", required=True)
    p.add_argument("--areas", nargs="+", required=True); p.add_argument("--contracts", nargs="*", default=[])
    p.add_argument("--approval")
    p = sub.add_parser("retry"); p.add_argument("id")
    p = sub.add_parser("supersede"); p.add_argument("id"); p.add_argument("--by", required=True)
    p.add_argument("--reason", required=True); p.add_argument("--preserved")
    p = sub.add_parser("rollover"); p.add_argument("cycle"); p.add_argument("next_cycle")
    sub.add_parser("export")
    for name in ("start", "heartbeat", "checkpoint", "complete", "validate"):
        p = sub.add_parser(name); p.add_argument("id"); p.add_argument("lease")
        if name in ("checkpoint", "complete"): p.add_argument("--evidence", required=True)
        if name == "validate": p.add_argument("level", choices=["fast", "service"])
    p = sub.add_parser("recover"); p.add_argument("--age", type=int, default=300)
    p.add_argument("--confirm-interactive-stopped", action="store_true")
    for name in ("integrate", "freeze", "validate-release", "report", "publish"):
        p = sub.add_parser(name); p.add_argument("cycle")
        if name == "validate-release": p.add_argument("--background", action="store_true")
    p = sub.add_parser("worker"); p.add_argument("agent", choices=sorted(AGENTS)); p.add_argument("--max-tasks", type=int, default=1)
    p = sub.add_parser("supervise"); p.add_argument("cycle")
    p.add_argument("--rounds", type=int, default=1); p.add_argument("--interval", type=int, default=30)
    p = sub.add_parser("reject"); p.add_argument("cycle"); p.add_argument("--approval", required=True)
    p = sub.add_parser("revise"); p.add_argument("cycle"); p.add_argument("--reason", required=True)
    p.add_argument("--approval")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    c = Coordinator(args.repo)
    try:
        cmd = args.command
        if cmd == "init": result = c.init(args.cycle, args.base)
        elif cmd == "add": result = c.add(args.id, args.cycle, args.description, args.acceptance, args.scope,
            args.dependencies, args.contracts, args.priority, args.assigned, args.areas, args.tests, args.approval)
        elif cmd == "claim": result = c.claim(args.agent, args.task)
        elif cmd == "adopt": result = c.adopt(args.id, args.lease, args.worktree)
        elif cmd == "import-board": result = c.import_board(args.path)
        elif cmd == "plan": result = c.plan(args.id, args.cycle, args.scope, args.tests, args.areas, args.contracts, args.approval)
        elif cmd == "retry": result = c.retry(args.id)
        elif cmd == "supersede": result = c.supersede(args.id, args.by, args.reason, args.preserved)
        elif cmd == "rollover": result = c.rollover(args.cycle, args.next_cycle)
        elif cmd == "export": result = c.export()
        elif cmd in ("start", "heartbeat"): result = getattr(c, cmd)(args.id, args.lease)
        elif cmd in ("checkpoint", "complete"): result = getattr(c, cmd)(args.id, args.lease, args.evidence)
        elif cmd == "validate": result = c.validate(args.id, args.lease, args.level)
        elif cmd == "recover": result = c.recover(args.age, args.confirm_interactive_stopped)
        elif cmd == "worker":
            if not 1 <= args.max_tasks <= 100: raise Refused("max-tasks must be between 1 and 100")
            result = worker(c, args.agent, args.max_tasks)
        elif cmd == "supervise":
            if not 1 <= args.rounds <= 2880 or args.interval < 15:
                raise Refused("supervision requires 1..2880 rounds and interval >=15 seconds")
            result = supervise(c, args.cycle, args.rounds, args.interval)
        elif cmd == "reject": result = c.reject(args.cycle, args.approval)
        elif cmd == "revise": result = c.revise(args.cycle, args.reason, args.approval)
        elif cmd == "validate-release" and args.background:
            log = c.state / f"background-{identifier(args.cycle)}.log"
            with log.open("a") as out:
                p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--repo", str(c.repo),
                                      "validate-release", args.cycle], stdout=out, stderr=out,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                                     start_new_session=os.name != "nt")
            result = dict(pid=p.pid, log=str(log))
        elif cmd == "validate-release": result = c.validate_release(args.cycle)
        elif cmd == "status": result = c.status()
        else: result = getattr(c, cmd)(args.cycle)
        print(json.dumps(result, indent=2, default=str))
        return 1 if isinstance(result, dict) and result.get("status") == "FAIL" else 0
    except (Refused, OSError) as exc:
        print(f"collaboration: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
