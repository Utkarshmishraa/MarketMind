"""P: reproduce stored E1 decisions from the stored evidence bundle only (read-only)."""
import sqlite3,json,sys,math
from datetime import datetime
sys.path.insert(0,"/opt/marketmind/mia")
from orchestrator.candles import Candle
from orchestrator.indicators import compute_snapshot
from orchestrator.regime import classify_regime
from orchestrator.direction import determine_direction
from orchestrator.forecast import ForecastEngine
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
def candles(lst):
    return [Candle(open_time=datetime.fromisoformat(x["open_time"]),close_time=datetime.fromisoformat(x["close_time"]),open=x["open"],high=x["high"],low=x["low"],close=x["close"],volume=x["volume"],is_closed=True,interval=x["interval"]) for x in lst]
def close(a,b,tol=1e-9):
    if a is None or b is None: return a==b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)): return abs(a-b)<=tol*max(1,abs(a))
    return a==b
ids=[r[0] for r in c.execute("select decision_id from decision_evidence where length(payload_json)>50000 order by created_at")]
pick=[ids[i] for i in (0,len(ids)//4,len(ids)//2,3*len(ids)//4,len(ids)-1)]
print("n evidence full:",len(ids))
for did in pick:
    ev=json.loads(c.execute("select payload_json from decision_evidence where decision_id=?",(did,)).fetchone()[0])
    d=json.loads(c.execute("select payload_json from decisions where json_extract(payload_json,'$.decision_id')=?",(did,)).fetchone()[0])
    a=ev["analysis"]; cs=candles(a["underlying_candles"]["5m"])
    tech=compute_snapshot(cs,"NIFTY",session_candles=[x for x in cs if x.open_time.date().isoformat()==cs[-1].open_time.date().isoformat() and x.open_time.hour*60+x.open_time.minute>= 3*60+45])
    st=a["technical"]; mism=[]
    for k,v in st.items():
        if k in("timestamp","instrument","interval"): continue
        nv=getattr(tech,k,"MISSING")
        if not close(v,nv,1e-9): mism.append((k,v,nv))
    rg=a["regime"]
    r=classify_regime(close=tech.close,ema_20=tech.ema_20,ema_44=tech.ema_44,ema_200=tech.ema_200,supertrend_direction=tech.supertrend_direction,supertrend_crossover=tech.supertrend_crossover,rsi=tech.rsi,vwap=tech.vwap,atr=tech.atr,atr_pct=tech.atr_pct,breadth_signal=rg["breadth_signal"])
    rmis=[(k,rg[k],getattr(r,k if k!="regime" else "regime")) for k in ("trend_score","confidence","volatility_category","ema_alignment") if rg[k]!=getattr(r,k)]
    if rg["regime"]!=r.regime.value: rmis.append(("regime",rg["regime"],r.regime.value))
    hr=a.get("higher_timeframe_regime")
    de=determine_direction(regime_evidence=r,close=tech.close,vwap=tech.vwap,ema_20=tech.ema_20,supertrend_direction=tech.supertrend_direction,rsi=tech.rsi,breadth_signal=rg["breadth_signal"],provider_agreement=a["provider_agreement"],higher_timeframe_regime=hr)
    dd=a["direction"]
    dmis=[]
    if dd["bias"]!=de.bias.value: dmis.append(("bias",dd["bias"],de.bias.value))
    if dd["strength"]!=de.strength: dmis.append(("strength",dd["strength"],de.strength))
    if list(dd["reasons"])!=list(de.reasons): dmis.append(("reasons",dd["reasons"],de.reasons))
    print(did,d["created_at"],"cfg",str(d.get("configuration_version"))[:8],"| tech mismatches",mism,"| regime",rmis,"| dir",dmis,"| hr",hr,"| prov_agree",a["provider_agreement"],"| ncandles",len(cs))
