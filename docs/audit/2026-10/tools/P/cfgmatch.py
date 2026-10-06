import subprocess,hashlib,sys
hashes=set(sys.argv[1:])
files=['instruments.yaml','indicators.yaml','risk.yaml','market_calendar.json']
revs=subprocess.check_output(['git','log','--format=%h %cI','--','mia/config'],text=True).splitlines()
# all commits (config content at each commit)
allrevs=subprocess.check_output(['git','log','--format=%h %cI'],text=True).splitlines()
print(len(allrevs),"commits")
found={}
for line in allrevs:
    h,ts=line.split()
    d=hashlib.sha256()
    for n in files:
        d.update(n.encode())
        r=subprocess.run(['git','show',f'{h}:mia/config/{n}'],capture_output=True)
        d.update(r.stdout if r.returncode==0 else b'MISSING')
    x=d.hexdigest()
    if x in hashes: found.setdefault(x,[]).append((h,ts))
for x in hashes: print(x[:8], found.get(x,"NO COMMIT MATCH"))
