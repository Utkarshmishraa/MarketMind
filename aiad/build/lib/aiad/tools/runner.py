"""AI-034: bounded read-only tools; not a sandbox for concurrent hostile writers.

Grants are issued by trusted backend code, not repository content or model output.
All symlink/reparse components are denied. No subprocess, write or network exists.
Cancellation/deadlines are cooperative checkpoints; an OS filesystem call itself
cannot be interrupted here. Do not attach hostile concurrently modified roots.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import secrets
import stat
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path, PureWindowsPath
from threading import Event
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aiad.security.redact import redact, redact_preserving_lines


class ToolCategory(str, Enum):
    READ_ONLY = "READ_ONLY"
    SAFE_WRITE = "SAFE_WRITE"
    EXECUTION = "EXECUTION"
    NETWORK = "NETWORK"
    DESTRUCTIVE = "DESTRUCTIVE"


READ_OPERATIONS = frozenset({"list_directory", "read_file", "text_search"})
BASE_EXCLUSIONS = (
    ".env*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "credentials*",
    "secrets*",
    "id_rsa*",
    ".git",
    ".aws",
    ".ssh",
    ".venv",
    "node_modules",
)
DEVICE_NAMES = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"{p}{i}" for p in ("com", "lpt") for i in range(1, 10)}
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolGrant(StrictModel):
    grant_id: str
    task_id: str = Field(min_length=1)
    root: Path
    operations: frozenset[str] = READ_OPERATIONS
    max_bytes: int = Field(default=65536, ge=1, le=1048576)
    max_files: int = Field(default=100, ge=1, le=10000)
    max_results: int = Field(default=50, ge=1, le=1000)
    expires_at: datetime


class ToolRequest(StrictModel):
    task_id: str = Field(min_length=1)
    grant_id: str
    operation: str
    category: ToolCategory = ToolCategory.READ_ONLY
    path: str = "."
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    query: str | None = Field(default=None, min_length=1, max_length=1024)
    deadline: datetime

    @field_validator("deadline")
    @classmethod
    def aware_deadline(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("deadline must include a timezone")
        return value


class ToolResult(StrictModel):
    status: Literal["ok", "denied", "cancelled", "deadline", "error"]
    code: str
    output: str = ""
    stopped: bool = True
    truncated: bool = False
    source_sha256: str | None = None
    source_bytes: int | None = None
    redacted: bool = False
    entries: tuple[ToolEntry, ...] = ()


class ToolEntry(StrictModel):
    path: str
    kind: Literal["file", "directory", "unknown"]
    excluded_reason: str | None = None


class Denial(Exception):
    pass


def _linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & 0x400
    )


class PathScope:
    def __init__(self, root: Path, extra_exclusions: tuple[str, ...] = ()):
        absolute = Path(os.path.abspath(root))
        self.extra_exclusions = tuple(extra_exclusions)
        if os.name == "nt":
            import ctypes

            if ctypes.windll.kernel32.GetDriveTypeW(str(absolute.anchor)) == 4:
                raise Denial("NETWORK_ROOT")
        if str(absolute).startswith(("\\\\", "//")):
            raise Denial("NETWORK_ROOT")
        for component in [*reversed(absolute.parents), absolute]:
            if _linked(component):
                raise Denial("LINK_OR_REPARSE")
            if self._excluded(component.name):
                raise Denial("SENSITIVE_PATH")
        self.root = absolute.resolve(strict=True)
        if not self.root.is_dir():
            raise Denial("ROOT_NOT_DIRECTORY")
        self.exclusions = BASE_EXCLUSIONS + tuple(extra_exclusions)

    def _excluded(self, name: str) -> bool:
        lower = name.lower()
        baseline = tuple(
            p for p in BASE_EXCLUSIONS if lower != ".env.example" or p != ".env*"
        )
        return any(
            fnmatch.fnmatchcase(lower, p.lower())
            for p in baseline + self.extra_exclusions
        )

    def resolve(self, value: str) -> Path:
        if not value or "\x00" in value:
            raise Denial("INVALID_PATH")
        normalized = value.replace("\\", "/")
        windows = PureWindowsPath(value)
        if windows.drive or windows.root or Path(normalized).is_absolute():
            raise Denial("ABSOLUTE_PATH")
        parts = normalized.split("/")
        if ".." in parts:
            raise Denial("PATH_TRAVERSAL")
        path = self.root
        for part in parts:
            if part in {"", "."}:
                continue
            if ":" in part or "~" in part or part.endswith((" ", ".")):
                raise Denial("AMBIGUOUS_PATH")
            if part.split(".", 1)[0].lower() in DEVICE_NAMES:
                raise Denial("DEVICE_PATH")
            if self._excluded(part):
                raise Denial("SENSITIVE_PATH")
            path /= part
            if _linked(path):
                raise Denial("LINK_OR_REPARSE")
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(self.root):
            raise Denial("OUTSIDE_ROOT")
        return resolved


class ToolRunner:
    def __init__(self, extra_exclusions: tuple[str, ...] = ()):
        self._grants: dict[str, tuple[ToolGrant, PathScope]] = {}
        self._extra_exclusions = tuple(extra_exclusions)

    def issue_grant(
        self,
        *,
        task_id: str,
        root: Path,
        expires_at: datetime,
        operations: frozenset[str] = READ_OPERATIONS,
        max_bytes: int = 65536,
        max_files: int = 100,
        max_results: int = 50,
    ) -> ToolGrant:
        """Trusted backend only: never expose grant issuance as a model tool."""
        if expires_at.tzinfo is None or expires_at <= datetime.now(UTC):
            raise ValueError("grant expiry must be a future aware timestamp")
        if not operations or not operations.issubset(READ_OPERATIONS):
            raise ValueError("only implemented read-only operations may be granted")
        scope = PathScope(root, self._extra_exclusions)
        grant = ToolGrant(
            grant_id=secrets.token_urlsafe(32),
            task_id=task_id,
            root=scope.root,
            expires_at=expires_at,
            operations=operations,
            max_bytes=max_bytes,
            max_files=max_files,
            max_results=max_results,
        )
        self._grants[grant.grant_id] = grant, scope
        return grant

    def revoke(self, grant_id: str) -> None:
        self._grants.pop(grant_id, None)

    def _check(self, request: ToolRequest, grant: ToolGrant, cancel: Event) -> None:
        if cancel.is_set():
            raise Denial("CANCELLED")
        if grant.grant_id not in self._grants:
            raise Denial("GRANT_REVOKED")
        now = datetime.now(UTC)
        if now >= grant.expires_at:
            raise Denial("GRANT_EXPIRED")
        if now >= request.deadline:
            raise Denial("DEADLINE")

    def _read(
        self, path: Path, request: ToolRequest, grant: ToolGrant, cancel: Event
    ) -> str:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise Denial("NOT_REGULAR_FILE")
        if before.st_nlink > 1:
            raise Denial("HARDLINK_FILE")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as file:
            opened = os.fstat(file.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise Denial("SOURCE_CHANGED")
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise Denial("NOT_REGULAR_FILE")
            if os.fstat(file.fileno()).st_size > grant.max_bytes:
                raise Denial("BYTE_LIMIT")
            data = bytearray()
            while len(data) <= grant.max_bytes:
                self._check(request, grant, cancel)
                chunk = file.read(min(8192, grant.max_bytes + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > grant.max_bytes:
                raise Denial("BYTE_LIMIT")
            after = os.fstat(file.fileno())
            if (before.st_size, before.st_mtime_ns) != (
                after.st_size,
                after.st_mtime_ns,
            ):
                raise Denial("SOURCE_CHANGED")
        if b"\x00" in data:
            raise Denial("BINARY_FILE")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Denial("BINARY_FILE") from exc

    def run(self, request: ToolRequest, cancel: Event | None = None) -> ToolResult:
        cancellation = cancel if cancel is not None else Event()
        entry = self._grants.get(request.grant_id)
        if entry is None:
            return ToolResult(status="denied", code="UNKNOWN_GRANT")
        grant, scope = entry
        try:
            if request.task_id != grant.task_id:
                raise Denial("FOREIGN_TASK")
            if (
                request.category != ToolCategory.READ_ONLY
                or request.operation not in grant.operations
            ):
                raise Denial("OPERATION_DENIED")
            self._check(request, grant, cancellation)
            path = scope.resolve(request.path)
            metadata: dict = {}
            output, truncated = self._execute(
                path, scope, request, grant, cancellation, metadata
            )
            self._check(request, grant, cancellation)
            safe = redact(output).encode("utf-8")
            self._check(request, grant, cancellation)
            if len(safe) > grant.max_bytes:
                truncated = True
            return ToolResult(
                status="ok",
                code="OK",
                output=safe[: grant.max_bytes].decode("utf-8", errors="ignore"),
                truncated=truncated,
                **metadata,
            )
        except Denial as exc:
            code = str(exc)
            status = (
                "cancelled"
                if code == "CANCELLED"
                else "deadline"
                if code == "DEADLINE"
                else "denied"
            )
            return ToolResult(status=status, code=code)
        except OSError:
            return ToolResult(status="error", code="FILESYSTEM_ERROR")

    def _execute(
        self,
        path: Path,
        scope: PathScope,
        request: ToolRequest,
        grant: ToolGrant,
        cancel: Event,
        metadata: dict,
    ) -> tuple[str, bool]:
        if request.operation == "read_file":
            if request.end_line is not None and request.end_line < request.start_line:
                raise Denial("INVALID_RANGE")
            text = self._read(path, request, grant, cancel)
            raw = text.encode("utf-8")
            metadata.update(
                source_sha256=hashlib.sha256(raw).hexdigest(),
                source_bytes=len(raw),
                redacted=redact(text) != text,
            )
            # Redact the whole file before slicing so a line range cannot cut a multi-line secret
            # (for example the middle of a private key) away from its BEGIN/END markers.
            safe_text = redact_preserving_lines(text)
            return "".join(
                safe_text.splitlines(keepends=True)[
                    request.start_line - 1 : request.end_line
                ]
            ), False
        if not path.is_dir():
            raise Denial("NOT_DIRECTORY")
        if request.operation == "text_search" and request.query is None:
            raise Denial("MISSING_QUERY")
        lines: list[str] = []
        output_bytes = 0
        scanned = 0
        manifest_bytes = 0
        pending = [path]
        manifest: list[ToolEntry] = []
        while pending:
            directory = pending.pop()
            scope.resolve(directory.relative_to(scope.root).as_posix())
            with os.scandir(directory) as entries:
                for entry in entries:
                    self._check(request, grant, cancel)
                    scanned += 1
                    if scanned > grant.max_files:
                        return "\n".join(lines), True
                    relative = Path(entry.path).relative_to(scope.root).as_posix()
                    try:
                        candidate = scope.resolve(relative)
                    except Denial as exc:
                        if request.operation == "list_directory":
                            safe_path = redact(relative)
                            item = ToolEntry(
                                path=safe_path, kind="unknown", excluded_reason=str(exc)
                            )
                            manifest_bytes += len(
                                item.model_dump_json().encode("utf-8")
                            )
                            if manifest_bytes > grant.max_bytes:
                                metadata["entries"] = tuple(manifest)
                                return "\n".join(lines), True
                            manifest.append(item)
                            metadata["entries"] = tuple(manifest)
                            if len(manifest) >= grant.max_results:
                                return "\n".join(lines), True
                        continue
                    if request.operation == "list_directory":
                        line = relative + ("/" if candidate.is_dir() else "")
                        output_bytes += len(line.encode("utf-8")) + 1
                        if output_bytes > grant.max_bytes:
                            return "\n".join(lines), True
                        lines.append(line)
                        safe_path = redact(relative)
                        item = ToolEntry(
                            path=safe_path,
                            kind="directory" if candidate.is_dir() else "file",
                            excluded_reason="REDACTED_PATH"
                            if safe_path != relative
                            else None,
                        )
                        manifest_bytes += len(item.model_dump_json().encode("utf-8"))
                        if manifest_bytes > grant.max_bytes:
                            return "\n".join(lines), True
                        manifest.append(item)
                        metadata["entries"] = tuple(manifest)
                    elif candidate.is_dir():
                        pending.append(candidate)
                    else:
                        try:
                            text = self._read(candidate, request, grant, cancel)
                        except Denial as exc:
                            if str(exc) in {
                                "BYTE_LIMIT",
                                "BINARY_FILE",
                                "NOT_REGULAR_FILE",
                            }:
                                continue
                            raise
                        for number, line in enumerate(
                            redact_preserving_lines(text).splitlines(), 1
                        ):
                            self._check(request, grant, cancel)
                            if request.query in line:
                                match = f"{relative}:{number}:{line}"
                                output_bytes += len(match.encode("utf-8")) + 1
                                if output_bytes > grant.max_bytes:
                                    return "\n".join(lines), True
                                lines.append(match)
                                if len(lines) >= grant.max_results:
                                    return "\n".join(lines), True
                    if (
                        len(lines) >= grant.max_results
                        or len(manifest) >= grant.max_results
                    ):
                        return "\n".join(lines), True
            if request.operation == "list_directory":
                break
        return "\n".join(lines), False
