"""T-962: Athena's chart session VWAP is the one formula (orchestrator/ideas/series.py session_vwap: typical price x
volume, cumulative, reset at each IST session date, empty while the session volume is 0). Athena cannot import the
Orchestrator, so chart_history_service.session_vwap is held to the shared fixture the owner produced
(mia/tests/fixtures/vwap_parity.json, SIMULATED candles over two sessions)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services.chart_history_service import session_vwap  # noqa: E402

FIXTURE = json.loads((Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "vwap_parity.json").read_text(encoding="utf-8"))


def test_chart_session_vwap_matches_the_owner_and_resets_per_session():
    got = session_vwap(FIXTURE["candles"])
    assert len(got) == len(FIXTURE["expected"])
    for i, exp in enumerate(FIXTURE["expected"]):
        if exp is None:
            assert math.isnan(got[i]), f"bar {i}: session volume is 0, nothing to draw"
        else:
            assert abs(got[i] - exp) < 1e-6, f"bar {i}: {got[i]} != owner {exp}"
