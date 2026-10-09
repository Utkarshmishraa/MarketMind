"""Read-only option-chart projections tied to immutable alert evidence."""
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from orchestrator.indicators import ema_series, rsi_series, supertrend_series

TIMEFRAMES = ("1m", "3m", "5m", "15m", "60m", "day")
EMA_PERIODS = (7, 9, 20, 50, 100)


def alert_contract(evidence):
    analysis = evidence.get("analysis") or {}
    contract = analysis.get("trade_setup") or {}
    if contract.get("underlying") != "NIFTY" or contract.get("option_type") not in {"CE", "PE"}:
        raise ValueError("Alert has no validated NIFTY option contract")
    if not contract.get("provider_symbol") or not contract.get("expiry") or not contract.get("strike"):
        raise ValueError("Alert contract identity is incomplete")
    token = contract.get("instrument_token")
    if isinstance(token, bool) or not str(token).isdigit() or int(token) <= 0:
        raise ValueError("Alert has no valid option instrument token")
    return contract


def chart_projection(candles, contract, timeframe):
    if timeframe not in TIMEFRAMES:
        raise ValueError("Unsupported chart timeframe")
    candles = sorted(candles, key=lambda c:c.open_time)
    times = [int(c.open_time.timestamp()) for c in candles]
    def points(values):
        return [{"time":t,"value":v} for t,v in zip(times,values)
                if v is not None and math.isfinite(v)]
    ema = {str(p):points(ema_series(candles,p)) for p in EMA_PERIODS}
    st = supertrend_series(candles,7,3)
    rsi = rsi_series(candles,14)
    weighted=volume=0
    session=None
    vwaps=[]
    for c in candles:
        day=c.open_time.astimezone(ZoneInfo("Asia/Kolkata")).date()
        if day!=session:
            weighted=volume=0
            session=day
        weighted+=(c.high+c.low+c.close)/3*c.volume
        volume+=c.volume
        vwaps.append(weighted/volume if volume and timeframe != "day" else None)
    levels={name:contract.get(name) for name in (
        "entry", "trigger_premium", "entry_zone_low", "entry_zone_high",
        "stop", "option_stop", "target_1", "target_2")}
    return {"contract":contract,"timeframe":timeframe,"price_axis":"OPTION_PREMIUM",
        "candles":[{"time":t,"open":c.open,"high":c.high,"low":c.low,"close":c.close}
                   for t,c in zip(times,candles)],
        "ema":ema,"supertrend":points([p.value if p else None for p in st]),
        "vwap":points(vwaps),"rsi":points(rsi),
        "volume":[{"time":t,"value":c.volume,"color":"#22c55e" if c.close>=c.open else "#ef4444"}
                  for t,c in zip(times,candles)],
        "signals":[{"time":t,"supertrend_direction":p.direction,"supertrend_crossover":p.crossover,
                    "rsi":r} for t,p,r in zip(times,st,rsi) if p],
        "premium_levels":levels,
        "underlying_levels":{"entry_trigger":contract.get("entry_trigger_level"),
                             "invalidation":contract.get("underlying_invalidation")},
        "indicator_parameters":{"ema":list(EMA_PERIODS),"supertrend":{"period":7,"multiplier":3},"rsi":14},
        "warnings":["VWAP unavailable where option volume is zero.",
                    "Session VWAP is unavailable on daily candles; intraday data is required.",
                    "Underlying breakdown levels belong on the NIFTY chart, not the premium price axis."],
        "as_of":datetime.now(timezone.utc).astimezone().isoformat()}   # same instant + local offset as before


def sample_option_chart(option_type, timeframe):
    """Synthetic UI fixture, never a provider observation or trading decision."""
    from datetime import timedelta, timezone
    from orchestrator.candles import Candle
    if option_type not in {"CE","PE"} or timeframe not in TIMEFRAMES:
        raise ValueError("Unsupported sample contract or timeframe")
    end=datetime.now(timezone.utc).replace(second=0,microsecond=0)
    interval={"1m":1,"3m":3,"5m":5,"15m":15,"60m":60,"day":1440}[timeframe]
    count=120 if timeframe=='day' else 240
    candles=[]
    for i in range(count):
        close_time=end-timedelta(minutes=interval*(count-1-i))
        open_time=close_time-timedelta(minutes=interval)
        base=100+i*0.08+8*math.sin(i/15)+(3 if option_type=='PE' else 0)
        close=base+math.sin(i)*0.8
        candles.append(Candle(open_time,close_time,base,max(base,close)+1.2,
            min(base,close)-1.2,close,1000+i*7,True,timeframe))
    contract={"underlying":"NIFTY","option_type":option_type,"strike":23000 if option_type=='PE' else 23100,
        "provider_symbol":f"DEMO NIFTY {option_type} — NOT A LIVE CONTRACT",
        "instrument_token":"SIMULATED", "expiry":"DEMO EXPIRY",
        "entry":115,"option_stop":100,"target_1":130,"target_2":145,
        "entry_trigger_level":23000 if option_type=='PE' else 23100,
        "underlying_invalidation":23100 if option_type=='PE' else 23000}
    result=chart_projection(candles,contract,timeframe)
    result["mode"]="SIMULATED"
    result["warnings"].insert(0,"SYNTHETIC UI DATA — no real market results, trade or notification.")
    return result
