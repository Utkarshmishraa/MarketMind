"""Bounded supervised trial loop (AI-018, minimal).

Each attempt is validated objectively; on failure the concrete validator errors are fed back for a
repair attempt, up to `max_attempts`. Every attempt is recorded as an observation (via run_task).
Escalation is only *reported*; this module never calls a cloud provider.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from aiad.core.local_run import RunReport, run_task

Validator = Callable[[str], list[str]]


class TrialOutcome(BaseModel):
    passed: bool
    attempts: list[RunReport]
    final_text: str | None = None
    final_errors: list[str] = []
    escalation_note: str | None = None


def run_trial(
    conn: sqlite3.Connection,
    prompt: str,
    validate: Validator,
    *,
    category: str,
    validator_name: str,
    max_attempts: int = 3,
    max_tokens: int = 2400,
    timeout: float = 600.0,
    repair_suffix: str = "Return the complete corrected output only.",
    on_attempt: Callable[[int, RunReport], None] | None = None,
    repair_builder: Callable[[list[str]], str] | None = None,
    attempt_options: Callable[[int], dict[str, Any]] | None = None,
    cancelled: Callable[[], bool] | None = None,
    **kw,
) -> TrialOutcome:
    attempts: list[RunReport] = []
    errors: list[str] = []
    text: str | None = None
    current = prompt
    for attempt_no in range(1, max_attempts + 1):
        if cancelled is not None and cancelled():
            return TrialOutcome(
                passed=False, attempts=attempts, final_text=text, final_errors=["cancelled"],
                escalation_note="Cancelled by the user; this is not a model result.",
            )
        cache: dict[str, list[str]] = {}

        def check(out: str, cache: dict[str, list[str]] = cache) -> bool:
            cache["errors"] = validate(out)
            return not cache["errors"]

        # Per-attempt overrides (for example deeper reasoning on later attempts).
        call_kw = {"max_tokens": max_tokens, **kw, **(attempt_options(attempt_no) if attempt_options else {})}
        attempt_timeout = call_kw.pop("timeout", timeout)
        report = run_task(
            current, conn, category=category, validator=check, validator_name=validator_name,
            timeout=attempt_timeout, **call_kw,
        )
        attempts.append(report)
        if on_attempt is not None:
            on_attempt(attempt_no, report)
        if report.result is None:  # rejected or infrastructure error: retrying will not fix it
            return TrialOutcome(
                passed=False, attempts=attempts, final_errors=[report.message or report.outcome],
                escalation_note="Infrastructure/resource problem, not a model result; no retry.",
            )
        if report.outcome == "error":  # e.g. truncated output: an identical retry cannot help
            return TrialOutcome(
                passed=False, attempts=attempts, final_text=report.result.content,
                final_errors=[report.message or "error"],
                escalation_note="Not a model result (CONTEXT_FAILURE); split the task or raise the budget.",
            )
        text, errors = report.result.content, cache["errors"]
        if report.outcome == "pass":
            return TrialOutcome(passed=True, attempts=attempts, final_text=text)
        if repair_builder is not None:
            current = repair_builder(errors)  # the caller shows its own updated state
        else:
            current = (
                f"{prompt}\n\nYour previous answer failed validation with these errors:\n- "
                + "\n- ".join(errors[:12])
                + "\n\n" + repair_suffix
            )
    return TrialOutcome(
        passed=False, attempts=attempts, final_text=text, final_errors=errors,
        escalation_note=f"Failed {max_attempts} bounded attempts; prepare a compact escalation package.",
    )
