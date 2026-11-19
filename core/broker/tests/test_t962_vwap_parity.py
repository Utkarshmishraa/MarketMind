"""T-962: The server's chart session VWAP is the one formula (shared/contracts/indicators.py session_vwap: typical price x
volume, cumulative, reset at each IST session date, empty while the session volume is 0). The server cannot import the
Orchestrator; since T-958 both read shared/contracts/indicators.py session_vwap, and the chart's adapter
wilder_indicators.session_vwap is still held to the shared fixture the owner produced
(core/tests/fixtures/vwap_parity.json, SIMULATED candles over two sessions)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services.wilder_indicators import session_vwap  # noqa: E402  (T-958: the chart reads the shared VWAP through it)

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "vwap_parity.json").read_text(encoding="utf-8"))


def test_chart_session_vwap_matches_the_owner_and_resets_per_session():
    got = session_vwap(FIXTURE["candles"])
    assert len(got) == len(FIXTURE["expected"])
    for i, exp in enumerate(FIXTURE["expected"]):
        if exp is None:
            assert math.isnan(got[i]), f"bar {i}: session volume is 0, nothing to draw"
        else:
            assert abs(got[i] - exp) < 1e-6, f"bar {i}: {got[i]} != owner {exp}"
