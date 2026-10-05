"""AI-020/021 local draft: metadata index, no repository execution or model calls.

All source reads go through ToolRunner. Files modified by redaction are reported
and excluded: sanitized content cannot be presented as an exact source snippet.
Git metadata is an optional trusted-caller snapshot, never fabricated by a scan.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

from pydantic import BaseModel, ConfigDict, Field

from aiad.tools import PathScope, ToolRequest, ToolRunner

GENERATED = (
    "node_modules",
    ".venv",
    "venv",
    ".next-new",
    ".next-prev",
    "*.png",
    "*.jpg",
    "*.jpeg",
    "*.gif",
    "*.sqlite3",
    "*.db",
    "*.patch",
    ".next",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "coverage",
    "*.min.js",
    "*.map",
    "*.pyc",
    "package-lock.json",
    "pnpm-lock.yaml",
)
LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".md": "markdown",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".css": "css",
    ".html": "html",
    ".rs": "rust",
    ".go": "go",
}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GitSnapshot(Model):
    head: str | None = None
    branch: str | None = None
    status: tuple[str, ...] = ()
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    provenance: str


class Project(Model):
    project_id: str
    root: str
    attached_at: datetime
    indexed_at: datetime | None = None  # last completed index (T-156); None until indexed
    git: GitSnapshot | None = None
    warnings: tuple[str, ...] = ()


class SkippedFile(Model):
    path: str
    reason: str


class IndexReport(Model):
    project_id: str
    updated: int
    unchanged: int
    deleted: int
    skipped: tuple[SkippedFile, ...]
    search_backend: str


class Snippet(Model):
    project_id: str
    path: str
    start_line: int
    end_line: int
    content: str
    source_sha256: str
    language: str
    symbols: tuple[str, ...]
    test_hint: bool


class IndexFailure(Exception):
    """Bounded safe error code; no raw filesystem or tool exception details."""


def _source_lines(text: str) -> list[str]:
    """Keep bytes represented by text; only CR, LF and CRLF end source lines."""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)


def _symbols(text: str, language: str) -> list[str]:
    if language == "python":
        try:
            return [
                node.name
                for node in ast.walk(ast.parse(text))
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                )
            ][:200]
        except (SyntaxError, ValueError, RecursionError):
            return []
    return re.findall(
        r"(?m)^\s*(?:export\s+)?(?:async\s+)?(?:function|class|def|fn)\s+(\w+)", text
    )[:200]


class RepositoryIndex:
    def __init__(
        self,
        data_dir: Path,
        runner: ToolRunner | None = None,
        *,
        enable_fts: bool = True,
        max_file_bytes: int = 1048576,
        max_entries: int = 5000,
        max_total_bytes: int = 8388608,
    ):
        if (
            not 1 <= max_file_bytes <= 1048576
            or not 1 <= max_entries <= 10000
            or max_total_bytes < 1
        ):
            raise ValueError("invalid index limits")
        self.data_dir = Path(os.path.abspath(data_dir))
        self.runner = runner or ToolRunner(extra_exclusions=GENERATED)
        self.max_file_bytes = max_file_bytes
        self.max_entries = max_entries
        self.max_total_bytes = max_total_bytes
        self._conn: sqlite3.Connection | None = None
        self._enable_fts = enable_fts
        self.fts = False

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._open()
        return self._conn

    def _open(self) -> None:
        self._check_storage()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._check_storage()
        self._conn = sqlite3.connect(
            self.data_dir / "repository-index.sqlite3", timeout=3
        )
        try:
            self._initialize_database()
        except sqlite3.Error as error:
            self.close()
            raise IndexFailure("INDEX_DATABASE_ERROR") from error

    def _initialize_database(self) -> None:
        self.conn.create_function(
            "source_contains",
            2,
            lambda content, query: any(
                query.casefold() in line.casefold()
                for line in _source_lines(content.decode("utf-8"))
            ),
            deterministic=True,
        )
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=3000")
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS context_migrations(version INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS projects(
                project_id TEXT PRIMARY KEY, root TEXT NOT NULL UNIQUE, metadata TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files(
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                path TEXT NOT NULL, source_sha256 TEXT NOT NULL, content BLOB NOT NULL,
                language TEXT NOT NULL, symbols TEXT NOT NULL, test_hint INTEGER NOT NULL,
                line_count INTEGER NOT NULL, size_bytes INTEGER NOT NULL,
                PRIMARY KEY(project_id,path));
            CREATE TABLE IF NOT EXISTS skips(
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                path TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(project_id,path));
            INSERT OR IGNORE INTO context_migrations VALUES (10);
        """)
        self.fts = False
        if self._enable_fts:
            try:
                self.conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS file_search USING fts5(project_id UNINDEXED, path UNINDEXED, content)"
                )
                self.conn.execute("DELETE FROM file_search")
                self.conn.execute(
                    "INSERT INTO file_search SELECT project_id,path,CAST(content AS TEXT) FROM files"
                )
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
        self.conn.commit()

    def _check_storage(self) -> None:
        """Reject existing links before writes; not protection from hostile races."""
        database = self.data_dir / "repository-index.sqlite3"
        for path in [*reversed(self.data_dir.parents), self.data_dir, database]:
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or (
                getattr(info, "st_file_attributes", 0) & 0x400
            ):
                raise IndexFailure("LINKED_INDEX_STORAGE")
            if path == database and (
                not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            ):
                raise IndexFailure("INVALID_INDEX_DATABASE")
        # SQLite may open these names while committing or recovering.
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = database.with_name(database.name + suffix)
            try:
                info = sidecar.lstat()
            except FileNotFoundError:
                continue
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
            ):
                raise IndexFailure("INVALID_INDEX_SIDECAR")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def attach(self, root: Path, *, git_snapshot: GitSnapshot | None = None) -> Project:
        scope = PathScope(root)
        self._check_storage()
        if self.data_dir.is_relative_to(scope.root):
            raise IndexFailure("INDEX_STORAGE_INSIDE_REPOSITORY")
        row = self.conn.execute(
            "SELECT metadata FROM projects WHERE root=?", (str(scope.root),)
        ).fetchone()
        if row:
            return Project.model_validate_json(row[0])
        project = Project(
            project_id=secrets.token_urlsafe(18),
            root=str(scope.root),
            attached_at=datetime.now(UTC),
            git=git_snapshot,
            warnings=()
            if git_snapshot
            else ("Git snapshot unavailable; no repository subprocess was executed.",),
        )
        with self.conn:
            self.conn.execute(
                "INSERT INTO projects VALUES (?,?,?)",
                (project.project_id, project.root, project.model_dump_json()),
            )
        return project

    def detach(self, root_or_id: str | Path) -> Project:
        """Forget an attached project and its indexed snapshot (T-156).

        Matches the stored root (the path need not exist any more, so stale
        entries can be removed) or, failing that, the project id. Only the
        index database is changed; the repository itself is never touched.
        """
        text = str(root_or_id)
        candidates = [text, os.path.abspath(text)]
        try:
            candidates.append(str(Path(text).resolve()))
        except (OSError, RuntimeError):
            pass
        self._check_storage()
        row = None
        for candidate in candidates:
            row = self.conn.execute(
                "SELECT project_id, metadata FROM projects WHERE root=?", (candidate,)
            ).fetchone()
            if row:
                break
        if row is None:
            row = self.conn.execute(
                "SELECT project_id, metadata FROM projects WHERE project_id=?", (text,)
            ).fetchone()
        if row is None:
            raise IndexFailure("UNKNOWN_PROJECT")
        project_id = row[0]
        with self.conn:
            if self.fts:
                self.conn.execute(
                    "DELETE FROM file_search WHERE project_id=?", (project_id,)
                )
            self.conn.execute("DELETE FROM files WHERE project_id=?", (project_id,))
            self.conn.execute("DELETE FROM skips WHERE project_id=?", (project_id,))
            self.conn.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
        return Project.model_validate_json(row[1])

    def project(self, project_id: str) -> Project:
        row = self.conn.execute(
            "SELECT metadata FROM projects WHERE project_id=?", (project_id,)
        ).fetchone()
        if row is None:
            raise IndexFailure("UNKNOWN_PROJECT")
        return Project.model_validate_json(row[0])

    def index(
        self, project_id: str, *, cancel: Event | None = None, seconds: float = 30
    ) -> IndexReport:
        project = self.project(project_id)
        if not 0 < seconds <= 300:
            raise ValueError("index deadline must be between 0 and 300 seconds")
        deadline = datetime.now(UTC) + timedelta(seconds=seconds)
        grant = self.runner.issue_grant(
            task_id=project_id,
            root=Path(project.root),
            expires_at=deadline,
            max_bytes=self.max_file_bytes,
            max_files=10000,
            max_results=1000,
        )

        def invoke(operation: str, path: str):
            result = self.runner.run(
                ToolRequest(
                    task_id=project_id,
                    grant_id=grant.grant_id,
                    operation=operation,
                    path=path,
                    deadline=deadline,
                ),
                cancel,
            )
            if result.status in {"cancelled", "deadline", "error"}:
                raise IndexFailure(result.code)
            return result

        def checkpoint():
            if cancel is not None and cancel.is_set():
                raise IndexFailure("CANCELLED")
            if datetime.now(UTC) >= deadline:
                raise IndexFailure("DEADLINE")

        collected: dict[str, tuple] = {}
        skips: list[SkippedFile] = []
        pending = ["."]
        visible = _git_visible(Path(project.root))  # honour .gitignore when the root is a git checkout
        count = total_bytes = 0
        try:
            while pending:
                listing = invoke("list_directory", pending.pop())
                if listing.status != "ok" or listing.truncated:
                    raise IndexFailure("INCOMPLETE_DIRECTORY_SCAN")
                for entry in listing.entries:
                    checkpoint()
                    count += 1
                    if count > self.max_entries:
                        raise IndexFailure("INDEX_ENTRY_LIMIT")
                    if entry.excluded_reason:
                        skips.append(
                            SkippedFile(path=entry.path, reason=entry.excluded_reason)
                        )
                        continue
                    if any(
                        fnmatch.fnmatchcase(part.lower(), pattern.lower())
                        for part in Path(entry.path).parts
                        for pattern in GENERATED
                    ):
                        skips.append(
                            SkippedFile(path=entry.path, reason="GENERATED_PATH")
                        )
                        continue
                    rel = Path(entry.path).as_posix().removeprefix("./")
                    if visible is not None and (
                        (entry.kind == "directory" and not any(v.startswith(rel + "/") for v in visible))
                        or (entry.kind != "directory" and rel not in visible)
                    ):
                        skips.append(SkippedFile(path=entry.path, reason="GIT_IGNORED"))
                        continue
                    if entry.kind == "directory":
                        pending.append(entry.path)
                        continue
                    result = invoke("read_file", entry.path)
                    if result.status != "ok" or result.redacted or result.truncated:
                        reason = "REDACTED_CONTENT" if result.redacted else result.code
                        skips.append(SkippedFile(path=entry.path, reason=reason))
                        continue
                    if not result.source_sha256 or result.source_bytes is None:
                        raise IndexFailure("MISSING_SOURCE_METADATA")
                    raw = result.output.encode("utf-8")
                    if (
                        len(raw) != result.source_bytes
                        or hashlib.sha256(raw).hexdigest() != result.source_sha256
                    ):
                        raise IndexFailure("INCOMPLETE_SOURCE_READ")
                    total_bytes += len(raw)
                    if total_bytes > self.max_total_bytes:
                        raise IndexFailure("INDEX_BYTE_LIMIT")
                    language = LANGUAGES.get(Path(entry.path).suffix.lower(), "text")
                    test_hint = (
                        Path(entry.path).name.startswith("test_")
                        or "tests" in Path(entry.path).parts
                    )
                    collected[entry.path] = (
                        result.source_sha256,
                        raw,
                        language,
                        json.dumps(_symbols(result.output, language)),
                        int(test_hint),
                        len(_source_lines(result.output)),
                        len(raw),
                    )
            if cancel is not None and cancel.is_set():
                raise IndexFailure("CANCELLED")
            if datetime.now(UTC) >= deadline:
                raise IndexFailure("DEADLINE")
            old = {
                path: source_hash
                if hashlib.sha256(content).hexdigest() == source_hash
                else None
                for path, source_hash, content in self.conn.execute(
                    "SELECT path,source_sha256,content FROM files WHERE project_id=?",
                    (project_id,),
                )
            }
            changed = {
                p: data for p, data in collected.items() if old.get(p) != data[0]
            }
            deleted = set(old) - set(collected)
            with self.conn:
                for path in deleted:
                    checkpoint()
                    self.conn.execute(
                        "DELETE FROM files WHERE project_id=? AND path=?",
                        (project_id, path),
                    )
                    if self.fts:
                        self.conn.execute(
                            "DELETE FROM file_search WHERE project_id=? AND path=?",
                            (project_id, path),
                        )
                for path, values in changed.items():
                    checkpoint()
                    self.conn.execute(
                        "INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?)",
                        (project_id, path, *values),
                    )
                    if self.fts:
                        self.conn.execute(
                            "DELETE FROM file_search WHERE project_id=? AND path=?",
                            (project_id, path),
                        )
                        self.conn.execute(
                            "INSERT INTO file_search VALUES (?,?,?)",
                            (project_id, path, values[1].decode("utf-8")),
                        )
                self.conn.execute("DELETE FROM skips WHERE project_id=?", (project_id,))
                self.conn.executemany(
                    "INSERT INTO skips VALUES (?,?,?)",
                    [(project_id, s.path, s.reason) for s in skips],
                )
                checkpoint()
                self.conn.execute(
                    "UPDATE projects SET metadata=? WHERE project_id=?",
                    (
                        project.model_copy(
                            update={"indexed_at": datetime.now(UTC)}
                        ).model_dump_json(),
                        project_id,
                    ),
                )
            return IndexReport(
                project_id=project_id,
                updated=len(changed),
                unchanged=len(collected) - len(changed),
                deleted=len(deleted),
                skipped=tuple(skips),
                search_backend="literal",
            )
        finally:
            self.runner.revoke(grant.grant_id)

    def snippet(
        self,
        project_id: str,
        path: str,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> Snippet:
        self.project(project_id)
        row = self.conn.execute(
            "SELECT source_sha256,content,language,symbols,test_hint FROM files WHERE project_id=? AND path=?",
            (project_id, path),
        ).fetchone()
        if not row:
            raise IndexFailure("UNKNOWN_SOURCE")
        if hashlib.sha256(row[1]).hexdigest() != row[0]:
            raise IndexFailure("CORRUPT_SOURCE_SNAPSHOT")
        lines = _source_lines(row[1].decode("utf-8"))
        end = len(lines) if end_line is None else end_line
        if start_line < 1 or end < start_line or end > len(lines):
            raise IndexFailure("INVALID_RANGE")
        return Snippet(
            project_id=project_id,
            path=path,
            start_line=start_line,
            end_line=end,
            content="".join(lines[start_line - 1 : end]),
            source_sha256=row[0],
            language=row[2],
            symbols=tuple(json.loads(row[3])),
            test_hint=bool(row[4]),
        )

    def search(self, project_id: str, query: str, *, limit: int = 20) -> list[Snippet]:
        """Find literal, case-insensitive matches within exact source lines.

        FTS tokenization cannot safely prefilter substring or identifier queries.
        Scan the bounded local snapshot so results are independent of FTS support.
        """
        self.project(project_id)
        if not query.strip() or len(query) > 1024 or not 1 <= limit <= 100:
            raise ValueError("invalid search query or result limit")
        rows = self.conn.execute(
            "SELECT path FROM files WHERE project_id=? AND source_contains(content, ?) ORDER BY path LIMIT ?",
            (project_id, query, limit),
        ).fetchall()
        results = []
        for (path,) in rows:
            snippet = self.snippet(project_id, path)
            line = next(
                (
                    i
                    for i, text in enumerate(_source_lines(snippet.content), 1)
                    if query.casefold() in text.casefold()
                ),
                1,
            )
            results.append(
                self.snippet(
                    project_id, path, max(1, line - 2), min(snippet.end_line, line + 2)
                )
            )
        return results


def _git_visible(root: Path) -> set[str] | None:
    """Files git would show (tracked + untracked, minus .gitignore'd), or None when root is not a git checkout.

    Runtime data, virtual environments and build output are ignored by the project's own rules, so they never
    count against the index limits. A private temporary global config marks the folder safe for this read-only
    listing (git >= 2.35.2 refuses folders owned by another user otherwise).
    """
    import subprocess
    import tempfile

    if not (root / ".git").exists():
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".gitconfig", delete=False) as cfg:
        cfg.write("[safe]\n\tdirectory = *\n")
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, timeout=30, check=True,
            env={"PATH": "/usr/bin:/bin:/usr/local/bin", "GIT_CONFIG_GLOBAL": cfg.name, "GIT_CONFIG_NOSYSTEM": "1"},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        Path(cfg.name).unlink(missing_ok=True)
    return {p for p in out.decode("utf-8", "replace").split("\0") if p}
