cd /tmp && export MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data
T=/mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/J
P=/opt/marketmind/mia/.venv/bin/python
( time $P $T/rerun.py baseline 0 2026-07-01 1 > $T/out_baseline_win.jsonl ) 2> $T/out_baseline_win.log &
( time $P $T/rerun.py causal_path 0 2026-07-01 1 > $T/out_causal_win.jsonl ) 2> $T/out_causal_win.log &
( time $P $T/rerun.py baseline 0 "" 8 > $T/out_baseline_long8.jsonl ) 2> $T/out_baseline_long8.log &
wait
