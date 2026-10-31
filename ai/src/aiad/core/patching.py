"""Patch proposals: parse, apply in memory, check, diff. Nothing here touches the filesystem.

A proposal is a list of exact-match edits, each with the file it targets. Every `old` string must
occur exactly once in the *current* text of an allowed file, which doubles as a source
precondition: an edit written against stale or imagined code cannot apply.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
from collections.abc import Mapping

from pydantic import BaseModel, Field, ValidationError

MAX_EDITS = 20
MAX_EDIT_CHARS = 20000


class Edit(BaseModel):
    path: str = Field(min_length=1, max_length=512)
    old: str = Field(min_length=1, max_length=MAX_EDIT_CHARS)
    new: str = Field(max_length=MAX_EDIT_CHARS)


class PatchProposal(BaseModel):
    explanation: str = Field(default="", max_length=2000)
    edits: list[Edit] = Field(min_length=1, max_length=MAX_EDITS)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_proposal(text: str) -> tuple[PatchProposal | None, list[str]]:
    body = text.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1] if "\n" in body else body
        body = body.rsplit("```", 1)[0].strip()
    try:
        data = json.loads(body)
    except ValueError:
        return None, ["output is not valid JSON"]
    if not isinstance(data, dict):
        return None, ["top level must be a JSON object with an 'edits' list"]
    try:
        return PatchProposal.model_validate(data), []
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(p) for p in first["loc"])
        return None, [f"invalid proposal at {loc}: {first['msg']}"]


def _uses_crlf(text: str) -> bool:
    """True only for files whose every line ending is CRLF; mixed files are matched exactly."""
    return "\r\n" in text and "\n" not in text.replace("\r\n", "")


def _to_style(value: str, crlf: bool) -> str:
    """Models answer with LF. Convert their text to the file's own line-ending style."""
    unified = value.replace("\r\n", "\n")
    return unified.replace("\n", "\r\n") if crlf else unified


def apply_edits(
    sources: Mapping[str, str], proposal: PatchProposal
) -> tuple[dict[str, str], list[str]]:
    """Apply edits sequentially to copies of `sources`. Returns (new_sources, errors)."""
    current = dict(sources)
    errors: list[str] = []
    for i, edit in enumerate(proposal.edits, 1):
        if edit.path not in current:
            errors.append(
                f"edit {i}: path {edit.path!r} is not one of the provided files "
                f"({', '.join(sorted(sources))})"
            )
            continue
        text = current[edit.path]
        crlf = _uses_crlf(text)
        # LF-only files keep exact matching: only normalize when the file is consistently CRLF.
        old = _to_style(edit.old, True) if crlf else edit.old
        new = _to_style(edit.new, True) if crlf else edit.new
        count = text.count(old)
        if count == 0:
            errors.append(f"edit {i}: 'old' text was not found in {edit.path} (it must match exactly)")
        elif count > 1:
            errors.append(
                f"edit {i}: 'old' text matches {count} places in {edit.path}; include more "
                "surrounding lines so it matches exactly once"
            )
        elif old == new:
            errors.append(f"edit {i}: 'new' is identical to 'old'")
        else:
            current[edit.path] = text.replace(old, new, 1)
    if not errors and current == dict(sources):
        errors.append("the proposal changes nothing")
    return current, errors


def check_syntax(sources: Mapping[str, str], changed: set[str]) -> list[str]:
    errors: list[str] = []
    for path in sorted(changed):
        text = sources[path]
        if path.endswith(".py"):
            try:
                ast.parse(text)
            except SyntaxError as exc:
                errors.append(f"{path}: Python syntax error line {exc.lineno}: {exc.msg}")
        elif path.endswith(".json"):
            try:
                json.loads(text)
            except ValueError as exc:
                errors.append(f"{path}: invalid JSON ({exc.__class__.__name__})")
    return errors


def unified_diff(old: Mapping[str, str], new: Mapping[str, str]) -> str:
    out: list[str] = []
    for path in sorted(new):
        if old.get(path) != new[path]:
            out.extend(
                difflib.unified_diff(
                    old[path].splitlines(keepends=True),
                    new[path].splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                )
            )
    return "".join(out)
