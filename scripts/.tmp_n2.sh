nproc; du -sh /tmp/N/base/mia; free -m | head -2; cd /tmp/N/base/mia; ls orchestrator/tests | wc -l
grep -lE "ideas.picks|import picks|ideas import.*picks" orchestrator/tests/*.py | head
sed -n 150,163p orchestrator/ideas/liquidity.py; ls replay_lab; grep -rl "replay_lab.outcomes\|replay_lab import outcomes" --include=*.py . | head
