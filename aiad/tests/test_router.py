import pytest

from aiad.core.router import PrivacyMode, Risk, RouterConfig, TaskProfile, route
from aiad.core.types import FailureType
from aiad.models.registry import ModelDefinition
from aiad.models.trust import TrustLevel, TrustPolicy, assess
from aiad.storage.db import connect, migrate
from aiad.storage.observations import Observation, record
from aiad.storage.reviews import add_review, add_signoff, revoke_signoff
from tests.test_phase2 import snap

GIB = 1024**3
CAT = "documentation"


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def add_runs(conn, n, outcome="pass", digest="d8", category=CAT, validator="v"):
    ids = []
    for _ in range(n):
        ids.append(record(conn, Observation(
            model_id="qwen3:8b", model_digest=digest, task_category=category,
            outcome=outcome, validator=validator,
            failure_type="VALIDATION_FAILURE" if outcome == "fail" else None)))
    return ids


def model(id_="qwen3:8b", digest="d8", size=4.9, resident=False, caps=("text", "coding", "reasoning", "structured-output")):
    return ModelDefinition(id=id_, digest=digest, size_bytes=int(size * GIB), local_verified=True,
                           resident=resident, declared_capabilities=list(caps))


def make_trusted(conn, digest="d8", category=CAT):
    for oid in add_runs(conn, 10, digest=digest, category=category):
        add_review(conn, oid, "Claude", "pass")
    add_signoff(conn, digest, category, "Claude")


# ---- trust ----

def test_unproven_without_evidence(conn):
    a = assess(conn, "d8", CAT)
    assert a.level == TrustLevel.UNPROVEN and "no validated runs" in a.reasons[0]


def test_observed_after_one_validated_run_but_not_trusted(conn):
    add_runs(conn, 1)
    assert assess(conn, "d8", CAT).level == TrustLevel.OBSERVED


def test_unvalidated_and_infra_runs_do_not_count_as_evidence(conn):
    add_runs(conn, 3, outcome="completed", validator=None)
    add_runs(conn, 3, outcome="error")
    a = assess(conn, "d8", CAT)
    assert a.level == TrustLevel.UNPROVEN and a.infra_errors == 3


def test_trusted_requires_reviews_pass_rate_and_signoff(conn):
    ids = add_runs(conn, 10)
    for oid in ids:
        add_review(conn, oid, "Claude", "pass")
    assert assess(conn, "d8", CAT).level == TrustLevel.OBSERVED  # no sign-off yet
    add_signoff(conn, "d8", CAT, "Claude")
    assert assess(conn, "d8", CAT).level == TrustLevel.TRUSTED_FOR_CATEGORY


def test_failures_below_pass_rate_block_trust(conn):
    ids = add_runs(conn, 8) + add_runs(conn, 2, outcome="fail")  # 80% < 90%
    for oid in ids:
        add_review(conn, oid, "Claude", "pass")
    add_signoff(conn, "d8", CAT, "Claude")
    a = assess(conn, "d8", CAT)
    assert a.level == TrustLevel.OBSERVED and "pass rate" in a.reasons[0]


def test_trust_is_per_category_and_per_model_identity(conn):
    make_trusted(conn)
    assert assess(conn, "d8", "architecture").level == TrustLevel.UNPROVEN
    assert assess(conn, "different-digest", CAT).level == TrustLevel.UNPROVEN  # changed model re-earns


def test_signoff_can_be_revoked(conn):
    make_trusted(conn)
    assert revoke_signoff(conn, "d8", CAT) == 1
    assert assess(conn, "d8", CAT).level == TrustLevel.OBSERVED


def test_local_model_cannot_review_or_sign_itself(conn):
    oid = add_runs(conn, 1)[0]
    for who in ("Qwen", "local", "model"):
        with pytest.raises(ValueError):
            add_review(conn, oid, who, "pass")
        with pytest.raises(ValueError):
            add_signoff(conn, "d8", CAT, who)


def test_review_of_unknown_observation_rejected(conn):
    with pytest.raises(ValueError):
        add_review(conn, 999, "Claude", "pass")


def test_policy_thresholds_are_configurable(conn):
    add_runs(conn, 2)
    pol = TrustPolicy(min_reviewed_trials=0, require_signoff=False)
    assert assess(conn, "d8", CAT, pol).level == TrustLevel.TRUSTED_FOR_CATEGORY


# ---- routing ----

def test_proven_low_risk_runs_local_without_review(conn):
    make_trusted(conn)
    d = route(TaskProfile(category=CAT), [model()], snap(6), conn)
    assert d.action == "run_local" and d.provider == "ollama" and d.model_id == "qwen3:8b"
    assert d.review_required is False and d.trust == TrustLevel.TRUSTED_FOR_CATEGORY


