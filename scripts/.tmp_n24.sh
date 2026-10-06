cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
IDS=RR1,RR2,RR3,RR4,RR5,IS1,IS2,IS3,IS4,IS5
WPREFIX=v STAGE=1 OUTFILE=/tmp/N/results_stage1_rr.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 2 $IDS > /tmp/N/run_rr.log 2>&1
cp /tmp/N/results_stage1_rr.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage1_rr.jsonl
cat /tmp/N/run_rr.log
