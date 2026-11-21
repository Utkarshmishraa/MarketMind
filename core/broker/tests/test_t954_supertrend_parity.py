"""T-954: The server's Supertrend is the one formula (shared/contracts/indicators.py supertrend since T-958, the Orchestrator's former supertrend_series,
T-875). The server cannot import the Orchestrator, so wilder_indicators.supertrend is held to the shared fixture whose
expected values the server produced (core/tests/fixtures/supertrend_parity.json, SIMULATED candles)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import wilder_indicators as wi  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "supertrend_parity.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def _assert_matches(case, line, direction):
    for i, exp in enumerate(case["expected"]):
        if exp is None:
            assert math.isnan(line[i]) and math.isnan(direction[i]), f"{case['name']} bar {i}: drawn before 2 x period"
            continue
        assert abs(line[i] - exp[0]) < 1e-6, f"{case['name']} bar {i}: line {line[i]} != server {exp[0]}"
        assert int(direction[i]) == exp[1], f"{case['name']} bar {i}: direction {direction[i]} != server {exp[1]}"


def test_wilder_supertrend_reproduces_the_server_on_every_fixture_bar():
    assert len(CASES) >= 4
    for case in CASES:
        line, direction = wi.supertrend(case["high"], case["low"], case["close"], case["period"], case["multiplier"])
        _assert_matches(case, line, direction)