def test_unproven_runs_local_as_supervised_trial(conn):
    d = route(TaskProfile(category=CAT), [model()], snap(6), conn)
    assert d.action == "run_local" and d.review_required is True
    assert "supervised trial" in d.reason


def test_trust_never_overrides_review_for_medium_risk_or_missing_validator(conn):
    make_trusted(conn)
    assert route(TaskProfile(category=CAT, risk=Risk.MEDIUM), [model()], snap(6), conn).review_required
    d = route(TaskProfile(category=CAT, validation_available=False), [model()], snap(6), conn)
    assert d.review_required and "no objective validator" in d.reason


def test_security_sensitive_and_high_risk_never_go_local(conn):
    make_trusted(conn)
    for p in (TaskProfile(category=CAT, security_sensitive=True), TaskProfile(category=CAT, risk=Risk.HIGH)):
        d = route(p, [model()], snap(6), conn)
        assert d.action != "run_local" and d.model_id is None


def test_paid_disabled_by_default_blocks_escalation_with_prepare_hint(conn):
    d = route(TaskProfile(category="architecture", security_sensitive=True), [model()], snap(6), conn)
    assert d.action == "blocked" and d.escalation_provider == "claude"
    assert "not enabled" in d.reason and "package" in d.reason


def test_privacy_modes_for_escalation(conn):
    cfg = RouterConfig(paid_enabled={"claude": True, "codex": True})
    base = {"category": "refactor", "risk": Risk.HIGH}
    local = route(TaskProfile(**base, privacy_mode=PrivacyMode.LOCAL_ONLY), [model()], snap(6), conn, cfg)
    ask = route(TaskProfile(**base, privacy_mode=PrivacyMode.ASK_BEFORE_CLOUD), [model()], snap(6), conn, cfg)
    auto = route(TaskProfile(**base, privacy_mode=PrivacyMode.AUTO), [model()], snap(6), conn, cfg)
    assert local.action == "blocked" and "LOCAL_ONLY" in local.reason
    assert ask.action == "escalate" and ask.provider == "codex" and ask.requires_approval
    assert auto.action == "escalate" and not auto.requires_approval


def test_escalates_only_after_bounded_model_failures(conn):
    cfg = RouterConfig(paid_enabled={"claude": True, "codex": True})
    two = TaskProfile(category="refactor", local_attempts=2, previous_failures=[FailureType.VALIDATION_FAILURE] * 2)
    three = TaskProfile(category="refactor", local_attempts=3, previous_failures=[FailureType.VALIDATION_FAILURE] * 3)
    assert route(two, [model()], snap(6), conn, cfg).action == "run_local"
    d = route(three, [model()], snap(6), conn, cfg)
    assert d.action == "escalate" and d.provider == "codex" and "3 bounded local attempts" in d.reason


def test_infrastructure_failures_do_not_trigger_paid_escalation(conn):
    cfg = RouterConfig(paid_enabled={"claude": True, "codex": True})
    infra = [FailureType.RESOURCE_FAILURE, FailureType.ENVIRONMENT_FAILURE, FailureType.CONTEXT_FAILURE]
    d = route(TaskProfile(category="refactor", local_attempts=3, previous_failures=infra), [model()], snap(6), conn, cfg)
    assert d.action == "run_local"
    assert "context reduced" in d.reason and "retrieved context" in d.reason
    assert d.plan.num_ctx in (None, 4096)   # half of the 8192 session context (user, 8 Oct)


def test_picks_highest_trust_then_resident_then_smaller(conn):
    make_trusted(conn, digest="d14")
    big = model("qwen3:14b", "d14", size=9.0)
    small_resident = model("qwen3:8b", "d8", resident=True)
    d = route(TaskProfile(category=CAT), [small_resident, big], snap(12, ram_gb=32), conn)
    assert d.model_id == "qwen3:14b" and d.fallbacks == ["qwen3:8b"]  # earned trust beats residency
    d2 = route(TaskProfile(category="log-analysis"), [big, small_resident], snap(12), conn)
    assert d2.model_id == "qwen3:8b"  # equal trust: resident wins


def test_excludes_cloud_models_and_missing_capabilities(conn):
    cloud = model("qwen3-coder:480b-cloud", "dc")
    cloud.local_verified = False
    no_caps = model("llama3.1:8b", "dl", caps=("text",))
    d = route(TaskProfile(category="test-generation"), [cloud, no_caps], snap(6), conn)
    assert d.action == "blocked" and "required capabilities" in d.reason
    assert d.model_id is None


def test_no_safe_resources_blocks_with_reasons_not_a_blind_load(conn):
    d = route(TaskProfile(category=CAT), [model(size=20.0)], snap(None, ram_gb=16, ram_free_gb=8), conn)
    assert d.action == "blocked" and "can run safely now" in d.reason and "needs ~" in d.reason


