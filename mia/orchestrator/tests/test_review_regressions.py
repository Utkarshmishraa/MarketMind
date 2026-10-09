from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator.candles import Candle, CandleManager, parse_zerodha_candles
from orchestrator.engine import DecisionEngine, providers_agree
from orchestrator.contracts import DataMode, DataStatus, Source
from orchestrator.forecast import ForecastEngine
from orchestrator.levels import LevelTracker
from orchestrator.pipeline import run_analysis
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings
from telegram_bot.api import create_app as telegram_app
from trade_tracker.api import create_app as tracker_app
from trade_tracker.storage import TradeRepository


def test_kite_iso_candles_exclude_all_future_bars():
    now = datetime(2026, 10, 2, 4, 0, tzinfo=timezone.utc)
    rows = [[ts, 100, 101, 99, 100, 10] for ts in (
        "2026-10-02T09:20:00+0530", "2026-10-02T09:30:00+0530",
        "2026-10-02T09:35:00+0530")]
    candles = parse_zerodha_candles(rows, "5m", 5, now)
    assert [c.is_closed for c in candles] == [True, False, False]


@pytest.mark.parametrize("case", ["agree", "conflict", "stale", "same_upstream", "other_index", "demo", "wait"])
def test_canonical_provider_validation_and_entry_gate(tmp_path, case):
    from types import SimpleNamespace
    now = datetime.now(timezone.utc)
    results = []
    for source, price in [(Source.ZERODHA, 25000), (Source.FYERS, 25200 if case == "conflict" else 25001)]:
        second = source is Source.FYERS
        meta = SimpleNamespace(source=source, upstream_source="KITE_API" if case == "same_upstream" else source.value,
            observed_at=now - timedelta(minutes=5) if second and case == "stale" else now,
            instrument="BANKNIFTY" if second and case == "other_index" else "NIFTY",
            mode=DataMode.SIMULATED if second and case == "demo" else DataMode.LIVE, status=DataStatus.VALID)
        results.append({"source": source.value, "status": "VALID", "latency_ms": 0, "error": None,
                        "snapshot": SimpleNamespace(metadata=meta, price=price)})
    settings = make_settings(tmp_path / "consensus.db")
    assert providers_agree(results, settings, now) == (case in {"agree", "wait"})
    repo = Repository(settings.database_path)
    repo.initialize()
    decision = DecisionEngine(settings, repo).create_decision(results, {"status": "OK",
        "forecast": {"status": "ENTRY_TRIGGERED"}, "direction": {"bias": "CE_BIAS"},
        "risk": {"decision": "WAIT" if case == "wait" else "ALLOWED"}, "regime": {},
        "trade_setup": {"trade_id":"test-trade", "forecast_id":"test-forecast", "underlying":"NIFTY",
            "provider_symbol":"test-contract", "instrument_token":"123", "option_type":"CE",
            "expiry":(now+timedelta(days=1)).isoformat(), "triggered_at":now.isoformat(),
            "entry":100, "stop":80, "target_1":120, "target_2":140,
            "underlying_invalidation":24900, "lot_size":1}})
    # T-409 / U1 + U2 (user 8 Oct 2026): the NIFTY engine records CONTEXT, never an entry (ALERT_CE), whenever a fresh
    # live source is usable (one Kite source included); only a real disagreement between two sources records NO_TRADE.
    assert decision["decision"] == ("NO_TRADE" if case == "conflict" else "CONTEXT")
    assert decision["trade_setup"] is None


