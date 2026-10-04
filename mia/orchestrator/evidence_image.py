"""Deterministic underlying chart from frozen evidence only; no broker calls."""
from datetime import datetime
from io import BytesIO
import math
from PIL import Image, ImageDraw, ImageFont


def render(evidence):
    cutoff=datetime.fromisoformat(evidence['created_at'].replace('Z','+00:00'))
    if cutoff.tzinfo is None:
        raise ValueError('Evidence timestamp requires timezone')
    analysis=evidence.get('analysis') or {}
    candles=(analysis.get('underlying_candles') or {}).get('5m') or []
    if not candles:
        raise ValueError('Frozen candles unavailable')
    for candle in candles:
        close_time=datetime.fromisoformat(candle['close_time'].replace('Z','+00:00'))
        if close_time.tzinfo is None or close_time>cutoff:
            raise ValueError('Future candle in evidence')
        values=[float(candle[key]) for key in ('open','high','low','close')]
        if any(not math.isfinite(value) or value<=0 for value in values) or not values[2]<=min(values[0],values[3])<=max(values[0],values[3])<=values[1]:
            raise ValueError('Invalid OHLC evidence')
    candles=sorted(candles,key=lambda candle:candle['close_time'])[-90:]
    image=Image.new('RGB',(1280,900),'#101a29');draw=ImageDraw.Draw(image)
    try:
        font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',20)
        heading=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',28)
    except OSError:
        font=heading=ImageFont.load_default()
    text=lambda xy,value,color='#dae5f4':draw.text(xy,str(value),fill=color,font=font)
    draw.text((35,25),'Frozen decision evidence | Underlying 5-minute candles',fill='#eff5ff',font=heading)
    text((35,68),f"Decision: {evidence['decision_id']} | {cutoff.isoformat()}")
    low=min(float(c['low']) for c in candles);high=max(float(c['high']) for c in candles)
    forecast=analysis.get('forecast') or {}
    levels={key:forecast.get(key) for key in ('watch_level','entry_trigger','entry_trigger_level','invalidation','invalidation_level')}
    levels={key:float(value) for key,value in levels.items() if isinstance(value,(int,float)) and math.isfinite(value) and value>0}
    low=min([low,*levels.values()]);high=max([high,*levels.values()]);padding=max((high-low)*.06,1);low-=padding;high+=padding
    y=lambda value:540-(float(value)-low)/(high-low)*390
    width=1080/len(candles)
    for i,candle in enumerate(candles):
        x=60+i*width;colour='#5bdbc0' if candle['close']>=candle['open'] else '#fa8895'
        draw.line((x,y(candle['high']),x,y(candle['low'])),fill=colour,width=2)
        draw.rectangle((x-width*.3,min(y(candle['open']),y(candle['close'])),x+width*.3,max(y(candle['open']),y(candle['close']))+1),fill=colour)
    for i in range(5):
        value=low+(high-low)*i/4
        text((1148,y(value)-10),f'{value:.1f}')
    for key,value in levels.items():
        draw.line((35,y(value),1135,y(value)),fill='#f2c467',width=2)
        text((45,y(value)-24),f'{key}: {value:.2f}','#f2c467')
    text((35,567),'Underlying price axis. Option premium levels below are separate; no option candles are invented.')
    plan=analysis.get('trade_setup') or {}
    text((35,605),f"Contract: {plan.get('provider_symbol') or plan.get('instrument_token') or 'Not frozen'}")
    for i,key in enumerate(('entry','trigger_premium','option_stop','stop','target_1','target_2')):
        if plan.get(key) is not None:
            text((35+(i%3)*400,642+(i//3)*32),f'{key}: {plan[key]}')
    text((35,725),f"Regime: {(analysis.get('regime') or {}).get('regime','unavailable')} | Provider agreement: {evidence.get('provider_agreement')}")
    text((35,761),f"Mode: {evidence.get('trading_mode','UNKNOWN')} | Method: {evidence.get('methodology_version','unknown')}")
    text((35,797),f"Config: {evidence.get('configuration_version','not recorded')}")
    text((35,840),'Image uses only immutable decision-time evidence. No live data was fetched.','#9ccfe9')
    output=BytesIO();image.save(output,format='PNG');return output.getvalue()
