import sys,csv,collections,datetime as dt
sys.path.insert(0,"/opt/marketmind/mia")
from market_contracts.kite_names import parse_tradingsymbol
rows=list(csv.DictReader(open("/var/lib/mia/insight-data/instruments-NFO-2026-10-06.csv")))
c=collections.Counter(); ex=[]
for r in rows:
    p=parse_tradingsymbol(r["tradingsymbol"],r["name"]); c["n"]+=1
    e=dt.date.fromisoformat(r["expiry"])
    if p is None: c["unparsed"]+=1; ex.append(("UNPARSED",r["tradingsymbol"],r["name"])); continue
    ok=(p["year"],p["month"])==(e.year,e.month)
    if p["style"]=="WEEKLY": ok=ok and p["day"]==e.day
    if r["segment"]=="NFO-OPT":
        if abs((p["strike"] or 0)-float(r["strike"]))>1e-9: ok=False; c["strike_mismatch"]+=1
        if p["option_type"]!=r["instrument_type"]: ok=False
    if p["underlying"]!=r["name"]: c["underlying_mismatch"]+=1; ex.append(("UND",r["tradingsymbol"],r["name"],p["underlying"]))
    c[p["style"]]+=1
    if not ok: c["expiry_mismatch"]+=1; ex.append(("EXP",r["tradingsymbol"],r["expiry"],p))
print(dict(c)); [print(e) for e in ex[:12]]
# monthly: is monthly expiry always last Tuesday? weekly style on non-NIFTY?
w=collections.Counter(r["name"] for r in rows if len(r["tradingsymbol"])>0 and parse_tradingsymbol(r["tradingsymbol"],r["name"]) and parse_tradingsymbol(r["tradingsymbol"],r["name"])["style"]=="WEEKLY"); print("weekly-style roots",w)
last_tue=collections.Counter()
for r in rows:
    if r["segment"]=="NFO-FUT":
        e=dt.date.fromisoformat(r["expiry"]); nxt=e+dt.timedelta(days=7); last_tue[(e.strftime("%a"), nxt.month!=e.month)]+=1
print("FUT expiry weekday & is-last-of-month",last_tue)
