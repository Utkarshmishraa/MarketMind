import json,sys
j=json.load(open(sys.argv[1])); pre=sys.argv[2]
print({k:v for k,v in j.items() if k!="candles"})
for r in j["candles"]:
    if r[0].startswith(pre): print(r)
