"""Local agent loop, propose-only (spec section 29).

task -> route -> targeted retrieval -> local model proposes exact edits -> deterministic checks
(edits apply exactly once, syntax, optional objective validator) -> bounded repair -> reviewable
diff. It never writes to the repository and never executes project code itself; an optional
`check` callback (supplied by trusted code) is the only place execution may happen.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field

from aiad.context.repository import IndexFailure, RepositoryIndex
from aiad.core.chat import decide_model
from aiad.core.local_run import RunReport
from aiad.core.patching import (
    PatchProposal,
    apply_edits,
    check_syntax,
    parse_proposal,
    sha256,
    unified_diff,
)
from aiad.core.router import PrivacyMode, Risk, RouteDecision, TaskProfile
from aiad.core.staging import think_options, thinking_available
from aiad.core.trials import run_trial
from aiad.hardware.detector import HardwareSnapshot, snapshot
from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover

CATEGORY = "simple-bugfix"
FAILURE_CHARS = 1000      # how much failing test output the model is shown
SHOWN_FULL_MAX = 3500     # files up to this size are re-shown whole after a change
DEFAULT_FAST_ATTEMPTS = 2
DEFAULT_THINK_ATTEMPTS = 2
_STOP = frozenset(
    ["the", "and", "for", "with", "that", "this", "from", "when", "what", "does", "not", "are", "but",
     "into", "have", "has", "was", "were", "should", "would", "could", "fix", "make", "bug", "issue",
     "error", "wrong", "return", "returns", "function", "method", "code", "file", "test", "tests",
     "failing", "fails", "fail", "please", "update", "change", "add", "remove", "sure"]
)
Check = Callable[[dict[str, str]], list[str]]


class Context(BaseModel):
    sources: dict[str, str] = Field(default_factory=dict)  # full current text, used to apply edits
    shown: dict[str, str] = Field(default_factory=dict)    # what the model is shown (may be a window)
    hashes: dict[str, str] = Field(default_factory=dict)   # sha256 of each full source
    notes: list[str] = Field(default_factory=list)


class ProposeResult(BaseModel):
    passed: bool
    route: RouteDecision
    diff: str = ""
    explanation: str = ""
    files: list[str] = Field(default_factory=list)
    source_hashes: dict[str, str] = Field(default_factory=dict)
    new_sources: dict[str, str] = Field(default_factory=dict)  # changed files only; stays server-side
    attempts: list[RunReport] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    escalation_note: str | None = None


def keywords(task: str, limit: int = 8) -> list[str]:
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", task)
    seen: dict[str, None] = {}
    for w in words:
        if w.lower() not in _STOP:
            seen.setdefault(w, None)
    # Identifier-looking words (snake_case, camelCase) are the most specific; try them first.
    ranked = sorted(seen, key=lambda w: (0 if ("_" in w or w != w.lower()) else 1))
    return ranked[:limit]


def gather(
    index: RepositoryIndex,
    project_id: str,
    task: str,
    *,
    max_chars: int = 7000,
    max_files: int = 4,
    window_lines: int = 30,
) -> Context:
    ctx = Context()
    hits: dict[str, set[str]] = {}
    first_line: dict[str, int] = {}
    for kw in keywords(task):
        try:
            found = index.search(project_id, kw, limit=5)
        except (ValueError, IndexFailure):
            continue
        for s in found:
            hits.setdefault(s.path, set()).add(kw.lower())
            first_line.setdefault(s.path, s.start_line)
    if not hits:
        ctx.notes.append("no files matched the task keywords; more precise retrieval is needed")
        return ctx
    ranked = sorted(hits, key=lambda p: (-len(hits[p]), p))[:max_files]
    per_file = max(800, max_chars // len(ranked))
    for path in ranked:
        full = index.snippet(project_id, path)
        ctx.sources[path] = full.content
        ctx.hashes[path] = sha256(full.content)
        if len(full.content) <= per_file:
            ctx.shown[path] = full.content
            continue
        lines = full.content.splitlines(keepends=True)
        centre = first_line.get(path, 1)
        lo, hi = max(0, centre - 1 - window_lines), min(len(lines), centre + window_lines)
        window = "".join(lines[lo:hi])[:per_file]
        ctx.shown[path] = f"(lines {lo + 1}-{hi} of {len(lines)})\n{window}"
        ctx.notes.append(f"{path} is large; the model sees lines {lo + 1}-{hi} only")
    return ctx


def _trim_failure(text: str) -> str:
    """Keep the useful tail of a test failure; drop our own prefix line."""
    if text.startswith("the fixture tests"):
        text = text.split("\n", 1)[1] if "\n" in text else text
    return text.strip()[-FAILURE_CHARS:]


def build_prompt(
    task: str,
    shown: dict[str, str],
    *,
    failure: str | None = None,
    patched: bool = False,
    note: str | None = None,
) -> str:
    """Prompt with what a developer would see: the code as it stands and the failing output."""
    files = "\n".join(f"### {p}\n```\n{t}\n```" for p, t in shown.items())
    parts = [f"You are fixing a problem in a code repository.\n\nTask: {task}\n\n"]
    if patched:
        parts.append(
            "Your previous change has ALREADY been applied to the files below, and the problem is "
            "not fully fixed yet. Make further edits on top of the files exactly as shown; do not "
            "repeat edits that are already there.\n\n"
        )
    parts.append(f"Files (exact current contents):\n{files}\n\n")
    if failure:
        label = "Test output after your change" if patched else "Current test output (the tests fail)"
        parts.append(f"{label}:\n```\n{failure}\n```\n\n")
    if note:
        parts.append(f"{note}\n\n")
    parts.append(
        "Reply with ONE JSON object only, in this shape:\n"
        '{"explanation": "<one sentence>", "edits": [{"path": "<one of the files above>", '
        '"old": "<exact text to replace>", "new": "<replacement text>"}]}\n\n'
        "Rules:\n"
        '- "old" must be copied exactly from the file, including indentation, and must appear exactly once.\n'
        '- "new" must be different from "old": every edit must actually change the code.\n'
        "- Make the smallest change that fixes the task. Do not edit test files unless the task says so.\n"
        "- Only use the file paths listed above.\n"
    )
    return "".join(parts)


def propose_patch(
    task: str,
    index: RepositoryIndex,
    project_id: str,
    conn: sqlite3.Connection,
    *,
    check: Check | None = None,
    model: str | None = None,
    category: str = CATEGORY,
    risk: Risk = Risk.LOW,
    privacy: PrivacyMode = PrivacyMode.ASK_BEFORE_CLOUD,
    max_attempts: int = 3,
    think_attempts: int = 0,
    on_stage: Callable[[str], None] | None = None,
    max_tokens: int = 900,
    endpoint: str = DEFAULT_ENDPOINT,
    transport: httpx.BaseTransport | None = None,
    snap: HardwareSnapshot | None = None,
    **run_kw,
) -> ProposeResult:
    snap = snap or snapshot()
    models = build_registry(discover(
        endpoint, transport=transport, include_gguf=should_probe_gguf(snap),
        max_model_weight_bytes=max_model_weight_for_gguf_probe(snap),
        preferred_tags=(model,) if model else (),
    ))
    profile = TaskProfile(category=category, risk=risk, privacy_mode=privacy,
                          validation_available=check is not None)
    decision = decide_model(model, profile, models, snap, conn)
    if decision.action != "run_local" or decision.model_id is None:
        return ProposeResult(
            passed=False, route=decision, errors=[decision.reason],
            escalation_note="Not run locally; see the routing reason.",
        )

    ctx = gather(index, project_id, task)
    if not ctx.sources:
        return ProposeResult(
            passed=False, route=decision, notes=ctx.notes,
            errors=["no relevant files were retrieved"],
            escalation_note="CONTEXT_FAILURE: retrieval found nothing; refine the task or search terms.",
        )

    original = ctx.sources
    working = dict(original)  # the files as they stand after any change already tried
    shown = dict(ctx.shown)
    state: dict[str, Any] = {"patched": False, "failure": None, "note": None}
    # Show the failing output up front, like a developer would see it.
    baseline = check(original) if check is not None else []
    base_prompt = build_prompt(task, shown, failure=_trim_failure(baseline[0]) if baseline else None)
    final: dict[str, Any] = {}

    def validate(text: str) -> list[str]:
        nonlocal working, shown
        proposal, errs = parse_proposal(text)
        if proposal is None:
            state["note"] = "Your last reply was not a valid proposal: " + "; ".join(errs)
            return errs
        new, errs = apply_edits(working, proposal)
        if errs:
            state["note"] = "Your last reply could not be applied: " + "; ".join(errs[:3])
            return errs
        changed = {p for p in new if new[p] != original[p]}
        syntax = check_syntax(new, changed)
        if syntax:
            state["note"] = "Your last change was not valid Python: " + "; ".join(syntax[:3])
            return syntax
        failures = check(new) if check is not None else []
        if not failures:
            final["sources"], final["proposal"] = new, proposal
            return []
        # It applied cleanly but the checks still fail: continue from the patched code, so the
        # next attempt sees its own change and the new failure instead of starting over.
        working = new
        shown_after, shown_errs = apply_edits(shown, proposal)
        shown = shown_after if not shown_errs else {
            p: (new[p] if p in changed and len(new[p]) <= SHOWN_FULL_MAX else shown[p]) for p in shown
        }
        state.update(patched=True, failure=_trim_failure(failures[0]), note=None)
        return failures

    def repair(errors: list[str]) -> str:
        if state["patched"]:
            return build_prompt(
                task, shown, failure=state["failure"], patched=True, note=state["note"]
            )
        return (
            base_prompt + "\n\nYour previous answer failed validation with these errors:\n- "
            + "\n- ".join(errors[:12]) + "\n\nReturn the complete corrected JSON object only."
        )

    # Fast attempts first; if they fail, retry with deeper reasoning on the same local model, but
    # only when the planner confirms the larger context fits (otherwise say so and skip it).
    think_ok = False
    if think_attempts > 0:
        think_ok, why = thinking_available(models, decision.model_id, snap)
        if not think_ok:
            ctx.notes.append(f"Deeper reasoning was not available: {why}")

    def options(attempt_no: int) -> dict[str, Any]:
        if not think_ok or attempt_no <= max_attempts:
            return {}
        if attempt_no == max_attempts + 1 and on_stage is not None:
            on_stage("thinking")  # announced only when a deeper-reasoning attempt really starts
        return think_options(len(base_prompt))

    outcome = run_trial(
        conn, base_prompt, validate, category=category, attempt_options=options,
        validator_name="patch-applies-and-checks",
        max_attempts=max_attempts + (think_attempts if think_ok else 0), max_tokens=max_tokens,
        timeout=300.0, model=decision.model_id, json_mode=True, endpoint=endpoint,
        transport=transport, snap=snap, repair_builder=repair, **run_kw,
    )
    if not outcome.passed or "sources" not in final:
        return ProposeResult(
            passed=False, route=decision, attempts=outcome.attempts, notes=ctx.notes,
            errors=outcome.final_errors, escalation_note=outcome.escalation_note,
        )
    new_sources = final["sources"]
    proposal = final["proposal"]
    assert isinstance(new_sources, dict) and isinstance(proposal, PatchProposal)
    changed = sorted(p for p in new_sources if new_sources[p] != original[p])
    return ProposeResult(
        passed=True, route=decision, diff=unified_diff(original, new_sources),
        explanation=proposal.explanation, files=changed,
        source_hashes={p: ctx.hashes[p] for p in changed},
        new_sources={p: new_sources[p] for p in changed},
        attempts=outcome.attempts, notes=ctx.notes,
    )
