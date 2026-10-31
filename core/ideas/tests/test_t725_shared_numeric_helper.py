"""T-725: identical finite-number parsers must stay one shared Orchestrator helper."""

from __future__ import annotations

import math

import pytest

from ideas import capital_snapshot, exposure, guardrails, reward_risk
from shared.contracts import daily_budget, stop_check
from ideas.ideas import liquidity
from shared.contracts.numeric import finite_number


@pytest.mark.parametrize("module", [
    capital_snapshot, daily_budget, exposure, guardrails, reward_risk, stop_check, liquidity,
])
def test_risk_and_reporting_modules_share_the_same_number_parser(module) -> None:
    assert module._num is finite_number


@pytest.mark.parametrize("value", [True, False, None, "12.5", math.nan, math.inf, -math.inf])
def test_finite_number_rejects_non_numeric_and_non_finite_inputs(value) -> None:
    assert finite_number(value) is None


@pytest.mark.parametrize("value,expected", [(0, 0.0), (-3, -3.0), (1.25, 1.25)])
def test_finite_number_converts_finite_numbers(value, expected) -> None:
    assert finite_number(value) == expected
