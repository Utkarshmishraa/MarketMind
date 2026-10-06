cd /tmp/N/base/mia
export PYTHONPATH=/tmp/N/base/mia
for t in 10:00 14:50 15:20 00:05; do
  echo "== fake IST $t"; /opt/marketmind/mia/.venv/bin/python /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/clock_probe.py $t 2>&1 | grep -E "passed|failed|^FAILED" | head -12
done
