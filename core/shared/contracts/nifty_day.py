"""T-2952 (owner decision 5 Nov 2026 16:10): THE "with the NIFTY day" rule, shared by the live card check
(ideas.ideas.market_now.day_verdict) and the research study that defined it (backtest.tools.owner_pattern_study, the
T-2737 H4 filter, pre-registered in core/backtest/studies/t2737_owner_pattern_preregistration.json). Pure: the caller
passes prices from bars closed by the signal bar only (no look-ahead) and the thresholds.
"""
from __future__ import annotations

LOOKBACK_MINUTES = 60   # T-2737 H4 pre-registration: "its last-60-minute move" (12 five-minute bars)


def with_day(direction: int, session_open: float, last_close: float, lookback_close: float | None,
             since_open_min_pct: float, m60_against_max_pct: float) -> dict:
    """``direction`` +1 bullish / -1 bearish; ``session_open`` the index's first open of the session; ``last_close``
    the close of the signal bar; ``lookback_close`` the close of the last bar closed LOOKBACK_MINUTES before it, None
    when the session is younger (then the session open is the reference). With the day when the since-open move is in
    the trade's direction by at least ``since_open_min_pct`` % AND the lookback move is not against it by more than
    ``m60_against_max_pct`` %. -> {ok, since_open_pct, m60_pct}, both moves signed with the trade (positive = with it)."""
    since = direction * (last_close / session_open - 1) * 100
    ref = lookback_close if lookback_close is not None else session_open
    m60 = direction * (last_close / ref - 1) * 100
    return {"ok": bool(since >= since_open_min_pct and m60 >= -m60_against_max_pct),
            "since_open_pct": round(since, 3), "m60_pct": round(m60, 3)}
