from datetime import datetime, timedelta, timezone
import pytest
from orchestrator.replay import ReplayRequest, replay_day


def request(count=10):
    start=datetime(2026,10,2,3,45,tzinfo=timezone.utc)
    return ReplayRequest(session_date="2026-10-02", candles=[{
        "open_time":start+timedelta(minutes=5*i),
        "close_time":start+timedelta(minutes=5*(i+1)),
        "open":25000+i,"high":25002+i,"low":24999+i,
        "close":25001+i,"volume":100} for i in range(count)])


def test_replay_is_deterministic_and_future_bars_do_not_change_past():
    short=replay_day(request(8),[])
    full=replay_day(request(10),[])
    assert full == replay_day(request(10),[])
    assert short["timeline"] == full["timeline"][:8]
    assert all(r["trade_eligibility"]=="UNVERIFIED" for r in full["timeline"])
    assert full['timeline'][0]['broader_context']['15m']['closed_bars']==0
    assert full['timeline'][2]['broader_context']['15m']['closed_bars']==1
    assert full['timeline'][-1]['broader_context']['60m']['closed_bars']==0


def test_replay_rejects_unordered_candles():
    body=request()
    body.candles.reverse()
    with pytest.raises(ValueError,match="ordered"):
        replay_day(body,[])


def test_replay_links_frozen_evidence_without_claiming_it_was_replayed():
    body = request(1)
    decision = {
        "decision_id": "decision-1",
        "evidence_bundle_id": "decision-1",
        "decision": "CONTEXT",
        "created_at": "2026-10-02T03:48:00+00:00",
        "reasons": [],
    }
    evidence = {
        "schema_version": "decision-evidence-v1",
        "methodology_version": "pipeline-v1",
        "code_commit": "abc123",
        "config_id": "config-1",
        "analysis": {"underlying_candles": {}},
    }

    report = replay_day(body, [decision], {"decision-1": evidence})

    recorded = report["timeline"][0]["recorded_decisions"][0]
    assert recorded["evidence"] == {
        "status": "BUNDLE_LINKED_NOT_REPLAYED",
        "bundle_id": "decision-1",
        "schema_version": "decision-evidence-v1",
        "methodology_version": "pipeline-v1",
        "code_commit": "abc123",
        "config_id": "config-1",
        "analysis_captured": True,
    }
    assert report["summary"]["evidence_bundles_linked"] == 1
    assert report["summary"]["evidence_bundles_missing"] == 0


def test_replay_names_when_the_original_evidence_bundle_is_missing():
    body = request(1)
    decision = {
        "decision_id": "decision-1",
        "evidence_bundle_id": "decision-1",
        "decision": "CONTEXT",
        "created_at": "2026-10-02T03:48:00+00:00",
    }

    report = replay_day(body, [decision], {"decision-1": None})

    assert report["timeline"][0]["recorded_decisions"][0]["evidence"] == {
        "status": "BUNDLE_NOT_FOUND",
        "bundle_id": "decision-1",
    }
    assert report["summary"]["evidence_bundles_missing"] == 1


def test_kite_replay_endpoint_reuses_ephemeral_candle_cache(tmp_path):
    from unittest.mock import AsyncMock, patch
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    decision = {
        "decision_id": "decision-1",
        "evidence_bundle_id": "decision-1",
        "decision": "CONTEXT",
        "created_at": "2026-10-02T03:48:00+00:00",
        "reasons": [],
    }
    evidence = {
        "schema_version": "decision-evidence-v1",
        "methodology_version": "pipeline-v1",
        "code_commit": "abc123",
        "config_id": "config-1",
        "analysis": {"underlying_candles": {}},
    }
    with patch('orchestrator.api.fetch_replay_session', AsyncMock(return_value=request())) as fetch:
        with patch('orchestrator.storage.Repository.decisions_for_date', return_value=[decision]), \
                patch('orchestrator.storage.Repository.decision_evidence', return_value=evidence):
            with TestClient(create_app(make_settings(tmp_path/'api.db'))) as client:
                first=client.post('/api/orchestrator/replay/kite',json={'session_date':'2026-10-02'})
                second=client.post('/api/orchestrator/replay/kite',json={'session_date':'2026-10-02'})
        assert first.status_code==second.status_code==200
        assert first.json()['source']=='ZERODHA_KITE_HISTORICAL'
        assert first.json()==second.json()
        assert first.json()['timeline'][0]['recorded_decisions'][0]['evidence']['status'] == 'BUNDLE_LINKED_NOT_REPLAYED'
        fetch.assert_awaited_once()


@pytest.mark.asyncio
async def test_kite_fetch_uses_registry_and_excludes_partial_bars():
    from unittest.mock import AsyncMock, patch
    from orchestrator.replay import fetch_replay_session
    from orchestrator.candles import Candle
    from orchestrator.tests.test_runtime import make_settings
    from pathlib import Path
    from datetime import date
    now=datetime(2020,1,2,3,45,tzinfo=timezone.utc)
    closed=Candle(now,now+timedelta(minutes=5),100,101,99,100,0,True,'5m')
    partial=Candle(now+timedelta(minutes=5),now+timedelta(minutes=10),100,101,99,100,0,False,'5m')
    with patch('orchestrator.candles.fetch_zerodha_candles', AsyncMock(return_value=[closed,partial])) as fetch:
        result=await fetch_replay_session(None,make_settings(Path('unused.db')),date(2020,1,2))
    assert len(result.candles)==1
    assert fetch.call_args.kwargs['interval']=='5m'
    assert fetch.call_args.kwargs['instrument_token']==256265
