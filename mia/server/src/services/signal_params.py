"""Fixed signal and alert-gate parameters for the server's technical-analysis scan (T-2455).

These were the defaults of the runtime-parameter store of the old signal calibration stack. That stack (walk-forward
calibration over the old yfinance backtest engine, no costs) was retired on 30 Oct 2026 (owner decision, T-2455: one
backtest engine, replay_lab). The values below are FROZEN at the last calibrated state: the code defaults, which were
the effective values because the live parameter store held no saved profile (checked 30 Oct 2026: the three
signal_runtime_* tables are empty). Their source is that last calibration, not a primary source, so every value is
UNCALIBRATED (mia/config/settings_registry.yaml code_constants). To change one, edit it here with a replay_lab result.
Readers: market_data_service (score and entry-gate weights) and ticker_intelligence_service (alert confidence floors).
"""

from __future__ import annotations

SIGNAL_PARAMS: dict[str, float] = {
    "breakout_score_threshold": 1.2,
    "buy_score_threshold": 0.75,
    "buy_watch_score_threshold": 0.4,
    "watch_score_threshold": 0.1,
    "watch_negative_score_threshold": -0.35,
    "book_profit_watch_score_threshold": -0.75,
    "sell_score_threshold": -1.2,
    "actionable_confidence_floor": 0.80,
    "informational_confidence_floor": 0.72,
    "actionable_confidence_relax_max": 0.08,
    "actionable_confidence_tighten_max": 0.04,
    "breakout_volume_floor": 1.3,  # was 1.5 — alert gate volume floor for BREAKOUT/BREAKDOWN
    "breakout_volume_relax_max": 0.30,
    "breakout_volume_tighten_max": 0.30,
    "partial_confidence_margin": 0.04,
    "partial_volume_margin": 0.20,
    # RSI: approaching oversold is context, not a standalone BUY signal.
    # Cap below the trend-alignment weight so trend dominates.
    "rsi_oversold_strong_weight": 0.30,   # RSI < 30 — meaningfully oversold
    "rsi_oversold_weight": 0.15,          # RSI 30–40 — approaching oversold
    "rsi_neutral_weight": 0.05,
    "rsi_overbought_weight": 0.20,
    "rsi_overbought_strong_weight": 0.30,
    "macd_positive_weight": 0.30,
    "sma200_trend_weight": 0.25,          # primary trend — highest weight
    "sma50_trend_weight": 0.20,           # intermediate trend
    "sma20_trend_weight": 0.15,           # short trend
    # Bollinger: near lower band is context; alone it's not actionable.
    "bollinger_extreme_weight": 0.20,
    "support_proximity_weight": 0.20,
    "resistance_proximity_weight": 0.20,
    "breakout_confirmation_weight": 0.65,  # high-quality breakout: volume + price move
    "breakout_confirmation_volume_ratio": 1.5,  # was 2.0 — 1.5x is sufficient for quality check
    "breakout_confirmation_pct_change": 2.5,  # was 3.5 — lower bar for breakout confirmation score
    "entry_adverse_day_watch_pct": -2.0,
    "entry_adverse_day_block_pct": -5.0,
    "entry_risk_reward_watch_floor": 1.5,
    "entry_risk_reward_block_floor": 1.0,
    "entry_resistance_gap_watch_pct": 2.0,
    "entry_resistance_gap_block_pct": 1.0,
    "entry_day_chase_watch_pct": 6.0,
    "entry_day_chase_block_pct": 9.0,
    "entry_rsi_watch_threshold": 75.0,
    "entry_rsi_block_threshold": 80.0,
    "entry_exceptional_volume_ratio": 3.0,
    "entry_exceptional_breakout_quality_floor": 0.8,
    "confidence_penalty_rsi_watch_threshold": 75.0,
    "confidence_penalty_rsi_block_threshold": 85.0,
    "confidence_penalty_day_move_watch_pct": 8.0,
    "confidence_penalty_day_move_block_pct": 15.0,
    "confidence_penalty_support_distance_watch_pct": 8.0,
    "confidence_penalty_support_distance_block_pct": 12.0,
    "confidence_penalty_near_52w_high_pct": 1.5,
    "confidence_penalty_rsi_watch": 0.06,
    "confidence_penalty_rsi_block": 0.12,
    "confidence_penalty_day_move_watch": 0.06,
    "confidence_penalty_day_move_block": 0.12,
    "confidence_penalty_support_distance_watch": 0.05,
    "confidence_penalty_support_distance_block": 0.10,
    "confidence_penalty_near_52w_high": 0.05,
    "confidence_penalty_exceptional_relief_factor": 0.50,
    "breakout_close_buffer_pct": 0.15,  # was 0.25 — easier close-confirmation above resistance
    "breakout_close_near_high_pct": 1.5,  # was 1.2 — slight leniency on close-near-high check
    "breakout_quality_confidence_floor": 0.76,  # was 0.80 — minimum confidence to keep BREAKOUT label
    "breakout_market_breadth_floor": 0.48,
    "breakout_sector_strength_floor": 0.50,
    # Hard cap: no single indicator contributes more than this to the composite score.
    "indicator_single_cap": 0.35,
}
