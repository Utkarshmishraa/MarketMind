"""Engineering review 23 Oct 2026 P3: one card's exception never aborts the 1-minute ideas pass.

Live 23 Oct 13:27-14:06 IST: a re-accepted 09:30 NIFTY INDEX_PLAN card raised ValueError in the inbox and every fast pass
ended there, so no other symbol's staged idea was saved for 39 minutes. Now the failing card is counted in
``state.card_errors``, logged once, does nothing (nothing saved or approvable) and the pass goes on.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import timezone

import pytest

from orchestrator.ideas.service import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def _service(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=6, watch=3, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {1, 2, 3}                                    # S000..S002 trade through the prior-day high
    kite.prices = {n: 101.5 for n in names[:3]}
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    return service, kite, names


def _plan_accept_raises(service, monkeypatch, calls):
    original = service.store.inbox.accept

    def accept(*args, **kwargs):
        if kwargs.get("category") == "INDEX_PLAN":
            calls.append(kwargs.get("event_id"))
            raise ValueError("inbox event INDEX_PLAN:NIFTY already exists with different content")
        return original(*args, **kwargs)
    monkeypatch.setattr(service.store.inbox, "accept", accept)


def test_a_failing_nifty_plan_card_does_not_stop_the_other_symbols_ideas(tmp_path, monkeypatch, caplog):
    # the healthy run: which symbols' ideas one pass commits
    control, _, _ = _service(tmp_path / "control", monkeypatch)
    asyncio.run(control.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    expected = {i["symbol"] for i in control.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")} - {"NIFTY"}
    assert expected, "the fixture must produce stock ideas"

    service, _, _ = _service(tmp_path / "failing", monkeypatch)
    calls: list = []
    _plan_accept_raises(service, monkeypatch, calls)
    caplog.set_level(logging.WARNING, logger="orchestrator.ideas.service")
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))   # old code: ValueError ends the pass
    assert calls, "the NIFTY plan was attempted"
    stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
    assert {i["symbol"] for i in stored} - {"NIFTY"} == expected               # every other card committed, same pass
    assert set(service.state["card_errors"]) == {"NIFTY 50"}
    assert "index_plan: ValueError" in service.state["card_errors"]["NIFTY 50"]
    assert service.state["card_errors_total"] == 1
    # fail closed: the failed card left nothing in the inbox (nothing to approve)
    assert service.store.inbox.get(f"INDEX_PLAN:NIFTY:{SESSION}") is None

    # the next pass fails the same way: counted again, logged only once
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    assert service.state["card_errors_total"] == 2 and set(service.state["card_errors"]) == {"NIFTY 50"}
    logged = [r for r in caplog.records if r.getMessage().startswith("idea_card_failed")]
    assert len(logged) == 1 and "symbol=NIFTY 50 stage=index_plan" in logged[0].getMessage()


def test_a_symbol_whose_commit_raises_is_dropped_alone(tmp_path, monkeypatch):
    service, _, names = _service(tmp_path, monkeypatch)
    original = service._commit

    async def commit(fresh_slow, fresh_staged, now, params, sectors, extra):
        if any(i.symbol == names[1] for i in fresh_staged):
            raise RuntimeError("disk I/O error")
        return await original(fresh_slow, fresh_staged, now, params, sectors, extra)
    monkeypatch.setattr(service, "_commit", commit)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    symbols = {i["symbol"] for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")}
    assert names[1] not in symbols and {names[0], names[2]} <= symbols
    assert "commit: RuntimeError" in service.state["card_errors"][names[1]]
    # a pass without failures clears this pass's card errors
    monkeypatch.setattr(service, "_commit", original)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    assert service.state["card_errors"] == {}


def test_code_review_4_a_failure_of_every_card_is_the_pass_failing_and_reports_degraded(tmp_path, monkeypatch):
    """Code review 23 Oct #4: when every per-symbol retry fails (a bug in the budget rule, a store error), the pass used
    to return normally, so P4 reset its failure count and never said DEGRADED while nothing was saved."""
    service, _, _ = _service(tmp_path, monkeypatch)

    async def commit(*_args, **_kwargs):
        raise RuntimeError("budget rule bug")
    monkeypatch.setattr(service, "_commit", commit)
    at = at_ist(SESSION, "11:00").astimezone(UTC)
    monkeypatch.setattr(service, "clock", lambda: at)
    for _ in range(service.tuning.degraded_after):
        with pytest.raises(RuntimeError, match="budget rule bug"):
            asyncio.run(service._run_fast())
    degraded = service.fast_pass_degraded(at)
    assert degraded is not None and degraded["consecutive_failures"] == service.tuning.degraded_after


def test_code_review_4_a_database_error_is_raised_without_a_retry_per_symbol(tmp_path, monkeypatch):
    service, _, _ = _service(tmp_path, monkeypatch)
    calls = []

    async def commit(*_args, **_kwargs):
        calls.append(1)
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(service, "_commit", commit)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert len(calls) == 1                                       # the batch only: no N extra transactions
