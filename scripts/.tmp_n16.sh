cd /tmp/N/base/mia
export PYTHONPATH=/tmp/N/pylib:/tmp/N/base/mia
export COVERAGE_FILE=/tmp/N/.coverage
/opt/marketmind/mia/.venv/bin/python -m coverage run --branch --source=orchestrator,signal_engine,trade_tracker,insight_data,replay_lab,batch_scheduler,market_observability,telegram_bot -m pytest orchestrator/tests signal_engine/tests trade_tracker/tests insight_data/tests -q -p no:cacheprovider -W ignore --no-header > /tmp/N/cov_run.log 2>&1
/opt/marketmind/mia/.venv/bin/python -m coverage json -o /tmp/N/cov.json -q
cp /tmp/N/cov.json /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/N/cov.json
tail -3 /tmp/N/cov_run.log
