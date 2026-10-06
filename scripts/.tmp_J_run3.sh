cd /tmp && export MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data
T=/mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/J
( time /opt/marketmind/mia/.venv/bin/python $T/model_vs_real.py 150 ) > $T/model_vs_real.out.txt 2>&1
