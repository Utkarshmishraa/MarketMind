rm -rf /tmp/N/o1; mkdir -p /tmp/N/o1; cp -r /tmp/N/base/mia/signal_engine /tmp/N/o1/signal_engine
sed -i 's/if adverse >= 1.0:/if adverse > 1.0:/' /tmp/N/o1/signal_engine/outcomes.py
grep -c "adverse > 1.0" /tmp/N/o1/signal_engine/outcomes.py
cd /tmp/N/o1; PYTHONPATH=/tmp/N/o1 /opt/marketmind/mia/.venv/bin/python /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/oracle_outcomes.py 20000 2>&1 | tail -3
