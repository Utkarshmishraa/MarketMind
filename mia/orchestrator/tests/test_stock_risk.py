from dataclasses import replace
from datetime import timedelta

import pytest

from orchestrator.instruments import IST, ContractFactsStore, parse_contract_facts
from orchestrator.risk import RiskEngine, StockRiskEvidence
from orchestrator.tests.test_risk_entry_evidence import context


def evidence():
    now=context().now
    return StockRiskEvidence(underlying='RELIANCE',membership_version='test-version',membership_fresh=True,
        contract_identity_verified=True,option_mode='LIVE',expiry=now+timedelta(days=5),
        exit_before=now+timedelta(days=4),lot_size=250,lots=1,option_stop=80,target_1=140,
        daily_loss_rupees=0,derivatives_ban_status='CLEAR',event_risk_status='CLEAR')


def kite_facts(lot=250):
    """SIMULATED fresh Kite contract facts for RELIANCE as of the test context (T-189: sizing needs them)."""
    now=context().now
    store=ContractFactsStore()
    expiry=(now+timedelta(days=5)).astimezone(IST).date().isoformat()
    store.put(parse_contract_facts('RELIANCE',{'symbol':'RELIANCE','source':'KITE','lot_size':lot,
        'strike_step':10,'tick_size':0.05,'expiries':[expiry],'nearest_expiry':expiry,
        'fetched_at':(now-timedelta(minutes=1)).isoformat()},loaded_at=now-timedelta(minutes=1)))
    return store


def configured_engine():
    engine=RiskEngine(contract_facts=kite_facts())
    # Test-only thresholds; production remains unvalidated and unconfigured.
    engine._config['stock_options']={'calibrated':True,'validation_report_id':'TEST-ONLY',
        'max_risk_per_trade_rupees':5000,'max_daily_loss_rupees':10000,'min_risk_reward':2}
    from orchestrator.tests.test_risk_entry_evidence import clean_day
    return clean_day(engine)


def test_unvalidated_stock_cannot_inherit_nifty_approval():
    ctx=replace(context(),instrument='RELIANCE')
    assert 'STOCK_STRATEGY_UNVALIDATED' in RiskEngine().evaluate(ctx).blocks
    assert 'STOCK_RISK_EVIDENCE_MISSING' in RiskEngine().evaluate(ctx).blocks


@pytest.mark.parametrize('field,value,code',[
    ('underlying','SBIN','STOCK_UNDERLYING_MISMATCH'),
    ('membership_fresh',False,'STOCK_MEMBERSHIP_UNVERIFIED'),
    ('option_mode','SIMULATED','STOCK_CONTRACT_UNVERIFIED'),
    ('derivatives_ban_status','UNKNOWN','STOCK_DERIVATIVES_BAN_UNKNOWN_OR_ACTIVE'),
    ('event_risk_status','UNKNOWN','STOCK_EVENT_RISK_UNKNOWN_OR_ACTIVE'),
    ('exit_before',context().now,'STOCK_EXPIRY_EXIT_CUTOFF'),
    ('lot_size',True,'STOCK_QUANTITY_INVALID'),
    ('option_stop',float('nan'),'STOCK_PREMIUM_LEVELS_INVALID'),
    ('target_1',120,'STOCK_RISK_REWARD_INSUFFICIENT'),
])
def test_stock_hard_blocks(field,value,code):
    ctx=replace(context(),instrument='RELIANCE',stock_evidence=replace(evidence(),**{field:value}))
    assert code in configured_engine().evaluate(ctx).blocks


@pytest.mark.parametrize('field,value',[('lots',2),('daily_loss_rupees',6000),('daily_loss_rupees',None)])
def test_stock_path_has_no_personal_cash_limits(field,value):
    """T-362 / D-006: per-trade cash risk, the daily cash loss and an unknown daily loss are not gates."""
    ctx=replace(context(),instrument='RELIANCE',stock_evidence=replace(evidence(),**{field:value}))
    blocks=set(configured_engine().evaluate(ctx).blocks)
    assert not blocks & {'STOCK_MAX_CASH_RISK_EXCEEDED','STOCK_DAILY_CASH_RISK_EXCEEDED','STOCK_DAILY_LOSS_UNKNOWN',
                         'STOCK_CASH_RISK_LIMITS_UNCONFIGURED'}


def test_cash_risk_uses_option_premium_and_actual_lot_size():
    ctx=replace(context(),instrument='RELIANCE',stock_evidence=evidence())
    assert configured_engine().evaluate(ctx).decision.value=='ALLOWED'
