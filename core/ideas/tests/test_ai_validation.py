"""ai advisory validation: bounded, non-blocking, every outcome recorded (SIMULATED decisions only)."""
from __future__ import annotations

import httpx
import pytest

from ideas import ai_validation as av
from ideas.storage import Repository

pytestmark = pytest.mark.timing   # T-1160: the full-queue test asserts submit returns within a wall-clock bound

CFG = {"enabled": True, "url": "http://aiad.test", "token": "test-token"}


def _decision(decision_id: str = "SIMULATED-1", kind: str = "WATCH_CE") -> dict:
    return {"decision_id": decision_id, "instrument": "NIFTY", "decision": kind,
            "data_confidence": "HIGH", "data_conflict": False, "created_at": "2026-10-05T04:00:00+00:00",
            "reasons": ["SIMULATED test decision"], "forecast_id": "f-1", "observations": []}


def _ok(contradictions=(), level="LIVE_FRESH", missing=()) -> dict:
    return {"status": "ok", "data_quality": {"level": level},
            "model_path": [{"model_id": "qwen3:8b", "mode": "fast", "outcome": "passed"}],
            "result": {"summary": "s", "drivers": [], "contradictions": list(contradictions),
                       "missing_information": list(missing)}}


@pytest.fixture()
def repo(tmp_path):
    r = Repository(tmp_path / "orchestrator.sqlite3")
    r.initialize()
    av._recent.clear()
    # The schema cache is per process and keyed by the database path; pytest's retention policy "failed" (pytest.ini,
    # 17 Nov 2026) reuses the same tmp_path name for the next parametrized case once a passed case's folder is gone,
    # so a fresh database must not inherit the previous case's "schema made" mark.
    av._schema_ready.clear()
    return r


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url=CFG["url"], transport=httpx.MockTransport(handler))


def _run(repo, handler, decision=None):
    decision = decision or _decision()
    av._pending += 1
    av._write(repo, {"decision_id": decision["decision_id"], "requested_at": av._now(), "instrument": "NIFTY",
                     "decision": decision["decision"], "status": "PENDING", "request_json": "{}"})
    av._run(repo, decision, av.build_request(decision), CFG, _client(handler))
    return av.list_validations(repo, decision_id=decision["decision_id"])[0]


@pytest.mark.parametrize("result,expected", [
    (_ok(), "SUPPORTED"),
    (_ok(contradictions=["VWAP below"]), "CONTRADICTED"),
    (_ok(level="STALE"), "INCONCLUSIVE"),
    (_ok(missing=["option chain"]), "INCONCLUSIVE"),
])
def test_assessment_is_recorded_with_model(repo, result, expected):
    row = _run(repo, lambda req: httpx.Response(200, json={"job_id": "j", "status": "done", "result": result}))
    assert row["status"] == expected and row["model_used"] == "qwen3:8b"
    assert row["result"]["assessment_rule"] == av.ASSESSMENT_RULE
    assert row["latency_ms"] is not None and row["completed_at"]


def test_t500_queue_wait_is_measured_for_answers_and_failures(repo):
    import time
    for handler in (lambda req: httpx.Response(200, json={"job_id": "j", "status": "done", "result": _ok()}),
                    lambda req: (_ for _ in ()).throw(httpx.ConnectError("down"))):
        decision = _decision(f"SIMULATED-q{id(handler)}")
        av._pending += 1
        av._write(repo, {"decision_id": decision["decision_id"], "requested_at": av._now(), "instrument": "NIFTY",
                         "decision": decision["decision"], "status": "PENDING", "request_json": "{}"})
        av._run(repo, decision, av.build_request(decision), CFG, _client(handler), False, time.monotonic() - 0.4)
        row = av.list_validations(repo, decision_id=decision["decision_id"])[0]
        assert row["result"]["queue_wait_ms"] >= 400, row
        assert row["latency_ms"] is not None and row["latency_ms"] < row["result"]["queue_wait_ms"] + 5000


