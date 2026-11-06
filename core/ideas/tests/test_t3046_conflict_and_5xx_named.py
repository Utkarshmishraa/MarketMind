"""T-3046 (live 6 Nov 2026): "idea_history_conflict idea_id=... stored_events=1 pass_events=1" for 16 ideas and "5 HTTP
5xx answer(s) in the window": neither said what differed or which route failed, so neither could be followed up. The
warning now names the idea and the part that disagreed, once per disagreement; the board's cause names the failing
routes. SIMULATED ideas and requests, fixed clock via ``at``. Each test fails on the old code."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from ideas.operations import Operations
from ideas.ideas.store import IdeaStore
from ideas.system_status import http_errors_source
from ideas.tests.test_t2014_side_cap_and_direction import _config, _save, store  # noqa: F401
from ideas.tests.test_t2399_levels_identity import CARD, REVISED, _eternal
from ideas.storage import Repository


def conflicts(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("idea_history_conflict ")]


def test_the_warning_names_the_idea_and_the_part_once_per_disagreement(store, monkeypatch, caplog):  # noqa: F811
    _config(monkeypatch)
    first = _eternal(CARD)
    _save(store, first, when="09:41")
    with caplog.at_level(logging.WARNING, logger="ideas.ideas.store"):
        _save(store, _eternal(REVISED), when="09:46")
    said = conflicts(caplog)
    assert len(said) == 1
    assert f"idea_id={first.idea_id}" in said[0] and f"symbol={first.symbol}" in said[0]
    assert "part=levels" in said[0] and "stored=(14.75, 11.95" in said[0] and "pass=(9.0, 7.2" in said[0]
    assert "stored_stages=IDEA@" in said[0] and "pass_stages=IDEA@" in said[0]
    assert first.idea_id in store.last_save["conflicts"]


def test_the_same_disagreement_warns_once_and_is_still_counted(store, monkeypatch, caplog):  # noqa: F811
    _config(monkeypatch)
    prior = {"status": "ACTIVE", "event_ids": ["a"], "notice_ids": set(), "events": [("a", "NEW_IDEA", "t0")],
             "levels": {}}
    idea = _eternal(CARD)
    with caplog.at_level(logging.WARNING, logger="ideas.ideas.store"):
        store._log_conflict(idea, prior, ["b"])
        store._log_conflict(idea, prior, ["b"])
        store._log_conflict(idea, prior, ["c"])       # another disagreement of the same idea is new
    said = conflicts(caplog)
    assert len(said) == 2 and "part=events stored=a pass=b" in said[0] and "stored=a pass=c" in said[1]


def test_the_check_and_its_reason_are_one_rule():
    prior = {"status": "ACTIVE", "event_ids": ["n", "a"], "notice_ids": {"n"}, "levels": {"a": (1.0, 0.5, (2.0,))}}
    assert IdeaStore.history_disagreement(prior, ["a", "b"], frozenset(), {"a": (1.0, 0.5, (2.0,))}) is None
    assert IdeaStore.history_check(prior, ["a", "b"], frozenset(), {"a": (1.0, 0.5, (2.0,))}) == "OK"
    assert IdeaStore.history_disagreement(prior, ["z"]) == ("events", "a", "z")
    assert IdeaStore.history_check(prior, ["z"]) == "CONFLICT"
    assert IdeaStore.history_check(prior, ["a"], frozenset(), {"a": (1.1, 0.5, (2.0,))}) == "CONFLICT"
    assert IdeaStore.history_check({**prior, "event_ids": ["n", "a", "b"]}, ["a"]) == "BEHIND"


def _request(i: int, service: str, route: str, status: int, at: datetime, **more) -> dict:
    return {"event_id": f"r{i}", "service": service, "event": "http_request", "timestamp": at.isoformat(),
            "data": {"status": status, "duration_ms": 5.0, "route": route, "path": route, "streaming": False, **more}}


def test_the_operations_summary_counts_failed_routes_faults_only(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    at = datetime.now(timezone.utc) - timedelta(minutes=5)
    for i, (route, status, more) in enumerate((("/api/ideas/list", 500, {}), ("/api/ideas/list", 502, {}),
                                               ("/api/ideas/desk", 500, {}), ("/quotes", 503, {"unavailable": "kite-login"}),
                                               ("/api/ideas/ok", 200, {}))):
        ops.accept(_request(i, "ORCHESTRATOR", route, status, at, **more))
    ops.writer.flush()
    m = ops.summary()["request_metrics"]["ORCHESTRATOR"]
    assert m["failed_routes"] == {"/api/ideas/list": 2, "/api/ideas/desk": 1}   # old: no routes; login answers apart


def test_the_cause_names_the_failing_routes_worst_first():
    now = lambda: datetime(2026, 11, 6, tzinfo=timezone.utc)   # noqa: E731
    summary = {"window": "last hour", "request_metrics": {
        "ORCHESTRATOR": {"requests": 100.0, "errors": 5, "failed_routes": {"/a": 3, "/b": 1}},
        "SERVER": {"requests": 50.0, "errors": 2, "failed_routes": {"/c": 1, "/d": 1}}}}
    out = http_errors_source(lambda: summary, now)()
    assert out["reason"] == "7 HTTP 5xx answer(s) in the window: ideas /a (3), broker /c (1), broker /d (1) and 1 more"
    assert sum(r["errors_5xx"] for r in out["failed_routes"]) == 6 and len(out["failed_routes"]) == 4
    old = {"window": "last hour", "request_metrics": {"SERVER": {"requests": 50.0, "errors": 2}}}
    assert http_errors_source(lambda: old, now)()["reason"] == "2 HTTP 5xx answer(s) in the window"   # no routes known
