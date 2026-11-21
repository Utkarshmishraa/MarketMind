"""The one-sided lower CUSUM (Page 1954, "Continuous Inspection Schemes", Biometrika 41(1/2) 100-115) the family ladder runs on
per-session mean net R, and the calibration study of its settings (backtest.tools.calibration_cusum) runs on the same code.

z_t = x_t / sigma (sigma = sample sd of the sessions so far, at least the first ``min_sessions``), S_t = max(0, S_{t-1} - z_t - k),
k = drift_r / (2 sigma); breach when S_t > h after at least ``min_sessions`` sessions. Pure: no file, no clock, no order.
"""
from __future__ import annotations

import statistics


def cusum_breach(series: list[float], drift_r: float, h: float, min_sessions: int) -> dict:
    """One-sided lower CUSUM of ``series`` (see the module docstring). Returns {"breached", "index", "statistic",
    "sigma", "sessions"}; ``index`` is the first breaching position (0-based) or None."""
    out = {"breached": False, "index": None, "statistic": 0.0, "sigma": None, "sessions": len(series)}
    if len(series) < max(2, min_sessions):
        return out
    s = 0.0
    for i, x in enumerate(series):
        sigma = max(statistics.stdev(series[:max(i + 1, min_sessions)]), 1e-6)
        s = max(0.0, s - (x + drift_r / 2.0) / sigma)
        out.update(statistic=round(s, 4), sigma=round(sigma, 4))
        if i + 1 >= min_sessions and s > h:
            out.update(breached=True, index=i)
            return out
    return out
