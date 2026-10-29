"""T-487 (01 D7, P1-14): the NIFTY setup state machine survives a restart, or is visibly reset to NO_TRADE.

Before T-487 `create_app` built a fresh `ForecastEngine()` and never read `forecasts`: a restart mid-setup dropped a
WATCH_CE / ARMED setup silently, so the next cycle either re-created it with a new id and new levels (re-trigger) or
never saw the entry it was armed for (missed entry).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.contracts import SetupState
from orchestrator.forecast import FORECAST_RESET_BY_RESTART, ForecastEngine, rehydrate
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

# 10:00 IST on a trading day (Friday 9 Oct 2026) -- a fixed clock.
T0 = datetime(2026, 10, 9, 4, 30, tzinfo=timezone.utc)

CE_WATCH = dict(
    close=25000.0, direction_bias="CE_BIAS", direction_strength="STRONG", regime="TRENDING_BULLISH",
    data_confidence="HIGH", vwap=None, ema_20=24980.0, atr=40.0,
    support=24900.0, resistance=25050.0, breadth_signal="BROAD_PARTICIPATION", provider_agreement=True,
    source_state="SINGLE_SOURCE",
)


def _watch_row(now: datetime = T0) -> dict:
    engine = ForecastEngine()
    forecast = engine.evaluate(**CE_WATCH, now=now)
    assert forecast.status is SetupState.WATCH_CE
    return forecast.to_dict()


def _repo(tmp_path) -> Repository:
    repo = Repository(tmp_path / "orchestrator.sqlite3")
    repo.initialize()
    return repo


def test_restart_mid_setup_continues_the_same_setup(tmp_path):
    repo = _repo(tmp_path)
    row = _watch_row()
    repo.save_forecast(row)

    engine = ForecastEngine()   # the process restarted
    outcome = rehydrate(engine, repo, now=T0 + timedelta(minutes=5))
    assert outcome["outcome"] == "RESTORED"
    assert engine.current is not None and engine.current.forecast_id == row["forecast_id"]
    assert engine.current.status is SetupState.WATCH_CE
    assert engine.current.entry_trigger_level == row["entry_trigger_level"]

    # The next cycle crosses the stored trigger: the SAME setup arms (no new setup, no re-trigger with new levels).
    cross = {**CE_WATCH, "close": row["entry_trigger_level"] + 1.0}
    armed = engine.evaluate(**cross, now=T0 + timedelta(minutes=6))
    assert armed.status is SetupState.ARMED
    assert armed.forecast_id == row["forecast_id"]
    assert armed.created_at.isoformat() == row["created_at"]


def test_expired_setup_is_reset_with_a_marker_and_no_trade_until_reestablished(tmp_path):
    repo = _repo(tmp_path)
    row = _watch_row()
    repo.save_forecast(row)

    engine = ForecastEngine()
    later = T0 + timedelta(minutes=45)   # the 30-minute watch expired while the service was down
    outcome = rehydrate(engine, repo, now=later)
    assert outcome["outcome"] == FORECAST_RESET_BY_RESTART
    assert outcome["previous_forecast_id"] == row["forecast_id"] and outcome["previous_status"] == "WATCH_CE"
    assert engine.current is None

    stored = repo.latest_forecast("NIFTY")   # the store records the reset; it no longer says WATCH_CE
    assert stored["forecast_id"] == row["forecast_id"] and stored["status"] == "CANCELLED"
    assert any(w.startswith(FORECAST_RESET_BY_RESTART) for w in stored["warnings"])

    summary = engine.summary_dict()
    assert summary["status"] == "NO_SETUP" and summary["reset_marker"]["event"] == FORECAST_RESET_BY_RESTART

    # Until a setup is re-established every forecast is NO_SETUP and carries the marker.
    flat = engine.evaluate(**{**CE_WATCH, "direction_bias": "NO_TRADE"}, now=later + timedelta(minutes=1))
    assert flat.status is SetupState.NO_SETUP
    assert any(w.startswith(FORECAST_RESET_BY_RESTART) for w in flat.warnings)

    # Fresh evidence re-establishes a new setup (new id) and clears the marker.
    fresh = engine.evaluate(**CE_WATCH, now=later + timedelta(minutes=2))
    assert fresh.status is SetupState.WATCH_CE and fresh.forecast_id != row["forecast_id"]
    assert engine.summary_dict()["reset_marker"] is None
    after = engine.evaluate(**{**CE_WATCH, "direction_bias": "NO_TRADE"}, now=later + timedelta(minutes=3))
    assert not any(FORECAST_RESET_BY_RESTART in w for w in after.warnings)


def test_damaged_live_row_is_reset_not_half_restored(tmp_path):
    repo = _repo(tmp_path)
    row = _watch_row()
    row["entry_trigger_level"] = None
    repo.save_forecast(row)

    engine = ForecastEngine()
    outcome = rehydrate(engine, repo, now=T0 + timedelta(minutes=1))
    assert outcome["outcome"] == FORECAST_RESET_BY_RESTART
    assert "entry_trigger_level is missing" in outcome["reason"]
    assert engine.current is None
    assert repo.latest_forecast("NIFTY")["status"] == "CANCELLED"


def test_previous_session_and_terminal_rows_start_clean(tmp_path):
    repo = _repo(tmp_path)
    repo.save_forecast(_watch_row())

    engine = ForecastEngine()   # next trading day: yesterday's setup ended with its session
    outcome = rehydrate(engine, repo, now=T0 + timedelta(days=1))
    assert outcome["outcome"] == "CLEAN_START" and engine.current is None
    assert engine.summary_dict()["reset_marker"] is None
    assert repo.latest_forecast("NIFTY")["status"] == "WATCH_CE"   # an old session's row is not rewritten

    terminal = {**_watch_row(T0 + timedelta(minutes=2)), "status": "INVALIDATED"}
    repo.save_forecast(terminal)
    engine = ForecastEngine()
    assert rehydrate(engine, repo, now=T0 + timedelta(minutes=3))["outcome"] == "CLEAN_START"
    assert engine.current is None

    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    empty = ForecastEngine()   # first start ever: no forecasts row
    assert rehydrate(empty, _repo(fresh_dir), now=T0)["outcome"] == "CLEAN_START"


def test_server_startup_restores_the_setup(tmp_path):
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    repo = Repository(settings.database_path)
    repo.initialize()
    now = datetime.now(timezone.utc)
    row = _watch_row(now)
    repo.save_forecast(row)

    app = create_app(settings, repo)
    with TestClient(app):   # T-2144: the uncalled GET /setup route is retired; startup restore is read from the engine
        body = app.state.forecast_engine.summary_dict()
    assert body["status"] == "WATCH_CE"
    assert body["forecast"]["forecast_id"] == row["forecast_id"]
    assert body["restart"]["outcome"] == "RESTORED" and body["reset_marker"] is None
