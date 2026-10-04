"""T-189: Kite contract facts load at start-up and daily, replace a pre-08:35 copy, drive sizing, report drift.
All payloads are SIMULATED Insight /api/instruments/{symbol} bodies; no network is used."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from orchestrator import instruments as inst_mod
from orchestrator.instruments import (IST, ContractFactsStore, InstrumentRegistry, contract_facts_worker,
                                      parse_contract_facts)
from orchestrator.risk import RiskEngine
from orchestrator.tests.test_risk_entry_evidence import context
from orchestrator.tests.test_stock_risk import configured_engine, evidence

DAY = datetime(2026, 10, 5, tzinfo=IST)


def at(hh, mm, day=DAY):
    return day.replace(hour=hh, minute=mm)


def body(symbol='NIFTY', lot=65, step=50.0, fetched=None, expiries=('2026-10-06', '2026-10-13'), **extra):
    return {'symbol': symbol, 'source': 'KITE', 'fetched_at': fetched.isoformat() if fetched else None,
            'lot_size': lot, 'strike_step': step, 'tick_size': 0.05, 'expiries': list(expiries),
            'nearest_expiry': expiries[0], 'expiry_weekdays': ['Tuesday'], 'contracts': 100,
            'config_mismatch': {}, **extra}


class Fetch:
    def __init__(self, payloads):
        self.payloads, self.calls = payloads, []

    async def __call__(self, symbol):
        self.calls.append(symbol)
        value = self.payloads[symbol]
        if isinstance(value, Exception):
            raise value
        return value() if callable(value) else value


def test_early_cache_is_replaced_by_the_post_0835_refresh():
    store = ContractFactsStore()
    early = Fetch({'NIFTY': body(lot=75, fetched=at(8, 0))})          # pre-08:35 copy of the Kite list
    assert asyncio.run(store.refresh(early, ['NIFTY'], now=at(8, 0))) == {'NIFTY': 'OK'}
    assert store.lot_size('NIFTY', now=at(8, 20)) == (75, None)        # usable before the daily dump
    assert store.lot_size('NIFTY', now=at(8, 40)) == (None, 'CONTRACT_FACTS_EARLY')
    assert store.due(['NIFTY'], now=at(8, 36)) == ['NIFTY']             # retry window never delays this

    stale_upstream = Fetch({'NIFTY': body(lot=75, fetched=at(8, 0))})  # Insight still serving its early list
    asyncio.run(store.refresh(stale_upstream, ['NIFTY'], now=at(8, 40)))
    assert store.lot_size('NIFTY', now=at(8, 41)) == (None, 'CONTRACT_FACTS_EARLY')

    final = Fetch({'NIFTY': body(lot=65, fetched=at(8, 45))})
    asyncio.run(store.refresh(final, store.due(['NIFTY'], now=at(8, 45)) or ['NIFTY'], now=at(8, 45)))
    assert store.lot_size('NIFTY', now=at(9, 15)) == (65, None)
    assert store.status(now=at(9, 15))['symbols']['NIFTY']['state'] == 'FRESH'
    assert store.due(['NIFTY'], now=at(9, 15)) == []


def test_previous_day_facts_go_stale_and_daily_refresh_reloads():
    store = ContractFactsStore()
    asyncio.run(store.refresh(Fetch({'NIFTY': body(fetched=at(9, 0))}), ['NIFTY'], now=at(9, 0)))
    tomorrow = at(9, 0, DAY + timedelta(days=1))
    assert store.lot_size('NIFTY', now=tomorrow) == (None, 'CONTRACT_FACTS_STALE')
    assert store.due(['NIFTY'], now=tomorrow) == ['NIFTY']


def test_insight_kite_client_replaces_early_instrument_cache(tmp_path, monkeypatch):
    """Regression for insight_data.kite: an instrument list fetched before 08:35 IST is refetched after it."""
    from insight_data import kite as kite_mod
    clock = {'now': at(8, 10)}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock['now'].astimezone(tz) if tz else clock['now']
    monkeypatch.setattr(kite_mod, 'datetime', Clock)
    client = kite_mod.KiteClient(tmp_path, client=object())
    texts = iter(['name,lot_size\nNIFTY,75\n', 'name,lot_size\nNIFTY,65\n'])
    calls = []

    async def fake_get(path, params=None, *, raw=False):
        calls.append(path)
        return next(texts)
    monkeypatch.setattr(client, '_get', fake_get)

    rows = asyncio.run(client.instruments('NFO'))
    assert rows[0]['lot_size'] == '75' and (tmp_path / 'instruments-NFO-2026-10-05-early.csv').is_file()
    assert asyncio.run(client.instruments('NFO'))[0]['lot_size'] == '75' and len(calls) == 1   # cached early
    clock['now'] = at(8, 40)
    rows = asyncio.run(client.instruments('NFO'))
    assert rows[0]['lot_size'] == '65' and len(calls) == 2
    assert (tmp_path / 'instruments-NFO-2026-10-05.csv').is_file()
    assert not (tmp_path / 'instruments-NFO-2026-10-05-early.csv').exists()
    assert datetime.fromisoformat(client.instruments_fetched_at) >= at(8, 35)


def test_worker_loads_facts_at_startup_and_reports_drift():
    store = ContractFactsStore()
    fetch = Fetch({'NIFTY': body(lot=65, fetched=at(9, 0)),
                   'BANKNIFTY': body('BANKNIFTY', lot=35, step=100.0, fetched=at(9, 0),
                                     config_mismatch={'lot_size': {'kite': 35, 'config': 30}})})

    async def run():
        task = asyncio.create_task(contract_facts_worker(fetch, store=store, symbols=lambda: ['NIFTY', 'BANKNIFTY'],
                                                         poll_seconds=3600, clock=lambda: at(9, 0)))
        for _ in range(20):
            await asyncio.sleep(0)
            if len(fetch.calls) == 2:
                break
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert sorted(fetch.calls) == ['BANKNIFTY', 'NIFTY']
    status = store.status(now=at(9, 5))
    assert status['source'] == 'KITE' and status['symbols']['NIFTY']['state'] == 'FRESH'
    assert status['config_drift'] == {'BANKNIFTY': {'lot_size': {'kite': 35, 'config': 30}}}


def test_config_drift_against_orchestrator_config():
    cfg = InstrumentRegistry(facts=ContractFactsStore()).config_instrument('NIFTY')
    facts = parse_contract_facts('NIFTY', body(lot=75), loaded_at=at(9, 0), config=replace(cfg, lot_size=25))
    assert facts.config_drift['lot_size'] == {'kite': 75, 'config': 25}


@pytest.mark.parametrize('mutate', [
    lambda b: b.update(lot_size=None), lambda b: b.update(lot_size=True), lambda b: b.update(strike_step=0),
    lambda b: b.update(source='CONFIG'), lambda b: b.update(symbol='BANKNIFTY'),
    lambda b: b.update(nearest_expiry='2026-10-13'), lambda b: b.update(expiries=[]),
    lambda b: b.update(fetched_at='2026-10-05T09:00:00')])
def test_invalid_facts_never_load(mutate):
    store, payload = ContractFactsStore(), body(fetched=at(9, 0))
    mutate(payload)
    assert asyncio.run(store.refresh(Fetch({'NIFTY': payload}), ['NIFTY'], now=at(9, 0))) == {'NIFTY': 'ERROR'}
    assert store.lot_size('NIFTY', now=at(9, 1)) == (None, 'CONTRACT_FACTS_MISSING')
    assert store.status(now=at(9, 1))['symbols']['NIFTY']['last_error']


def test_failed_refresh_keeps_no_guess_and_ambiguous_lot_blocks():
    store = ContractFactsStore()
    asyncio.run(store.refresh(Fetch({'NIFTY': RuntimeError('insight down')}), ['NIFTY'], now=at(9, 0)))
    assert store.lot_size('NIFTY', now=at(9, 0)) == (None, 'CONTRACT_FACTS_MISSING')
    asyncio.run(store.refresh(Fetch({'NIFTY': body(lot=[65, 75], fetched=at(9, 0))}), ['NIFTY'], now=at(9, 0)))
    assert store.lot_size('NIFTY', now=at(9, 0)) == (None, 'LOT_SIZE_AMBIGUOUS')


def test_registry_lot_comes_only_from_fresh_kite_facts():
    store = ContractFactsStore()
    registry = InstrumentRegistry(facts=store)
    assert registry.get('NIFTY', now=at(9, 0)).lot_size is None                  # config lot never leaks
    asyncio.run(store.refresh(Fetch({'NIFTY': body(lot=65, step=50.0, fetched=at(9, 0))}), ['NIFTY'],
                              now=at(9, 0), config_for=registry.config_for_root))
    inst = registry.get('NIFTY', now=at(9, 30))
    assert inst.lot_size == 65 and inst.strike_step == 50.0
    assert registry.get('NIFTY', now=at(9, 0, DAY + timedelta(days=1))).lot_size is None
    assert 'NIFTY' in registry.option_roots()


def test_hardcoded_fallback_has_no_contract_facts(tmp_path):
    inst = InstrumentRegistry(tmp_path / 'missing.yaml', facts=ContractFactsStore()).config_instrument('NIFTY')
    assert inst.lot_size is None and inst.strike_step is None


def test_position_sizing_uses_kite_lot_and_fails_closed():
    store = ContractFactsStore()
    engine = RiskEngine(contract_facts=store)
    assert engine.position_quantity('NIFTY', 2, now=at(10, 0)) == (None, 'CONTRACT_FACTS_MISSING')
    assert engine.position_quantity('NIFTY', 0, now=at(10, 0)) == (None, 'QUANTITY_INVALID')
    asyncio.run(store.refresh(Fetch({'NIFTY': body(lot=65, fetched=at(9, 0))}), ['NIFTY'], now=at(9, 0)))
    assert engine.position_quantity('NIFTY', 2, now=at(10, 0)) == (130, None)
    assert engine.position_quantity('NIFTY', 2, now=at(10, 0, DAY + timedelta(days=1))) == (None, 'CONTRACT_FACTS_STALE')


def test_stock_risk_checks_evidence_lot_against_kite():
    ctx = replace(context(), instrument='RELIANCE', stock_evidence=evidence())
    engine = configured_engine()
    engine._facts = ContractFactsStore()
    assert 'STOCK_LOT_SIZE_UNVERIFIED_CONTRACT_FACTS_MISSING' in engine.evaluate(ctx).blocks
    now = ctx.now.astimezone(IST)
    expiries = ((now + timedelta(days=5)).date().isoformat(),)
    fetched = now - timedelta(minutes=1)
    asyncio.run(engine._facts.refresh(Fetch({'RELIANCE': body('RELIANCE', lot=500, step=10.0, fetched=fetched,
                                                               expiries=expiries)}), ['RELIANCE'], now=fetched))
    assert 'STOCK_LOT_SIZE_MISMATCH_KITE' in engine.evaluate(ctx).blocks
    asyncio.run(engine._facts.refresh(Fetch({'RELIANCE': body('RELIANCE', lot=250, step=10.0, fetched=fetched,
                                                               expiries=expiries)}), ['RELIANCE'], now=fetched))
    assert engine.evaluate(ctx).decision.value == 'ALLOWED'


def test_global_singletons_are_wired():
    assert isinstance(inst_mod.get_contract_facts(), ContractFactsStore)
    assert inst_mod.get_registry()._facts is inst_mod.get_contract_facts()


# ── pipeline wiring: fresh facts keep the live decision inputs unchanged; missing facts block by name ──────

def _pipeline_inputs(tmp_path, store, monkeypatch):
    """Run run_analysis with SIMULATED candles, a CE bias and a SIMULATED Kite-backed Insight chain."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    import httpx

    from orchestrator import pipeline
    from orchestrator.candles import Candle, CandleManager
    from orchestrator.direction import DirectionBias
    from orchestrator.forecast import ForecastEngine
    from orchestrator.levels import LevelTracker
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings

    now = datetime.now(IST)
    candles = [Candle(now - timedelta(minutes=5 * (100 - i)), now - timedelta(minutes=5 * (99 - i)),
                      25000 + i, 25002 + i, 24998 + i, 25001 + i, 1000, True, "5m") for i in range(90)]
    close = candles[-1].close
    atm = int(round(close / 50) * 50)
    expiry = (now + timedelta(days=1)).date().isoformat()
    payload = {'symbol': 'NIFTY', 'source': 'KITE_LIVE', 'timestamp': now.isoformat(), 'expiry': expiry,
               'strike_step': 50.0, 'lot_size': 65, 'atm_strike': float(atm),
               'strikes': [{'strikePrice': float(atm + k * 50), 'expiryDate': expiry,
                            'CE': {'openInterest': 5000 + k, 'totalTradedVolume': 900, 'lastPrice': 110.0,
                                   'bidprice': 109.5, 'askPrice': 110.5},
                            'PE': {'openInterest': 4000, 'totalTradedVolume': 800, 'lastPrice': 95.0}}
                           for k in range(-20, 21)]}
    calls = []

    class Manager:
        async def fetch_insight_options(self, atm_strike=None, *, symbol='NIFTY'):
            calls.append(symbol)
            return payload

    real = pipeline.determine_direction
    monkeypatch.setattr(pipeline, 'determine_direction', lambda **kw: replace(real(**kw), bias=DirectionBias.CE_BIAS))
    monkeypatch.setattr(pipeline, 'get_contract_facts', lambda: store)
    repo = Repository(tmp_path / 'pipe.db')
    repo.initialize()

    async def run():
        with patch("orchestrator.pipeline.fetch_zerodha_candles", AsyncMock(return_value=candles)), \
             patch("orchestrator.pipeline.fetch_zerodha_batch_quotes", AsyncMock(return_value=[])):
            async with httpx.AsyncClient() as client:
                return await pipeline.run_analysis(http_client=client, settings=make_settings(tmp_path / 'pipe.db'),
                    repo=repo, candle_manager=CandleManager(), forecast_engine=ForecastEngine(),
                    risk_engine=RiskEngine(contract_facts=store), level_tracker=LevelTracker(),
                    provider_agreement=True, provider_manager=Manager())
    result = asyncio.run(run())
    assert calls == ['NIFTY']
    return result, payload, atm


