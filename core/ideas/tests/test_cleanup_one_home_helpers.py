"""Cleanup 17 Nov 2026 (owner 16 Nov: one role per module, no duplicate logic): the number, env and time parsers that
were copied into many modules have one home each (shared.contracts.numeric, ideas.clock), the copies are gone, and the
shared versions keep the copies' exact answers."""
from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from ideas import (alert_review, clock, day_review, market_status, nifty_context_source, ops_board, outcome_records,
                   paper_ledger, performance, research_loop, session_outcomes, storage_view, system_status)
from ideas.alerts import facts
from ideas.ideas import early_exit, journal, level_check, levels
from shared.contracts import numeric
from trades import at_open, delivery, expiry_settlement, fills_basis, gift_read, personal_rules


@pytest.mark.parametrize("module", [alert_review, level_check, outcome_records, paper_ledger, performance,
                                    research_loop, session_outcomes, facts, at_open, gift_read, delivery,
                                    expiry_settlement, day_review, journal, early_exit, levels, fills_basis,
                                    personal_rules])
def test_no_module_keeps_its_own_number_parser(module) -> None:
    assert not hasattr(module, "_num")


@pytest.mark.parametrize("module", [nifty_context_source, ops_board, system_status])
def test_no_module_keeps_its_own_env_float(module) -> None:
    assert not hasattr(module, "_env_float") and module.env_float is numeric.env_float


def test_the_time_parsers_have_one_home() -> None:
    for module in (market_status, storage_view, system_status):
        assert module.parse_iso_utc is clock.parse_iso_utc and not hasattr(module, "_parse")
    for module in (outcome_records, paper_ledger, session_outcomes):
        assert not hasattr(module, "_at")


@pytest.mark.parametrize("value,expected", [("12.5", 12.5), (3, 3.0), (True, 1.0), (None, None), ("x", None),
                                            (math.nan, None), (math.inf, None), ("-inf", None)])
def test_to_float_is_the_old_copies_answer(value, expected) -> None:
    assert numeric.to_float(value) == expected


@pytest.mark.parametrize("value,expected", [("12.5", 12.5), (True, None), (False, None), ("", None), (None, None)])
def test_parse_number_never_reads_a_bool(value, expected) -> None:
    assert numeric.parse_number(value) == expected


# The answers of the two former copies (backtest.core.engine.nice_step: the fallback strike step from spot;
# collector.validation.nice_step: a variant's step from a share of the entry), whose bodies were identical (AST hash
# checked when they were merged): the step is the first of 1, 2, 2.5, 5, 10 x 10^k with value <= step x 1.25.
@pytest.mark.parametrize("value,expected", [(0, 1.0), (-1, 1.0), (0.06, 0.05), (0.07, 0.1), (1, 1), (12, 10),
                                            (12.5, 10), (13.0, 20), (25, 20), (30, 25), (62.5, 50), (63, 100),
                                            (230.0, 200), (1250, 1000), (1300, 2000)])
def test_nice_step_keeps_the_former_copies_answers(value, expected) -> None:
    assert numeric.nice_step(value) == pytest.approx(expected)


def test_every_former_nice_step_caller_uses_the_one_home() -> None:
    from backtest.core import engine
    from collector import validation
    assert engine.nice_step is numeric.nice_step and validation.nice_step is numeric.nice_step


def test_env_float(monkeypatch) -> None:
    monkeypatch.setenv("CLEANUP_TEST_FLOAT", "2.5")
    assert numeric.env_float("CLEANUP_TEST_FLOAT", 9.0) == 2.5
    for bad in ("x", "-1", "0"):
        monkeypatch.setenv("CLEANUP_TEST_FLOAT", bad)
        assert numeric.env_float("CLEANUP_TEST_FLOAT", 9.0) == 9.0


def test_clock_parsers() -> None:
    assert clock.parse_iso_utc("2026-11-16T10:00:00") == datetime(2026, 11, 16, 10, tzinfo=timezone.utc)
    assert clock.parse_iso_utc("") is None and clock.parse_iso_utc("nope") is None
    assert clock.parse_aware("2026-11-16T10:00:00") is None
    assert clock.parse_aware("2026-11-16T10:00:00Z") == datetime(2026, 11, 16, 10, tzinfo=timezone.utc)
    assert clock.parse_time(datetime(2026, 11, 16, 10)) == datetime(2026, 11, 16, 10, tzinfo=timezone.utc)
    assert clock.hhmm_of("2026-11-16T04:00:00+00:00") == "09:30" and clock.hhmm_of(None) is None
