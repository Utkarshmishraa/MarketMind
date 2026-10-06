set -e
mkdir -p /tmp/N && rm -rf /tmp/N/base && mkdir -p /tmp/N/base
git -c safe.directory='*' -C /mnt/d/Projects/MarketMind archive c2a4309 | tar -x -C /tmp/N/base
cd /tmp/N/base/mia
(time /opt/marketmind/mia/.venv/bin/python -m pytest orchestrator/tests signal_engine/tests -q -p no:cacheprovider -x -q 2>&1 | tail -8) 2>&1
