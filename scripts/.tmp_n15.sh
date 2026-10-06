cd /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N
IDS=$(python3 - <<'PY'
import json
print(",".join(json.loads(l)["id"] for l in open("/tmp/N/results_stage1.jsonl") if json.loads(l)["result"]=="SURVIVED"))
PY
)
echo $IDS
STAGE=2 OUTFILE=/tmp/N/results_stage2.jsonl /opt/marketmind/mia/.venv/bin/python mutate.py 3 $IDS > /tmp/N/run2.log 2>&1
cp /tmp/N/results_stage2.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage2.jsonl
tail -3 /tmp/N/run2.log
