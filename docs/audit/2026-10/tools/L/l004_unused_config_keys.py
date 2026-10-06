import yaml,pathlib,re,sys,collections
code=[]
for ext in ("*.py","*.js","*.cjs","*.mjs","*.jsx","*.ts","*.tsx","*.sh","*.ps1"):
    for f in pathlib.Path(".").rglob(ext):
        s=str(f)
        if "/tests/" in s.replace("\\","/") or f.name.startswith("test_") or "node_modules" in s or "settings_registry" in s: continue
        code.append(f.read_text(encoding="utf-8",errors="replace"))
code.extend(f.read_text(encoding="utf-8",errors="replace") for f in pathlib.Path("../scripts").glob("*") if f.is_file() and f.suffix in (".py",".sh",".ps1"))
blob="\n".join(code)
def leaves(o,path=()):
    if isinstance(o,dict):
        for k,v in o.items(): yield from leaves(v,path+(str(k),))
    elif isinstance(o,list) and o and all(isinstance(x,dict) for x in o):
        for i,x in enumerate(o): yield from leaves(x,path+(f"[{i}]",))
    else: yield path
res=collections.defaultdict(list)
for f in sorted(pathlib.Path("config").glob("*.yaml")):
    if f.name=="settings_registry.yaml": continue
    d=yaml.safe_load(f.read_text(encoding="utf-8"))
    for p in leaves(d):
        keys=[k for k in p if not k.startswith("[")]
        if not keys: continue
        last=keys[-1]
        if not re.search(r"(?<![A-Za-z0-9_])"+re.escape(last)+r"(?![A-Za-z0-9_])",blob):
            res[f.name].append(".".join(p))
for k,v in res.items(): print(k,len(v),v[:40])
