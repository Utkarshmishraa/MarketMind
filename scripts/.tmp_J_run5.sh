cd /tmp && export MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data
T=/mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/J
P=/opt/marketmind/mia/.venv/bin/python
( time $P $T/rerun.py horizon1 0 2026-07-01 1 > $T/out_horizon1_win.jsonl ) 2> $T/out_horizon1_win.log &
( time $P $T/rerun.py vol130 0 2026-07-01 1 > $T/out_vol130_win.jsonl ) 2> $T/out_vol130_win.log &
wait
