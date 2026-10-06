cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
WPREFIX=v STAGE=1 OUTFILE=/tmp/N/results_stage1_ik.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 1 I01,I02,I03,I04,I05,I06,I07,K01,K02,K03,PL1,PL2,PL3 > /tmp/N/run_ik.log 2>&1
cp /tmp/N/results_stage1_ik.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage1_ik.jsonl
cat /tmp/N/run_ik.log
