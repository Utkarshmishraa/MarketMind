cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
python3 - <<'PY'
p="/tmp/N/base/mia/orchestrator/indicators.py"
s=open(p,encoding="utf-8",errors="replace").read()
print("CRLF" if "\r\n" in s else "LF", s.count("if len(candles) < period:\n        return None\n    closes"), s.count("if len(candles) < period:\n        return None"))
PY
WPREFIX=u STAGE=2 OUTFILE=/tmp/N/results_stage2_ik.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 1 I01,I03,I04,I06,I07,K01,K03,PL1,PL2,PL3 > /tmp/N/run_ik2.log 2>&1
cp /tmp/N/results_stage2_ik.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage2_ik.jsonl
cat /tmp/N/run_ik2.log
