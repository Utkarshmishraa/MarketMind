import json, collections
S1={}
for f in ('results_stage1.jsonl','results_stage1_ik.jsonl','results_stage1_rt.jsonl','results_stage1_rr.jsonl'):
    for l in open(f):
        r=json.loads(l); S1[r['id']]=r
S2={}
for f in ('results_stage2.jsonl','results_stage2_ik.jsonl','results_stage2_rr.jsonl'):
    try:
        for l in open(f):
            r=json.loads(l); S2[r['id']]=r
    except FileNotFoundError: pass
CLASS={ # B boundary-only, S semantic/safety rule untested, E equivalent or latent under current config
 'A03':'B','A04':'B','A05':'S','A06':'B','B01':'B','B02':'S','E02':'B','E05':'B','E07':'B','E08':'S','E09':'B','E10':'B','E11':'B',
 'G02':'B','G03':'B','G05':'B','G06':'B','G08':'B','G09':'S','G10':'S','G11':'B','G12':'B','G17':'B','G18':'E','G20':'B','G21':'S',
 'I01':'S','I03':'S','I04':'S','I06':'S','I07':'S','K01':'S','K03':'S','PL1':'S','PL2':'S','PL3':'S',
 'L01':'B','L03':'B','L04':'B','L05':'B','L07':'S','O01':'B','OG03':'S','OG05':'B','OG07':'B','OG08':'S','OG10':'B','OG12':'S',
 'P01':'B','P02':'B','P03':'B','P04':'B','P06':'S','P07':'B','P09':'B','P12':'B','R04':'B','R05':'B','R08':'S','R13':'B','R14':'B','R16':'S',
 'RR2':'E','IS1':'S','IS2':'S','IS3':'S','IS4':'S','IS5':'B'}
by=collections.defaultdict(lambda: collections.Counter())
rows=[]
for i,r in sorted(S1.items()):
    if i=='SANITY' or r['result']=='BAD_PATTERN': continue
    m=r['module']; res='SURVIVED' if r['result']=='SURVIVED' else 'KILLED'
    by[m][res]+=1
    if res=='SURVIVED': by[m]['cls_'+CLASS.get(i,'?')]+=1
    rows.append((i,m,res,CLASS.get(i,''),S2.get(i,{}).get('result','-'),r['desc']))
tot=collections.Counter()
print('| module | mutants | killed | survived | of which semantic (S) | boundary-only (B) | equivalent/latent (E) | score (killed/non-equivalent) |')
print('|---|---|---|---|---|---|---|---|')
for m,c in sorted(by.items()):
    n=c['KILLED']+c['SURVIVED']; ne=n-c['cls_E']
    print(f"| {m} | {n} | {c['KILLED']} | {c['SURVIVED']} | {c['cls_S']} | {c['cls_B']} | {c['cls_E']} | {100*c['KILLED']/ne:.0f}% |")
    for k in ('KILLED','SURVIVED','cls_S','cls_B','cls_E'): tot[k]+=c[k]
n=tot['KILLED']+tot['SURVIVED']; print(f"| TOTAL | {n} | {tot['KILLED']} | {tot['SURVIVED']} | {tot['cls_S']} | {tot['cls_B']} | {tot['cls_E']} | {100*tot['KILLED']/(n-tot['cls_E']):.0f}% |")
print()
print('| id | module | stage 1 | class | stage 2 (broad) | mutation |')
print('|---|---|---|---|---|---|')
for r in rows:
    if r[2]=='SURVIVED': print('| '+' | '.join(r)+' |')
print()
print('KILLED:', ', '.join(f"{r[0]}" for r in rows if r[2]=='KILLED'))
