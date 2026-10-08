import sys
from pathlib import Path
import sqlite3


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import backtest_service  # noqa: E402
from src.services import market_data_service  # noqa: E402
from src.services import signal_calibration_service as scs  # noqa: E402
from src.services import ticker_intelligence_service as tis  # noqa: E402
from src.services import wealth_db  # noqa: E402


def _reset_state(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    wealth_db._migrated = False
    scs._PARAM_CACHE = None
    scs._tables_initialized = False


def test_runtime_params_round_trip(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    scs.save_runtime_params(
        {
            "buy_score_threshold": 0.91,
            "actionable_confidence_floor": 0.77,
        },
        source="test",
    )

    loaded = scs.get_runtime_params(force_refresh=True)

    assert loaded["buy_score_threshold"] == 0.91
    assert loaded["actionable_confidence_floor"] == 0.77
    assert loaded["breakout_score_threshold"] == scs.DEFAULT_RUNTIME_PARAMS["breakout_score_threshold"]

    profile = scs.get_runtime_param_profile(force_refresh=True)
    assert profile["profile"] == "default"
    assert profile["regime"] == "GLOBAL"
    assert profile["source"] == "test"
    assert profile["isDefault"] is False
    assert profile["isActive"] is True


def test_derive_signal_uses_persisted_thresholds(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)
    # With a high buy_score_threshold of 0.9, a moderately bullish setup
    # (price above SMA50/200 but below SMA20, positive MACD) should score in the
    # [buy_watch_score_threshold, buy_score_threshold) window and produce BUY WATCH.
    scs.save_runtime_params({"buy_score_threshold": 0.9}, source="test")

    signal, confidence = market_data_service.derive_signal_from_technicals(
        price=100.0,
        rsi=50.0,           # neutral RSI
        macd_hist=0.5,      # positive MACD momentum
        sma20=101.0,        # price just below short-term MA (mixed signal)
        sma50=99.0,         # price above intermediate MA (bullish)
        sma200=98.0,        # price above long-term MA (bullish)
        bb_upper=110.0,
        bb_lower=90.0,
        support=0.0,
        resistance=0.0,
        vol_ratio=1.0,
        pct_change=0.0,
    )

    assert signal == "BUY WATCH"
    assert confidence > 0


def test_gate_uses_persisted_confidence_floor(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)
    scs.save_runtime_params({"actionable_confidence_floor": 0.74}, source="test")

    gate = tis._evaluate_alert_gate(
        "BUY",
        0.76,
        {
            "trend": "BULLISH",
            "price": {"current": 100.0, "pctChange": 0.0, "dayHigh": 101.0, "dayLow": 99.0},
            "avgVolume20d": 2_000_000,
            "dataPoints": 60,
            "indicators": {"atr": 0.0, "volumeRatio": 1.0},
        },
        "WATCH",
    )

    assert gate["gateStatus"] == "passed"
    assert gate["confidenceFloor"] == 0.74


def test_calibration_picks_best_candidate_and_persists(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    def fake_run_backtest(_symbol, _start_date, _end_date, config):
        params = config["signal_params"]
        buy_score = float(params["buy_score_threshold"])
        volume_floor = float(params["breakout_volume_floor"])
        quality = 1.0 - abs(buy_score - 0.65) - abs(volume_floor - 1.3)
        return {
            "metrics": {
                "avg_actionable_return_pct": round(quality * 10, 4),
                "positive_outcome_rate": round(max(0.0, quality), 4),
                "win_rate": round(max(0.0, quality), 4),
                "max_drawdown": round(max(0.0, 0.2 - quality), 4),
                "signal_samples": 12,
                "actionable_signals": 6,
                "avg_forward_return_pct": round(quality * 8, 4),
            },
            "trades": [],
            "signal_samples": [
                {"signal": "BUY", "gate_status": "passed", "forward_return_pct": quality * 5},
                {"signal": "BREAKOUT", "gate_status": "passed", "forward_return_pct": quality * 6},
            ] * 6,
        }

    monkeypatch.setattr(backtest_service, "run_backtest", fake_run_backtest)

    result = scs.calibrate_runtime_params(
        "RELIANCE",
        "2025-01-01",
        "2025-04-30",
        {
            "buy_score_thresholds": [0.65, 0.85],
            "breakout_volume_floors": [1.3, 1.7],
            "breakout_score_thresholds": [1.2],
            "actionable_confidence_floors": [0.78],
            "macd_positive_weights": [0.35],
            "support_proximity_weights": [0.45],
            "breakout_confirmation_weights": [0.65],
            "sma200_trend_weights": [0.20],
            "walk_forward_folds": 1,
        },
        profile="swing-bull",
        regime="TRENDING_LOW",
    )

    assert result["trialCount"] == 4
    assert result["profile"] == "swing-bull"
    assert result["regime"] == "TRENDING_LOW"
    assert result["params"]["buy_score_threshold"] == 0.65
    assert result["params"]["breakout_volume_floor"] == 1.3
    assert scs.get_runtime_params(force_refresh=True, profile="swing-bull", regime="TRENDING_LOW")["buy_score_threshold"] == 0.65
    history = scs.list_runtime_param_history(limit=5)
    assert len(history) == 1
    assert history[0]["profile"] == "swing-bull"
    assert history[0]["regime"] == "TRENDING_LOW"
    assert history[0]["symbol"] == "RELIANCE"
    assert history[0]["trialCount"] == 4
    assert history[0]["bestScore"] == result["bestScore"]


def test_restore_runtime_params_from_history(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    scs.save_runtime_params(
        {"buy_score_threshold": 0.65, "breakout_volume_floor": 1.3},
        profile="swing-bull",
        regime="TRENDING_LOW",
        source="calibration:RELIANCE:2025-01-01:2025-04-30",
        history_meta={
            "symbol": "RELIANCE",
            "start_date": "2025-01-01",
            "end_date": "2025-04-30",
            "trial_count": 4,
            "best_score": 8.25,
            "best_metrics": {"win_rate": 0.6},
        },
    )
    scs.save_runtime_params({"buy_score_threshold": 0.91}, source="manual")

    history = scs.list_runtime_param_history(limit=5)
    original_id = next(item["id"] for item in history if item["profile"] == "swing-bull")

    restored = scs.restore_runtime_params_from_history(original_id)

    assert restored["historyId"] == original_id
    assert restored["profile"] == "swing-bull"
    assert restored["regime"] == "TRENDING_LOW"
    assert restored["params"]["buy_score_threshold"] == 0.65
    current = scs.get_runtime_param_profile(profile="swing-bull", regime="TRENDING_LOW", force_refresh=True)
    assert current["source"] == f"restore:history:{original_id}"
    assert current["params"]["buy_score_threshold"] == 0.65
    updated_history = scs.list_runtime_param_history(limit=5)
    assert updated_history[0]["restoredFromHistoryId"] == original_id
    assert updated_history[0]["source"] == f"restore:history:{original_id}"


def test_restore_runtime_params_from_history_missing_item(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    result = scs.restore_runtime_params_from_history(999)

    assert result["error"] == "Calibration history item 999 not found"


def test_runtime_param_profile_defaults_without_saved_row(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    profile = scs.get_runtime_param_profile(force_refresh=True)

    assert profile["profile"] == "default"
    assert profile["source"] == "default"
    assert profile["isDefault"] is True
    assert profile["params"]["buy_score_threshold"] == scs.DEFAULT_RUNTIME_PARAMS["buy_score_threshold"]


def test_runtime_params_fall_back_to_defaults_when_db_is_locked(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    def _raise_locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(scs, "_ensure_signal_param_tables", _raise_locked)

    params = scs.get_runtime_params(force_refresh=True)

    assert params == scs.DEFAULT_RUNTIME_PARAMS


def test_runtime_params_ignore_market_regime_profile(monkeypatch, tmp_path):
    """D-005: a stored trend/range profile is never auto-selected from the market regime."""
    _reset_state(monkeypatch, tmp_path)

    scs.save_runtime_params({"buy_score_threshold": 0.66}, profile="global-base", regime="GLOBAL", source="manual")
    scs.save_runtime_params({"buy_score_threshold": 0.58}, profile="trend-fast", regime="TRENDING_LOW", source="manual")

    assert scs._current_market_regime_name() == "GLOBAL"
    params = scs.get_runtime_params(force_refresh=True)

    assert params["buy_score_threshold"] == 0.66


def test_activate_runtime_profile_switches_active_profile(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    scs.save_runtime_params({"buy_score_threshold": 0.66}, profile="profile-a", regime="GLOBAL", source="manual")
    scs.save_runtime_params({"buy_score_threshold": 0.72}, profile="profile-b", regime="GLOBAL", source="manual", activate=False)

    activated = scs.activate_runtime_profile("profile-b")

    assert activated["profile"] == "profile-b"
    assert activated["isActive"] is True
    assert scs.get_runtime_param_profile(profile="profile-b", regime="GLOBAL", force_refresh=True)["isActive"] is True


def test_calibration_rejects_candidates_when_samples_are_too_small(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    monkeypatch.setattr(
        backtest_service,
        "run_backtest",
        lambda *_args, **_kwargs: {
            "metrics": {
                "avg_actionable_return_pct": 1.0,
                "positive_outcome_rate": 0.6,
                "win_rate": 0.6,
                "max_drawdown": 0.1,
                "signal_samples": 2,
                "actionable_signals": 1,
                "avg_forward_return_pct": 0.5,
            },
            "trades": [],
            "signal_samples": [{"signal": "BUY", "gate_status": "passed", "forward_return_pct": 0.5}],
        },
    )

    result = scs.calibrate_runtime_params(
        "RELIANCE",
        "2025-01-01",
        "2025-04-30",
        {"walk_forward_folds": 1, "min_signal_samples": 10, "min_actionable_signals": 3},
    )

    assert result["error"] == "Calibration failed: no candidate passed quality gates"


def test_feedback_alignment_bonus_uses_stored_outcomes(monkeypatch, tmp_path):
    _reset_state(monkeypatch, tmp_path)

    wealth_db.ensure_wealth_schema()
    with sqlite3.connect(wealth_db.db_path()) as conn:
        conn.execute("DELETE FROM strategy_performance WHERE strategy_name = 'BUY'")
        conn.execute(
            """
            INSERT INTO strategy_performance
                (strategy_name, total_trades, winning_trades, win_rate, avg_win_pct, avg_loss_pct, avg_win_loss, sharpe, updated_at)
            VALUES ('BUY', 10, 7, 0.7, 4.0, 2.0, 2.0, 1.1, datetime('now'))
            """
        )
        conn.execute(
            """
            INSERT INTO signal_feedback
                (signal_id, symbol, signal_type, action_taken, outcome_pct, notes, created_at)
            VALUES (1, 'RELIANCE', 'BUY', 'ACTED', 5.0, '', datetime('now'))
            """
        )
        conn.commit()

    bonus = scs._feedback_alignment_bonus(
        [
            {"signal": "BUY", "gate_status": "passed", "forward_return_pct": 2.0},
            {"signal": "BUY", "gate_status": "passed", "forward_return_pct": 1.0},
        ]
    )

    assert bonus > 0
