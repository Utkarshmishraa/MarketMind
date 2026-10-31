"""T-954: The server's holdings Supertrend is the one formula (shared/contracts/indicators.py supertrend since T-958, the Orchestrator's former supertrend_series,
T-875). The server cannot import the Orchestrator, so wilder_indicators.supertrend is held to the shared fixture whose
expected values the server produced (core/tests/fixtures/supertrend_parity.json, SIMULATED candles)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import holding_analysis_service as holding  # noqa: E402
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


def test_holdings_supertrend_is_the_server_formula_at_its_documented_10_3():
    """The old holdings copy never reset a band after the close crossed it, so its line and flips drifted from the
    server's (it fails this test on the 10,3 random walk)."""
    case = next(c for c in CASES if c["name"] == "random_walk_10_3")
    trend, line = holding._supertrend(np.array(case["high"]), np.array(case["low"]), np.array(case["close"]))
    _assert_matches(case, line, trend)


def test_holdings_supertrend_flip_signals_follow_the_server_directions():
    case = next(c for c in CASES if c["name"] == "random_walk_10_3")
    trend, _ = holding._supertrend(np.array(case["high"]), np.array(case["low"]), np.array(case["close"]))
    dates = [f"2026-01-{i:03d}" for i in range(len(case["close"]))]
    signals = holding._sig_supertrend(dates, np.array(case["close"]), trend)
    exp = case["expected"]
    want = [("BUY" if b[1] == 1 else "SELL", dates[i + 1]) for i, (a, b) in enumerate(zip(exp, exp[1:]))
            if a and b and a[1] != b[1]]
    assert [(s["signal"], s["date"]) for s in signals] == want and want
