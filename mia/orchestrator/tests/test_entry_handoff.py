from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.storage import Repository
from trade_tracker.storage import TradeRepository
from market_contracts.trades import TrackedSetup


def decision():
    now=datetime.now(timezone.utc)
    plan={'trade_id':'t1','forecast_id':'f1','decision_id':'d1','underlying':'NIFTY',
        'provider_symbol':'TEST-CONTRACT','instrument_token':'123','option_type':'PE',
        'expiry':(now+timedelta(days=1)).isoformat(),'triggered_at':now.isoformat(),
        'entry':100,'stop':80,'target_1':120,'target_2':140,'underlying_invalidation':25100,
        'lot_size':1,'mode':'PAPER'}
    return {'decision_id':'d1','forecast_id':'f1','created_at':now.isoformat(),
        'instrument':'NIFTY','decision':'ALERT_PE','data_conflict':False,'data_confidence':'HIGH',
        'mode':'PAPER','risk':{'status':'ALLOWED'},'trade_setup':plan}


def test_restart_durable_handoff_precedes_entry_notification(tmp_path):
    path=tmp_path/'orchestrator.db';repo=Repository(path);repo.initialize()
    original=decision();repo.save_decision(original,evidence={'analysis':{'trade_setup':original['trade_setup']}})
    assert repo.pending_deliveries()==[]
    repo=Repository(path)
    handoff=repo.pending_tracker_handoffs()[0]
    tracker=TradeRepository(tmp_path/'tracker.db');tracker.initialize()
    tracker.accept_setup(TrackedSetup.model_validate(handoff))
    tracker.accept_setup(TrackedSetup.model_validate(handoff))
    assert len(tracker.tracked_trades())==1
    repo.accept_tracker_handoff(handoff);repo.accept_tracker_handoff(handoff)
    assert repo.pending_tracker_handoffs()==[]
    notifications=repo.pending_deliveries()
    assert len(notifications)==1
    assert notifications[0]['event_type']=='ENTRY_TRIGGERED'
    assert notifications[0]['setup']==handoff


def test_invalid_entry_plan_cannot_persist_or_enqueue(tmp_path):
    repo=Repository(tmp_path/'orchestrator.db');repo.initialize()
    original=decision();original['trade_setup']['stop']=150
    with pytest.raises(ValueError):
        repo.save_decision(original,evidence={'analysis':{}})
    assert repo.latest_decision() is None
    assert repo.pending_tracker_handoffs()==[]
