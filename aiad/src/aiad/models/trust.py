"""Category-specific trust from recorded evidence (spec sections 20-25).

Trust is per (model identity, task category), never a single score. Quality results (pass/fail with
an objective validator) are separate from infrastructure errors, which are excluded. Thresholds are
provisional configuration (docs/ARCHITECTURE_REPORT.md), not measured truths.
"""
from __future__ import annotations

import sqlite3
from enum import StrEnum

from pydantic import BaseModel, Field


class TrustLevel(StrEnum):
    UNPROVEN = "UNPROVEN"
    OBSERVED = "OBSERVED"
    TRUSTED_FOR_CATEGORY = "TRUSTED_FOR_CATEGORY"


class TrustPolicy(BaseModel):
    min_reviewed_trials: int = 10
    min_pass_rate: float = 0.90
    require_signoff: bool = True


class TrustAssessment(BaseModel):
    model_key: str
    category: str
    level: TrustLevel
    eligible: int = 0           # validated pass/fail runs; infrastructure errors excluded
    passed: int = 0
    reviewed: int = 0
    review_passed: int = 0
    infra_errors: int = 0
    signed_off: bool = False
    reasons: list[str] = Field(default_factory=list)

    @property
    def pass_rate(self) -> float | None:
        return self.passed / self.eligible if self.eligible else None


def model_key(digest: str | None, model_id: str) -> str:
    """Identity for trust: the digest when known, so a changed model must be re-earned."""
    return digest or model_id


def assess(
    conn: sqlite3.Connection,
    key: str,
    category: str,
    policy: TrustPolicy | None = None,
) -> TrustAssessment:
    pol = policy or TrustPolicy()
    # Observations match by digest when the key is one, else by model id (older rows).
    where = (
        "(o.model_digest = :k OR (o.model_digest IS NULL AND o.model_id = :k)) "
        "AND o.task_category = :c"
    )
    p = {"k": key, "c": category}
    eligible, passed = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(o.outcome = 'pass'), 0) FROM capability_observations o "
        f"WHERE {where} AND o.validator IS NOT NULL AND o.outcome IN ('pass', 'fail')", p,
    ).fetchone()
    infra = conn.execute(
        f"SELECT COUNT(*) FROM capability_observations o WHERE {where} AND o.outcome = 'error'", p
    ).fetchone()[0]
    # Each validated run counts at most once, however many review rows it has, and reviews of
    # unvalidated or errored runs never count. If reviewers disagree, a "fail" wins (MIN over the
    # per-review pass flag), so repeating a passing review cannot inflate the reviewed count.
    reviewed, review_passed = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(verdict), 0) FROM ("
        "  SELECT o.id AS id, MIN(r.decision = 'pass') AS verdict"
        "  FROM observation_reviews r JOIN capability_observations o ON o.id = r.observation_id"
        f"  WHERE {where} AND o.validator IS NOT NULL AND o.outcome IN ('pass', 'fail')"
        "  GROUP BY o.id)", p,
    ).fetchone()
    signed = conn.execute(
        "SELECT 1 FROM category_signoffs WHERE model_key = ? AND task_category = ? "
        "AND revoked_at IS NULL", (key, category),
    ).fetchone() is not None

    a = TrustAssessment(
        model_key=key, category=category, level=TrustLevel.UNPROVEN, eligible=eligible,
        passed=passed, reviewed=reviewed, review_passed=review_passed, infra_errors=infra,
        signed_off=signed,
    )
    if eligible == 0:
        a.reasons.append("no validated runs recorded for this category")
        return a
    a.level = TrustLevel.OBSERVED
    blockers: list[str] = []
    if reviewed < pol.min_reviewed_trials:
        blockers.append(f"{reviewed}/{pol.min_reviewed_trials} reviewed trials")
    if a.pass_rate is not None and a.pass_rate < pol.min_pass_rate:
        blockers.append(f"automated pass rate {a.pass_rate:.0%} < {pol.min_pass_rate:.0%}")
    if reviewed and review_passed / reviewed < pol.min_pass_rate:
        blockers.append(f"review pass rate {review_passed / reviewed:.0%} < {pol.min_pass_rate:.0%}")
    if pol.require_signoff and not signed:
        blockers.append("no supervisor sign-off")
    if blockers:
        a.reasons.append("not trusted: " + "; ".join(blockers))
        return a
    a.level = TrustLevel.TRUSTED_FOR_CATEGORY
    a.reasons.append("meets provisional gates with supervisor sign-off")
    return a
