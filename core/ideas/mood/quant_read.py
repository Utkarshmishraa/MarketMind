"""The realised volatility of the mood's volatility part, through the one quant model (backtest.quant.volatility,
numpy only; an import-boundary exception with its reason in docs/architecture/owners.yaml). No copy of the maths."""
from __future__ import annotations

import math


def realised(closes: list[float], c: dict) -> dict:
    from backtest.quant import volatility as vol
    vals = [float(x) for x in closes if isinstance(x, (int, float)) and x > 0]
    returns = [math.log(b / a) for a, b in zip(vals, vals[1:])]
    out = vol.ewma_variance(returns, lam=float(c["realised_lambda"]), seed_n=int(c["realised_seed_days"]))
    if out.get("state") != "OK":
        return {"state": "NOT_ENOUGH_DATA", "sessions": len(vals), "annualised_pct": None}
    return {"state": "OK", "sessions": len(vals), "method": "EWMA of daily log returns",
            "annualised_pct": round(math.sqrt(out["variance"] * float(c["annualisation_days"])) * 100, 2)}
