"""Apply a previously proposed patch to the repository, only after an explicit user action.

Safety rules (spec 45-46): every target path goes through the same PathScope as the read tools
(no links, traversal, sensitive files or devices); each file's current hash must equal the hash the
proposal was built from, so nothing is overwritten that changed since; all hashes are checked
before any write; writes are atomic per file and rolled back if a later write fails; nothing is
committed or pushed. Content comes from the server-side proposal store, never from a request.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from aiad.core.patching import sha256
from aiad.tools.runner import Denial, PathScope


class ApplyResult(BaseModel):
    ok: bool
    applied: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".aiad-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def apply_proposal(
    root: Path, new_sources: dict[str, str], source_hashes: dict[str, str]
) -> ApplyResult:
    if not new_sources or set(new_sources) != set(source_hashes):
        return ApplyResult(ok=False, errors=["the proposal has no files to apply"])
    try:
        scope = PathScope(root)
    except (Denial, OSError) as exc:
        return ApplyResult(ok=False, errors=[f"repository root is not usable: {exc}"])

    targets: dict[str, Path] = {}
    canonical_targets: set[Path] = set()
    originals: dict[str, str] = {}
    errors: list[str] = []
    for rel in sorted(new_sources):
        try:
            path = scope.resolve(rel)
            if path in canonical_targets:
                raise Denial("DUPLICATE_TARGET")
            canonical_targets.add(path)
            info = path.lstat()
            if not path.is_file() or info.st_nlink > 1:
                raise Denial("NOT_A_PLAIN_FILE")
            current = _read_text(path)
        except Denial as exc:
            errors.append(f"{rel}: refused ({exc})")
            continue
        except (OSError, UnicodeDecodeError):
            errors.append(f"{rel}: could not be read as UTF-8 text")
            continue
        if sha256(current) != source_hashes[rel]:
            errors.append(f"{rel}: changed since the proposal was made; propose again")
            continue
        targets[rel], originals[rel] = path, current
    if errors:
        return ApplyResult(ok=False, errors=errors)  # nothing was written

    written: list[str] = []
    try:
        for rel, path in targets.items():
            _atomic_write(path, new_sources[rel])
            written.append(rel)
    except OSError as exc:
        for rel in written:  # roll back anything already replaced
            try:
                _atomic_write(targets[rel], originals[rel])
            except OSError:
                errors.append(f"{rel}: could not be restored; check it manually")
        errors.append(f"write failed ({exc.__class__.__name__}); changes were rolled back")
        return ApplyResult(ok=False, errors=errors)
    return ApplyResult(ok=True, applied=written)