def _fresh_nifty_store():
    now = datetime.now(IST)
    expiry = (now + timedelta(days=1)).date().isoformat()
    store = ContractFactsStore()
    store.put(parse_contract_facts('NIFTY', body(lot=65, step=50.0, fetched=now, expiries=(expiry,)), loaded_at=now))
    return store


def test_pipeline_with_fresh_facts_keeps_the_previous_option_inputs(tmp_path, monkeypatch):
    from orchestrator.insight_options import option_metrics
    result, payload, atm = _pipeline_inputs(tmp_path, _fresh_nifty_store(), monkeypatch)
    evidence = result['insight_option_evidence']
    assert evidence['status'] == 'VALID', evidence
    # The pre-T-189 call: step from the payload, no facts, no window, same strike and side.
    before = option_metrics(payload, atm, 'CE', now=datetime.fromisoformat(payload['timestamp']), freshness_seconds=60)
    assert {k: evidence[k] for k in before} == before
    assert not [b for b in result['risk']['blocks'] if b.startswith('CONTRACT_FACTS')]
    for code in ('OPTION_PREMIUM_UNAVAILABLE', 'OPTION_OI_UNAVAILABLE', 'OPTION_VOLUME_UNAVAILABLE',
                 'OPTION_SPREAD_UNAVAILABLE'):
        assert code not in result['risk']['blocks']


