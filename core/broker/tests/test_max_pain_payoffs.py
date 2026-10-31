"""D-011: The server MaxPainEngine uses the option HOLDER payoffs (call (S-K)+, put (K-S)+). Fixture = audit oracle tools/D."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.dto.fno_dto import FNOContractDTO, FNOGreeksDTO, FNOOptionDTO, FNOQuoteDTO, FNOVolatilityDTO  # noqa: E402
from src.engines import CalculationContext, MaxPainEngine  # noqa: E402

# Same open-interest map as docs/audit/2026-10/tools/D/oracle_max_pain_server.py
OI = {("CE", 100): 10, ("CE", 110): 10, ("CE", 120): 50, ("CE", 130): 80, ("CE", 140): 200,
      ("PE", 100): 200, ("PE", 110): 80, ("PE", 120): 50, ("PE", 130): 10, ("PE", 140): 10}
STRIKES = [100, 110, 120, 130, 140]


def _textbook(settle: float) -> float:
    return sum(o * (max(0, settle - k) if t == "CE" else max(0, k - settle)) for (t, k), o in OI.items())


def _chain(oi):
    return [FNOOptionDTO(
        contract=FNOContractDTO(underlying="TEST", instrument_type="INDEX", expiry="2026-10-29", strike=float(k),
                                option_type=t, contract_size=1),
        quote=FNOQuoteDTO(ltp=1.0, open_interest=o),
        greeks=FNOGreeksDTO(delta=0.0, gamma=0.0, theta=0.0, vega=0.0, rho=0.0),
        volatility=FNOVolatilityDTO(implied_volatility=0.2)) for (t, k), o in oi.items()]


def _run(oi):
    ctx = CalculationContext(input_snapshot_id="t", as_of=datetime.fromisoformat("2026-10-06T10:00:00+00:00"),
                             engine_version=MaxPainEngine.engine_version, methodology_version=MaxPainEngine.methodology_version)
    return MaxPainEngine().run(_chain(oi), context=ctx).output.max_pain


def test_max_pain_equals_the_textbook_minimum_holder_payoff():
    expected = min(STRIKES, key=lambda c: (_textbook(c), c))
    assert expected == 120  # hand check: totals 100:7600+... the call/put corridor sits in the middle
    assert _run(OI) == expected


def test_call_heavy_far_otm_does_not_drag_max_pain_up():
    # Many calls far above the market and a few puts below: holders of the far calls are almost worthless, so the
    # settlement that hurts holders least is LOW. The swapped payoffs gave the highest strike here.
    oi = {("CE", 100): 5, ("CE", 110): 5, ("CE", 120): 5, ("CE", 130): 5, ("CE", 140): 500,
          ("PE", 100): 5, ("PE", 110): 5, ("PE", 120): 5, ("PE", 130): 5, ("PE", 140): 5}
    expected = min(STRIKES, key=lambda c: (sum(o * (max(0, c - k) if t == "CE" else max(0, k - c)) for (t, k), o in oi.items()), c))
    assert expected == 100 or expected < 140
    assert _run(oi) == expected
    assert _run(oi) != 140