def test_request_carries_decision_evidence_and_bearer(repo):
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = req.read()
        return httpx.Response(200, json={"job_id": "j", "status": "done", "result": _ok()})
    _run(repo, handler)
    assert seen["auth"] == "Bearer test-token"
    assert b'"task":"explain_decision"' in seen["body"].replace(b" ", b"")
    assert b"forecast_id" not in seen["body"]  # only the curated context fields are sent


@pytest.mark.parametrize("handler,status,code", [
    (lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")), "UNAVAILABLE", "AIAD_UNAVAILABLE"),
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "ERROR", "TIMEOUT"),
    (lambda r: httpx.Response(401, json={}), "ERROR", "AUTH_FAILED"),
    (lambda r: httpx.Response(429, json={}), "ERROR", "RESOURCE_EXHAUSTED"),
    (lambda r: httpx.Response(200, json={"job_id": "j", "status": "failed", "error": "boom"}), "ERROR", "AIAD_ERROR"),
    (lambda r: httpx.Response(200, json={"job_id": "j", "status": "done", "result": {"status": "rejected"}}), "ERROR", "CONTEXT_ERROR"),
    (lambda r: httpx.Response(200, json={"job_id": "j", "status": "done", "result": {"status": "unavailable", "model_path": []}}), "UNAVAILABLE", "MODEL_UNAVAILABLE"),
    (lambda r: httpx.Response(200, json={"job_id": "j", "status": "done", "result": {"status": "unavailable", "model_path": [{"model_id": "qwen3:8b", "failure_type": "schema_invalid"}]}}), "UNAVAILABLE", "INVALID_RESPONSE"),
])
def test_failures_are_visible_not_swallowed(repo, handler, status, code):
    row = _run(repo, handler)
    assert (row["status"], row["error_code"]) == (status, code)
    assert av._pending == 0


def test_submit_is_off_without_token_and_skips_no_trade(repo, monkeypatch):
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)
    assert av.submit(repo, _decision()) is None
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    assert av.submit(repo, _decision(kind="NO_TRADE")) is None
    monkeypatch.setenv("AIAD_VALIDATION", "off")   # T-2122: deleted, so it no longer turns validation off
    assert av.settings()["enabled"] is True