def test_pipeline_without_facts_blocks_with_a_named_reason(tmp_path, monkeypatch):
    result, _payload, _atm = _pipeline_inputs(tmp_path, ContractFactsStore(), monkeypatch)
    assert result['insight_option_evidence']['status'] == 'UNAVAILABLE'
    assert result['insight_option_evidence']['block'] == 'CONTRACT_FACTS_MISSING'
    assert 'CONTRACT_FACTS_MISSING' in result['risk']['blocks'] and result['risk']['decision'] == 'BLOCKED'


def test_pipeline_rejects_a_chain_with_a_gap_in_the_atm_window(tmp_path, monkeypatch):
    from orchestrator import pipeline
    payload = {'strikes': [{'strikePrice': s} for s in (24900.0, 24950.0, 25000.0, 25100.0, 25150.0)]}
    assert pipeline._payload_atm_window(payload, 25000) == 2
    with pytest.raises(ValueError):
        pipeline._payload_atm_window({'strikes': [{'strikePrice': 25000.0}]}, 25000)


def test_contract_facts_route_and_startup_worker(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from orchestrator import api as api_mod
    from orchestrator.tests.test_runtime import make_settings
    store = _fresh_nifty_store()
    started = []

    async def fake_worker(fetch):
        started.append(fetch)
    monkeypatch.setattr(api_mod, 'get_contract_facts', lambda: store)
    monkeypatch.setattr(api_mod, 'contract_facts_worker', fake_worker)
    with TestClient(api_mod.create_app(make_settings(tmp_path / 'route.db'))) as client:
        body_ = client.get('/api/orchestrator/contract-facts').json()
    assert started, 'contract facts worker must start with the app'
    assert body_['source'] == 'KITE' and body_['symbols']['NIFTY']['state'] == 'FRESH'
    assert body_['symbols']['NIFTY']['lot_size'] == 65 and 'BANKNIFTY' in body_['symbols']
