cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
WPREFIX=v STAGE=1 OUTFILE=/tmp/N/results_stage1_rt.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 1 RT1,RT2,RT3,RT4 > /tmp/N/run_rt.log 2>&1
cp /tmp/N/results_stage1_rt.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage1_rt.jsonl
cat /tmp/N/run_rt.log
