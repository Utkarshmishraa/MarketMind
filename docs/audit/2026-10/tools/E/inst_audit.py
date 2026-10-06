import csv,collections,datetime as dt,glob,json,os,re,yaml
rows=list(csv.DictReader(open("/var/lib/mia/insight-data/instruments-NFO-2026-10-06.csv")))
print("cols",list(rows[0].keys())); print("n",len(rows))
print(collections.Counter(r["segment"] for r in rows))
for nm in ("NIFTY","BANKNIFTY","FINNIFTY","MIDCPNIFTY","NIFTYNXT50","SENSEX"):
    o=[r for r in rows if r["name"]==nm]
    ex=sorted({r["expiry"] for r in o if r["segment"]=="NFO-OPT"}); fx=sorted({r["expiry"] for r in o if r["segment"]=="NFO-FUT"})
    print(nm,len(o),"lots",collections.Counter(r["lot_size"] for r in o),"optexp",ex[:6],"weekdays",collections.Counter(dt.date.fromisoformat(e).strftime("%a") for e in ex),"futexp",fx, "ex ticks",collections.Counter(r["tick_size"] for r in o))
# weekly option symbol pattern
o=[r for r in rows if r["name"]=="NIFTY" and r["segment"]=="NFO-OPT" and r["expiry"]=="2026-10-06"][:3]
print([ (r["tradingsymbol"],r["expiry"],r["strike"],r["instrument_token"]) for r in o])
o=[r for r in rows if r["name"]=="NIFTY" and r["segment"]=="NFO-OPT" and r["expiry"]=="2026-10-27"][:2]
print([ (r["tradingsymbol"],r["expiry"],r["strike"]) for r in o])
print([ (r["tradingsymbol"],r["expiry"],r["lot_size"]) for r in rows if r["name"]=="NIFTY" and r["segment"]=="NFO-FUT"])
# tradingsymbol vs expiry consistency: decode symbol
bad=0;tot=0;ex=[]
M={m:i for i,m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(),1)}
for r in rows:
    if r["segment"] not in("NFO-OPT",): continue
    s=r["tradingsymbol"]; name=r["name"]; exp=dt.date.fromisoformat(r["expiry"]); tot+=1
    rest=s[len(name):]
    m=re.match(r"(\d\d)([A-Z]{3})(\d+)(CE|PE)$",rest)  # monthly
    w=re.match(r"(\d\d)([1-9OND])(\d\d)(\d+)(CE|PE)$",rest) # weekly
    ok=False
    if w:
        yy,mm,dd,_,_t=w.groups(); mnum=int(mm) if mm.isdigit() else {"O":10,"N":11,"D":12}[mm]
        ok=(2000+int(yy),mnum,int(dd))==(exp.year,exp.month,exp.day)
    elif m:
        yy,mon,strike,_t=m.groups(); ok=(2000+int(yy)==exp.year and M[mon]==exp.month and exp.day>=22-0)
    if not ok: bad+=1; ex.append((s,r["expiry"]))
print("symbol/expiry decode mismatches",bad,"of",tot,ex[:8])
# nifty50 constituents vs NSE equity names present in minute_history
y=yaml.safe_load(open("/mnt/d/Projects/MarketMind/mia/config/instruments.yaml"))
have={os.path.basename(f)[:-5] for f in glob.glob("/opt/marketmind/mia/replay_lab/data/minute_history/minute/*.json")}|{os.path.basename(f)[:-5] for f in glob.glob("/opt/marketmind/mia/replay_lab/data/universe/day/*.json")}
nse={r["name"] for r in rows if r["segment"]=="NFO-FUT"}
for c in y["nifty50_constituents"]:
    b=c.split(":")[1]
    if b not in nse: print("constituent NOT an F&O underlying / not in NFO dump:",b, "in history files:", b in have)
print("TATAMOTORS/LTIM/TMPV/LTM in NFO futures names:",[x for x in ("TATAMOTORS","LTIM","TMPV","LTM","TMLCV") if x in nse])