def test_submit_never_raises_and_rate_limits(repo, monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    def down(*_a, **_k):  # ai down
        raise httpx.ConnectError("connection refused")
    monkeypatch.setattr(av, "_call", down)
    assert av.submit(repo, _decision("SIMULATED-a")) == "PENDING"
    assert av.submit(repo, _decision("SIMULATED-b")) is None  # same signal within cooldown
    av._executor.submit(lambda: None).result(timeout=30)       # drain the worker
    row = av.list_validations(repo, decision_id="SIMULATED-a")[0]
    assert row["status"] == "UNAVAILABLE" and row["error_code"] == "AIAD_UNAVAILABLE"
    monkeypatch.setattr(av, "_write", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk")))
    assert av.submit(repo, _decision("SIMULATED-c", "ALERT_PE")) is None  # storage failure is contained


def test_t1160_full_queue_drops_the_oldest_records_it_and_never_blocks(repo, monkeypatch):
    """T-1160: was 'refuse the newest' via a counter over an unbounded SimpleQueue. Now the queue itself is bounded:
    a newer validation drops the OLDEST queued one (RESOURCE_EXHAUSTED row, counted); submit returns at once."""
    import threading
    import time
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    release, busy = threading.Event(), threading.Event()

    def slow(*_a, **_k):                 # ai hangs on the first call
        busy.set()
        release.wait(30)
        raise httpx.ConnectError("down")
    monkeypatch.setattr(av, "_call", slow)
    dropped_before = av._executor.dropped
    try:
        assert av.submit(repo, _decision("SIMULATED-run", "ALERT_CE")) == "PENDING"
        assert busy.wait(10)             # the worker is now stuck inside ai
        ids = [f"SIMULATED-q{i}" for i in range(av.MAX_PENDING + 2)]
        started = time.monotonic()
        for i, decision_id in enumerate(ids):
            d = _decision(decision_id)
            d["forecast_id"] = f"f-{i}"  # distinct signals (no cooldown)
            assert av.submit(repo, d) == "PENDING"
        assert time.monotonic() - started < 5                     # never waited on the stuck worker
        assert av._executor.queued() == av.MAX_PENDING
        assert av._executor.dropped - dropped_before == 2
        for decision_id in ids[:2]:                               # the two oldest were pushed out
            row = av.list_validations(repo, decision_id=decision_id)[0]
            assert row["status"] == "ERROR" and row["error_code"] == "RESOURCE_EXHAUSTED"
        assert av.list_validations(repo, decision_id=ids[-1])[0]["status"] == "PENDING"
    finally:
        av.shutdown()
        release.set()


class _Event:
    def __init__(self, type_):
        from datetime import datetime, timezone
        self.event_id, self.type, self.price = "e1", type_, 15.2
        self.at = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)


IDEA = {"idea_id": "SIMULATED-idea", "kind": "OPTION", "symbol": "HDFCBANK", "side": "BUY", "family": "BREAKOUT",
        "entry": 15.2, "stop": 12.5, "targets": [17.0], "reasons": ["above previous-day high"],
        "contract": {"tradingsymbol": "HDFCBANK26OCT730CE", "option_type": "CE", "strike": 730.0}}


def test_idea_context_is_decision_shaped_single_source_evidence():
    ctx = av.idea_context(IDEA, _Event("ACTIVATED"))
    assert ctx["decision"] == "IDEA_OPTION_CE" and ctx["decision_id"] == "idea:SIMULATED-idea:e1"
    assert ctx["observations"][0]["price"] == 15.2 and ctx["independent_live_sources"] == ["ZERODHA"]
    assert ctx["setup"]["contract"]["option_type"] == "CE"


def test_t500_an_idea_request_allows_its_bar_length_plus_slack_decisions_keep_the_default():
    from ideas.ideas.idea_rows import bar_minutes
    from ideas.ideas.lifecycle import STAGED_FAMILIES
    ctx = av.idea_context(IDEA, _Event("ACTIVATED"))
    bar = 60 * bar_minutes(IDEA["family"], IDEA["kind"])
    assert ctx["bar_seconds"] == bar
    req = av.build_request(ctx)
    assert req["constraints"]["freshness_seconds"] == bar + av.IDEA_FRESHNESS_SLACK_SECONDS
    # the review's case: a staged idea (1-minute bar) judged 145 s after its bar time is inside the limit (180 s)
    staged = av.build_request(av.idea_context({**IDEA, "family": sorted(STAGED_FAMILIES)[0]}, _Event("ACTIVATED")))
    assert staged["constraints"]["freshness_seconds"] == 180 > 145
    decision = av.build_request({"decision_id": "d1", "mode": "LIVE", "decision": "ALERT_CE", "bar_seconds": 60})
    assert "freshness_seconds" not in decision["constraints"]          # decisions keep ai's strict default


def test_single_source_ideas_can_be_supported_but_stale_ones_cannot():
    single = {"status": "ok", "result": {"contradictions": [], "missing_information": []},
              "data_quality": {"level": "DEGRADED", "reasons": ["fewer than two independent live sources"]}}
    assert av.assess(single, idea=True) == ("SUPPORTED", None)
    assert av.assess(single) == ("INCONCLUSIVE", None)  # decisions keep the strict rule
    stale = {**single, "data_quality": {"level": "STALE", "reasons": ["observations[0] is 900 seconds old"]}}
    assert av.assess(stale, idea=True) == ("INCONCLUSIVE", None)


def test_only_triggered_live_ideas_are_sent(repo, monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    monkeypatch.setattr(av, "_call", lambda *a, **k: {"status": "ok", "model_path": [{"model_id": "qwen3:14b"}],
                                                       "data_quality": {"level": "DEGRADED", "reasons": ["fewer than two independent live sources"]},
                                                       "result": {"contradictions": [], "missing_information": []}})
    assert av.submit_idea(repo, IDEA, _Event("WATCHLIST")) is None
    assert av.submit_idea(repo, IDEA, _Event("ACTIVATED")) == "PENDING"
    av._executor.submit(lambda: None).result(timeout=30)
    row = av.list_validations(repo, decision_id="idea:SIMULATED-idea:e1")[0]
    assert row["status"] == "SUPPORTED" and "idea-v1" in row["result"]["assessment_rule"]


# ---- T-193: ai's explicit assessment (T-128) first, core's rule as fallback ----

AIAD_RULE = "aiad-market-v1: SIMULATED test rule"


def _explicit(label, code=None, rule=AIAD_RULE) -> dict:
    return {"label": label, "code": code, "rule": rule, "reasons": ["SIMULATED"], "idea": False, "advisory": True}


def test_explicit_assessment_is_used_and_its_rule_stored(repo):
    # core's own rule would say SUPPORTED; ai's explicit label wins and its rule is recorded.
    result = {**_ok(), "assessment": _explicit("INCONCLUSIVE")}
    assert av.assess_with_rule(result) == ("INCONCLUSIVE", None, AIAD_RULE)
    assert av.assess(result) == ("INCONCLUSIVE", None)
    row = _run(repo, lambda req: httpx.Response(200, json={"job_id": "j", "status": "done", "result": result}))
    assert row["status"] == "INCONCLUSIVE" and row["error_code"] is None
    assert row["result"]["assessment_rule"] == AIAD_RULE
    assert row["result"]["assessment"]["label"] == "INCONCLUSIVE"


def test_explicit_assessment_code_is_kept():
    result = {"status": "error", "model_path": [{"model_id": "m", "failure_type": "timeout"}],
              "assessment": _explicit("UNAVAILABLE", "TIMEOUT")}
    assert av.assess_with_rule(result) == ("UNAVAILABLE", "TIMEOUT", AIAD_RULE)


@pytest.mark.parametrize("assessment", [
    None,
    "SUPPORTED",
    {"label": "BUY", "code": None, "rule": AIAD_RULE},          # not an allowed label
    {"label": "SUPPORTED", "code": None, "rule": ""},           # no rule
    {"label": "SUPPORTED", "code": 5, "rule": AIAD_RULE},       # malformed code
    {"code": None, "rule": AIAD_RULE},                           # no label
])
def test_missing_or_malformed_assessment_falls_back_to_mia_rule(repo, assessment):
    result = _ok(contradictions=["VWAP below"])
    if assessment is not None:
        result["assessment"] = assessment
    assert av.assess_with_rule(result) == ("CONTRADICTED", None, av.ASSESSMENT_RULE)
    assert av.assess_with_rule(result, idea=True) == ("CONTRADICTED", None, av.IDEA_ASSESSMENT_RULE)
    row = _run(repo, lambda req: httpx.Response(200, json={"job_id": "j", "status": "done", "result": result}))
    assert row["status"] == "CONTRADICTED" and row["result"]["assessment_rule"] == av.ASSESSMENT_RULE


def test_t795_the_client_token_can_come_from_a_mounted_file(tmp_path, monkeypatch):
    """T-795: Docker mounts the token read-only; it is read from the file, never from the compose file or image."""
    from ideas import ai_text
    secret = tmp_path / "token"
    secret.write_text("aiad_example_token\n", encoding="utf-8")
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)
    monkeypatch.setenv("AIAD_CLIENT_TOKEN_FILE", str(secret))
    assert ai_text._cfg()[1] == "aiad_example_token"
    monkeypatch.setenv("AIAD_CLIENT_TOKEN_FILE", str(tmp_path / "missing"))
    assert ai_text._cfg()[1] == ""                       # unreadable = not configured (fails closed: AiadUnavailable)
