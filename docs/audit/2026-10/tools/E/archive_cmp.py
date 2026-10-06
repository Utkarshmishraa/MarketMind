import gzip,json,glob,os,collections
A=[json.loads(l) for l in gzip.open("/var/lib/mia/insight-data/archive/2026-10-05/minute_bars.jsonl.gz","rt")]
print(len(A),list(A[0].keys()),{k:v for k,v in A[0].items() if k!="candles"})
D="/opt/marketmind/mia/replay_lab/data/minute_history/minute"
c=collections.Counter()
for a in A:
    key=a.get("symbol") or a.get("tradingsymbol") or a.get("name")
    p=f"{D}/{str(key).replace(' ','_')}.json"
    if not os.path.exists(p): c["no_file"]+=1; continue
    h={r[0]:r for r in json.load(open(p))["candles"] if r[0].startswith("2026-10-05")}
    ac={r[0]:r for r in a["candles"]}
    c["n"]+=1
    if set(h)==set(ac): c["same_keys"]+=1
    else: c["diff_keys"]+=1
    d=sum(1 for k in ac if k in h and list(h[k][:6])!=list(ac[k][:6])); c["bar_diffs"]+=d; c["bars"]+=len(ac)
print(dict(c))
m=json.load(open("/var/lib/mia/insight-data/archive/2026-10-05/manifest.json")); print(list(m.keys())[:10]); print({k:(v if not isinstance(v,(dict,list)) else type(v).__name__) for k,v in m.items()})