@pytest.mark.asyncio
async def test_analysis_runs_with_real_indicators_and_higher_timeframe(tmp_path):
    repo = Repository(tmp_path / "analysis.db")
    repo.initialize()
    now = datetime.now(timezone.utc)
    candles = [Candle(now - timedelta(minutes=5 * (100-i)),
                      now - timedelta(minutes=5 * (99-i)),
                      25000+i, 25002+i, 24998+i, 25001+i, 1000, True, "5m")
               for i in range(90)]
    with patch("orchestrator.pipeline.fetch_zerodha_candles", AsyncMock(return_value=candles)), \
         patch("orchestrator.pipeline.fetch_zerodha_batch_quotes", AsyncMock(return_value=[])):
        async with httpx.AsyncClient() as client:
            result = await run_analysis(http_client=client,
                settings=make_settings(tmp_path / "analysis.db"), repo=repo,
                candle_manager=CandleManager(), forecast_engine=ForecastEngine(),
                risk_engine=RiskEngine(), level_tracker=LevelTracker(), provider_agreement=True)
    assert result["status"] == "OK"
    assert result["higher_timeframe_regime"] is not None


def test_analysis_cannot_override_missing_provider_evidence(tmp_path):
    repo = Repository(tmp_path / "gate.db")
    repo.initialize()
    engine = DecisionEngine(make_settings(tmp_path / "gate.db"), repo)
    result = engine.create_decision([], {"status": "OK",
        "forecast": {"status": "ENTRY_TRIGGERED"},
        "direction": {"bias": "CE_BIAS", "data_confidence": "HIGH"},
        "risk": {"decision": "ALLOWED"}, "regime": {}})
    assert result["decision"] == "NO_TRADE"
    frozen = repo.decision_evidence(result["decision_id"])
    assert frozen["analysis"]["forecast"]["status"] == "ENTRY_TRIGGERED"
    # T-567: evidence lives in its own file, still immutable there.
    with repo.evidence.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("UPDATE decision_evidence SET payload_json = '{}' WHERE decision_id = ?",
                         (result["decision_id"],))
    with repo.evidence.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("DELETE FROM decision_evidence WHERE decision_id = ?", (result["decision_id"],))


def test_decision_history_survives_more_than_500_records(tmp_path):
    repo = Repository(tmp_path / "history.db")
    repo.initialize()
    for i in range(505):
        repo.save_decision({"decision_id": str(i), "created_at": "2026-10-02T05:00:00+00:00",
                           "instrument": "NIFTY", "decision": "NO_TRADE",
                           "data_conflict": False, "data_confidence": "LOW"})
    assert len(repo.decisions_for_date("2026-10-02")) == 505
    assert repo.decision("0") is not None


@pytest.mark.parametrize("direction", ["CE", "PE"])
def test_bought_option_premium_profit_has_same_sign(tmp_path, direction):
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        response = client.post("/api/tracker/trades", json={"direction": direction, "lot_size": 65,
            "state": "CLOSED", "entry_price": 100, "exit_price": 120})
    assert response.json()["trade"]["pnl_points"] == 20


def test_paper_trade_log_requires_the_contract_lot(tmp_path):
    """T-146: no silent 25-lot default (NIFTY's lot is 65), so rupee P&L cannot be understated."""
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        assert client.post("/api/tracker/trades", json={"direction": "CE", "state": "OPEN"}).status_code == 422
        assert client.post("/api/tracker/trades", json={"direction": "CE", "lot_size": 0}).status_code == 422
        assert client.post("/api/tracker/trades", json={"direction": "CE", "lot_size": True}).status_code == 422


def test_shadow_telegram_never_sends(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "test")
    with patch("telegram_bot.api.send_telegram_message", AsyncMock()) as send:
        with TestClient(telegram_app()) as client:
            result = client.post("/api/telegram/alert", json={"decision": "ALERT_CE", "mode": "SHADOW"})
        assert result.json()["status"] == "skipped"
        send.assert_not_awaited()


@pytest.mark.parametrize("token", ["WATCH_CE", "ARMED_PE", "ALERT_CE"])
def test_incomplete_setup_is_not_accepted_as_a_tracked_trade(tmp_path, token):
    with TestClient(tracker_app(TradeRepository(tmp_path / "tracker.db"))) as client:
        response = client.post("/api/trades", json={"decision": token, "risk": {"status": "ALLOWED"}})
        assert response.status_code == 422
        assert client.get("/api/trades/active").json()["items"] == []
