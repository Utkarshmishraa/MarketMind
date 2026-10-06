for i in 0 1 2; do cp /tmp/N/base/mia/orchestrator/ideas/risk_gate.py /tmp/N/w$i/mia/orchestrator/ideas/risk_gate.py; diff -rq /tmp/N/base/mia /tmp/N/w$i/mia -x __pycache__ -x '*.pyc' | head -3; done
grep -v '"module": "risk_gate"' /tmp/N/results_stage1.jsonl > /tmp/N/r.tmp && mv /tmp/N/r.tmp /tmp/N/results_stage1.jsonl
wc -l /tmp/N/results_stage1.jsonl
cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
STAGE=1 /opt/marketmind/mia/.venv/bin/python mutate.py 3 > /tmp/N/run1b.log 2>&1
cp /tmp/N/results_stage1.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage1.jsonl
tail -30 /tmp/N/run1b.log
