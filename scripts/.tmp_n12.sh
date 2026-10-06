cp /tmp/N/results_stage1.jsonl /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/results_stage1.jsonl
cd /tmp/N/base/mia; PYTHONPATH=/tmp/N/base/mia /opt/marketmind/mia/.venv/bin/python /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/clock_probe.py 10:00 2>&1 | tail -8
