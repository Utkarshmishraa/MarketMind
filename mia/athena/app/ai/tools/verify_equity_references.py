"""Read-only point-in-time comparison of four user-supplied equity references.

Run from repository root. Records diagnostics, never inserts setups or alerts.
The current NSE instrument catalogue is not a historical universe.
"""
import asyncio
import csv
import io
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from orchestrator.config import load_settings
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, bars_from_kite
from orchestrator.ideas.equity import daily_contexts, find_setups, find_trigger, EquityTrigger

CASES = [
    ('PITTIENG','2026-08-25T10:44:00',1125,1082,1175,1320),
    ('EIMCOELECO','2026-08-19T11:07:00',2261,2061,2265,2650),
    ('GOODLUCK','2026-07-09T12:58:00',499.7,500,545,615),
    ('MUFIN','2026-06-30T11:22:00',129.81,128,137.6,148),
]


async def main():
    config, params = load_settings(), load_params()
    report = {'mode':'EXTERNAL_REFERENCE_DIAGNOSTIC', 'generated_at':datetime.now(timezone.utc).isoformat(),
        'config_version':params['config_version'], 'algorithm_version':params['algorithm_version'],
        'limitations':['Medium-term selection rules, original stop and entry reference are absent from screenshots.',
            'Historical data fetched now may contain later corrections or adjustments; catalogue is current.',
            'Uses completed prior daily and pre-publication 5m candles only, not future session extrema.',
            'Existing flash candidates are not equivalent to medium-term recommendations or evidence of live alert delivery.',
            'Existing trigger fill model is an optimistic research approximation; no fills/costs or accuracy are validated.'],
        'cases':[]}
    headers={'X-Kite-Version':'3','Authorization':f'token {config.zerodha_api_key}:{config.zerodha_access_token}'}
    async with httpx.AsyncClient(timeout=30) as client:
        response=await client.get(config.zerodha_api_base_url+'/instruments/NSE',headers=headers)
        response.raise_for_status()
        instruments={row['tradingsymbol']:row for row in csv.DictReader(io.StringIO(response.text)) if row['segment']=='NSE'}
        for symbol, timestamp, current, low, high, target in CASES:
            at=datetime.fromisoformat(timestamp).replace(tzinfo=IST)
            result={'symbol':symbol,'reference_at':at.isoformat(),'screenshot_price':current,'screenshot_price_at':'UNKNOWN','range':[low,high],
                'reference_target':target,'potential_remaining_pct':round((target/current-1)*100,2),
                'inside_displayed_range':low<=current<=high,'horizon':'MEDIUM_TERM','stop':'NOT_PROVIDED'}
            report['cases'].append(result)
            row=instruments.get(symbol)
            if not row:result['status']='EXACT_INSTRUMENT_UNAVAILABLE';continue
            result['provider_name']=row['name'];token=row['instrument_token']
            try:
                await asyncio.sleep(.4)
                daily=await client.get(f'{config.zerodha_api_base_url}/instruments/historical/{token}/day',headers=headers,
                    params={'from':(at.date()-timedelta(days=450)).isoformat(),'to':(at.date()-timedelta(days=1)).isoformat()})
                daily.raise_for_status()
                contexts=daily_contexts(symbol,bars_from_kite(daily.json()['data']['candles']))
                if not contexts:result['status']='HISTORY_UNAVAILABLE';continue
                ctx=contexts[-1];setups=find_setups(ctx,params)
                result.update(status='CHECKED',daily_as_of=ctx.session.isoformat(),daily_count=len(contexts),
                    prior_close=ctx.close,ema20=round(ctx.ema20,2),ema50=round(ctx.ema50,2),rsi=ctx.rsi,
                    volume_ratio=ctx.volume_ratio,turnover_cr=ctx.turnover_cr,
                    existing_candidates=[{'side':s.side,'family':s.family,'trigger':s.trigger,'reasons':s.reasons} for s in setups])
                await asyncio.sleep(.4)
                intraday=await client.get(f'{config.zerodha_api_base_url}/instruments/historical/{token}/5minute',headers=headers,
                    params={'from':f'{at.date()} 09:15:00','to':at.strftime('%Y-%m-%d %H:%M:%S')})
                intraday.raise_for_status()
                bars=[bar for bar in bars_from_kite(intraday.json()['data']['candles']) if bar.ts+timedelta(minutes=5)<=at]
                outcomes=[]
                for setup in setups:
                    trigger=find_trigger(setup,bars,params,5)
                    outcomes.append({'side':setup.side,'family':setup.family,'result':'TRIGGER_APPROXIMATION' if isinstance(trigger,EquityTrigger) else trigger or 'NOT_TRIGGERED',
                        'entry':trigger.entry if isinstance(trigger,EquityTrigger) else None,
                        'bar_available_at':(trigger.bar.ts+timedelta(minutes=5)).isoformat() if isinstance(trigger,EquityTrigger) else None,
                        'inside_reference_range':low<=trigger.entry<=high if isinstance(trigger,EquityTrigger) else None})
                result['pre_publication_checks']=outcomes
            except (httpx.HTTPError,KeyError,ValueError):
                result['status']='PROVIDER_HISTORY_UNAVAILABLE'
    path=ROOT/'docs/evaluation/liquide-equity-reference-check.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'report':str(path),'cases':[{k:r.get(k) for k in ('symbol','status','existing_candidates','pre_publication_checks')} for r in report['cases']]}))

if __name__=='__main__':
    asyncio.run(main())
