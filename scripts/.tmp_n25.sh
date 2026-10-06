cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
WPREFIX=u STAGE=2 OUTFILE=/tmp/N/results_stage2_rr.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 2 RR2,IS1,IS2,IS3,IS4,IS5 > /tmp/N/run_rr2.log 2>&1
cp /tmp/N/results_stage2_rr.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage2_rr.jsonl
cat /tmp/N/run_rr2.log
