import json,glob,os,collections,datetime as dt
D="/opt/marketmind/mia/replay_lab/data"
tot=collections.Counter(); ex=[]
for iv,n in (("5minute",5),("15minute",15)):
    for f in sorted(glob.glob(f"{D}/universe/{iv}/*.json"))[:150]:
        sym=os.path.basename(f)[:-5]; mp=f"{D}/minute_history/minute/{sym}.json"
        if not os.path.exists(mp): continue
        m=json.load(open(mp))["candles"]; a=json.load(open(f))["candles"]
        by={}
        for r in m: by[r[0]]=r
        for r in a:
            t=dt.datetime.strptime(r[0],"%Y-%m-%dT%H:%M:%S%z")
            if t.date()<dt.date(2026,7,1): continue
            parts=[]
            for k in range(n):
                tk=(t+dt.timedelta(minutes=k)).strftime("%Y-%m-%dT%H:%M:%S%z")
                if tk in by: parts.append(by[tk])
            if not parts: tot[iv+"_no_minute_parts"]+=1; continue
            o=parts[0][1]; h=max(p[2] for p in parts); l=min(p[3] for p in parts); c=parts[-1][4]; v=sum(p[5] for p in parts)
            tot[iv+"_cmp"]+=1
            bad=[]
            if abs(o-r[1])>1e-6: bad.append("o")
            if abs(h-r[2])>1e-6: bad.append("h")
            if abs(l-r[3])>1e-6: bad.append("l")
            if abs(c-r[4])>1e-6: bad.append("c")
            if v!=r[5]: bad.append("v")
            if len(parts)<n: bad.append("missing_minutes")
            for b in bad: tot[iv+"_diff_"+b]+=1
            if bad and len(ex)<10: ex.append((sym,iv,r[0],bad,(o,h,l,c,v),r[1:6]))
print(dict(tot)); [print(e) for e in ex]
