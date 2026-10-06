cd /tmp/N/base/mia
python3 - <<'PY'
s=open("orchestrator/indicators.py",encoding="utf-8",errors="replace").read()
i=s.find("def ema(")
print(repr(s[i:i+200]))
r=open("orchestrator/ideas/router.py",encoding="utf-8").read()
print(r.count("if len(reason) < minimum:"), [l.strip() for l in r.splitlines() if "minimum" in l][:6])
PY