def test_cpu_busy_blocks_local(conn):
    d = route(TaskProfile(category=CAT), [model()], snap(6, cpu=95), conn)
    assert d.action == "blocked" and "CPU load" in d.reason


def test_unconfigured_machine_prefers_largest_model_that_fits_its_gpu(conn, monkeypatch):
    monkeypatch.delenv("AIAD_PREFERRED_LOCAL_MODEL", raising=False)
    big, small = model("qwen3:14b", "d14", size=8.6), model("qwen3:8b", "d8", size=4.9)
    assert route(TaskProfile(category="log-analysis"), [small, big], snap(12), conn).model_id == "qwen3:14b"
    assert route(TaskProfile(category="log-analysis"), [small, big], snap(8), conn).model_id == "qwen3:8b"
    resident_small = model("qwen3:8b", "d8r", size=4.9, resident=True)
    assert route(TaskProfile(category="log-analysis"), [resident_small, big], snap(12), conn).model_id == "qwen3:8b"
    monkeypatch.setenv("AIAD_PREFERRED_LOCAL_MODEL", "qwen3:8b")
    assert route(TaskProfile(category="log-analysis"), [small, big], snap(12), conn).model_id == "qwen3:8b"


def test_preferred_family_breaks_ties_but_never_overrides_trust_or_residency(conn):
    qwen = model("qwen3:8b", "dq", size=4.9)
    llama = model("llama3.1:8b", "dl", size=4.6)  # smaller, which would win on size alone
    d = route(TaskProfile(category="log-analysis"), [llama, qwen], snap(12), conn)
    assert d.model_id == "qwen3:8b"  # preference beats the smaller size
    make_trusted(conn, digest="dl", category="log-analysis")
    d2 = route(TaskProfile(category="log-analysis"), [llama, qwen], snap(12), conn)
    assert d2.model_id == "llama3.1:8b"  # earned trust beats preference
    resident_llama = model("llama3.1:8b", "dl2", size=4.6, resident=True)
    d3 = route(TaskProfile(category="architecture", risk=Risk.LOW), [resident_llama, qwen], snap(12), conn)
    assert d3.model_id == "llama3.1:8b"  # residency beats preference
    cfg = RouterConfig(preferred_families=[])
    assert route(TaskProfile(category="documentation"), [llama, qwen], snap(12), conn, cfg).model_id == "llama3.1:8b"


# ---- review counting (Codex review finding: trust must not be inflatable) ----

def test_repeating_a_pass_review_cannot_inflate_the_reviewed_count(conn):
    oid = add_runs(conn, 1)[0]
    for _ in range(25):
        add_review(conn, oid, "Claude", "pass")
    add_signoff(conn, "d8", CAT, "Claude")
    a = assess(conn, "d8", CAT)
    assert a.reviewed == 1 and a.level == TrustLevel.OBSERVED  # one reviewed run, not 25
    assert conn.execute("SELECT COUNT(*) FROM observation_reviews").fetchone()[0] == 1  # replaced, not stacked


def test_same_reviewer_can_change_their_mind_and_the_latest_wins(conn):
    oid = add_runs(conn, 1)[0]
    add_review(conn, oid, "Claude", "pass")
    add_review(conn, oid, "claude", "fail", "found a problem later")  # same reviewer, different case
    a = assess(conn, "d8", CAT, TrustPolicy(min_reviewed_trials=1, require_signoff=False))
    assert (a.reviewed, a.review_passed) == (1, 0) and a.level == TrustLevel.OBSERVED


def test_disagreeing_reviewers_a_fail_wins(conn):
    oid = add_runs(conn, 1)[0]
    add_review(conn, oid, "Claude", "pass")
    add_review(conn, oid, "Codex", "fail")
    a = assess(conn, "d8", CAT)
    assert (a.reviewed, a.review_passed) == (1, 0)


def test_reviews_of_unvalidated_or_errored_runs_do_not_count(conn):
    unvalidated = add_runs(conn, 3, outcome="completed", validator=None)
    errored = add_runs(conn, 3, outcome="error")
    for oid in unvalidated + errored:
        add_review(conn, oid, "Claude", "pass")
    a = assess(conn, "d8", CAT)
    assert a.reviewed == 0 and a.level == TrustLevel.UNPROVEN


def test_trust_still_reached_with_ten_distinct_reviewed_runs(conn):
    ids = add_runs(conn, 10)
    for oid in ids:
        add_review(conn, oid, "Claude", "pass")
        add_review(conn, oid, "Codex", "pass")  # two reviewers agreeing is still one reviewed run
    add_signoff(conn, "d8", CAT, "Claude")
    a = assess(conn, "d8", CAT)
    assert a.reviewed == 10 and a.level == TrustLevel.TRUSTED_FOR_CATEGORY
