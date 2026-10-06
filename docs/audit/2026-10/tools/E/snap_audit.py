import sqlite3,collections,datetime as dt
c=sqlite3.connect("file:/var/lib/mia/insight-data/snapshots.db?mode=ro",uri=True)
q=lambda s,*a:c.execute(s,a).fetchall()
print("per day/symbol:",q("select substr(captured_at,1,10),symbol,count(*),min(captured_at),max(captured_at),group_concat(distinct expiry),group_concat(distinct source) from chain_snapshots group by 1,2"))
print("index:",q("select substr(captured_at,1,10),symbol,count(*),min(captured_at),max(captured_at),group_concat(distinct source) from index_snapshots group by 1,2"))
# gaps in minutes
for sym in ("NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY"):
    ts=[dt.datetime.fromisoformat(r[0]) for r in q("select captured_at from chain_snapshots where symbol=? order by 1",sym)]
    if not ts: print(sym,"NO CHAIN SNAPSHOTS"); continue
    gaps=[(b-a).total_seconds()/60 for a,b in zip(ts,ts[1:])]
    print(sym,"n",len(ts),"gap dist",collections.Counter(int(g) for g in gaps).most_common(8),"first",ts[0].isoformat(),"last",ts[-1].isoformat())
# quote_time lag
lags=[]
for cap,qt,sym,src in q("select captured_at,quote_time,symbol,source from chain_snapshots"):
    if qt: lags.append(((dt.datetime.fromisoformat(cap)-dt.datetime.fromisoformat(qt)).total_seconds(),sym,cap,qt,src))
v=sorted(x[0] for x in lags); n=len(v)
print("captured-quote lag s: min",v[0],"p50",v[n//2],"p95",v[int(.95*n)],"p99",v[int(.99*n)],"max",v[-1],"share>120",sum(a>120 for a in v)/n,"negative",sum(a<0 for a in v))
print("worst",sorted(lags,reverse=True)[:5])
print("source dist:",q("select source,count(*) from chain_snapshots group by 1"))
print("quote_time stuck (same quote_time for consecutive snaps):",q("select count(*) from (select symbol,quote_time,count(*) c from chain_snapshots group by 1,2 having c>1)"))
print("quote_time time part dist (hour):",q("select substr(quote_time,12,2),count(*) from chain_snapshots group by 1"))
print("rows total",q("select count(*) from chain_rows")[0])
for name,cond in (("ltp null","ltp is null"),("ltp<=0","ltp<=0"),("bid null","bid is null"),("ask null","ask is null"),("crossed bid>ask","bid>ask and ask>0"),("oi null","oi is null"),("oi<0","oi<0"),("iv null","iv is null"),("oi_change null","oi_change is null"),("volume null","volume is null"),("volume<0","volume<0")):
    print(name,q(f"select count(*), round(100.0*count(*)/(select count(*) from chain_rows),2) from chain_rows where {cond}")[0])
print("snapshots with spot null/0:",q("select count(*) from chain_snapshots where spot is null or spot<=0"))
print("atm vs spot step check:",q("select symbol,min(abs(atm-spot)),max(abs(atm-spot)) from chain_snapshots group by 1"))
print("ltp<intrinsic (CE ltp < spot-strike -tol):",q("select count(*) from chain_rows r join chain_snapshots s on s.id=r.snapshot_id where r.side='CE' and r.ltp>0 and r.ltp < s.spot-r.strike-1"))
print("PE ltp<intrinsic:",q("select count(*) from chain_rows r join chain_snapshots s on s.id=r.snapshot_id where r.side='PE' and r.ltp>0 and r.ltp < r.strike-s.spot-1"))
print("rows per snapshot dist:",q("select n,count(*) from (select snapshot_id,count(*) n from chain_rows group by 1) group by 1"))
# spot vs index_snapshots
print("spot vs index_snapshot diff pct:",q("select s.symbol, max(abs(s.spot-i.last)/i.last*100), avg(abs(s.spot-i.last)/i.last*100) from chain_snapshots s join index_snapshots i on i.captured_at=s.captured_at and i.symbol=s.symbol group by 1"))
print("index symbols:",q("select distinct symbol from index_snapshots"))
print("oi_change==oi (prev oi 0?) share:",q("select count(*) from chain_rows where oi_change=oi and oi>0"))
