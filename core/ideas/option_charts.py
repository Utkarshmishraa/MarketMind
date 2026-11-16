"""Read-only option-chart projections (the watch chart and the labelled SIMULATED sample)."""
import math
from datetime import datetime, timezone
from ideas.clock import IST
from shared.contracts import indicators as _mi   # T-958: the one indicator implementation
from ideas.indicators import supertrend_params

TIMEFRAMES = ("1m", "3m", "5m", "15m", "60m", "day")
EMA_PERIODS = (7, 9, 20, 50, 100)


def chart_projection(candles, contract, timeframe):
    if timeframe not in TIMEFRAMES:
        raise ValueError("Unsupported chart timeframe")
    candles = sorted(candles, key=lambda c:c.open_time)
    times = [int(c.open_time.timestamp()) for c in candles]
    def points(values):
        return [{"time":t,"value":v} for t,v in zip(times,values)
                if v is not None and math.isfinite(v)]
    highs, lows, closes = [c.high for c in candles], [c.low for c in candles], [c.close for c in candles]
    ema = {str(p):points(_mi.ema(closes,p)) for p in EMA_PERIODS}
    st_line, st_dir, st_cross = _mi.supertrend(highs, lows, closes, *supertrend_params())   # T-880: config/indicators.yaml
    rsi = _mi.rsi(closes,14)
    # session VWAP (resets each IST date); none on daily candles
    vwaps = ([None]*len(candles) if timeframe == "day" else
             _mi.session_vwap(highs,lows,closes,[c.volume for c in candles],
                              [c.open_time.astimezone(IST).date() for c in candles]))
    levels={name:contract.get(name) for name in (
        "entry", "trigger_premium", "entry_zone_low", "entry_zone_high",
        "stop", "option_stop", "target_1", "target_2")}
    return {"contract":contract,"timeframe":timeframe,"price_axis":"OPTION_PREMIUM",
        "candles":[{"time":t,"open":c.open,"high":c.high,"low":c.low,"close":c.close}
                   for t,c in zip(times,candles)],
        "ema":ema,"supertrend":points(st_line),
        "vwap":points(vwaps),"rsi":points(rsi),
        "volume":[{"time":t,"value":c.volume,"color":"#22c55e" if c.close>=c.open else "#ef4444"}
                  for t,c in zip(times,candles)],
        "signals":[{"time":t,"supertrend_direction":d,"supertrend_crossover":x,
                    "rsi":r} for t,d,x,r in zip(times,st_dir,st_cross,rsi) if d is not None],
        "premium_levels":levels,
        "underlying_levels":{"entry_trigger":contract.get("entry_trigger_level"),
                             "invalidation":contract.get("underlying_invalidation")},
        "indicator_parameters":{"ema":list(EMA_PERIODS),"supertrend":{"period":7,"multiplier":3},"rsi":14},
        "warnings":["VWAP unavailable where option volume is zero.",
                    "Session VWAP is unavailable on daily candles; intraday data is required.",
                    "Underlying breakdown levels belong on the NIFTY chart, not the premium price axis."],
        "as_of":datetime.now(timezone.utc).astimezone().isoformat()}   # same instant + local offset as before

