import json
d=json.load(open('cov.json'))['files']
want=['orchestrator/ideas/risk_gate.py','orchestrator/risk.py','orchestrator/ideas/picks.py','orchestrator/ideas/early_exit.py','signal_engine/rules.py','signal_engine/outcomes.py','orchestrator/ideas/liquidity.py','orchestrator/risk_budget.py','orchestrator/option_guide.py','orchestrator/alert_budget.py','orchestrator/pipeline.py','orchestrator/candles.py','orchestrator/indicators.py','orchestrator/ideas/staged.py','orchestrator/ideas/router.py','orchestrator/reward_risk.py','insight_data/signals.py','insight_data/options.py','orchestrator/ideas/service.py','orchestrator/ideas/lifecycle.py','orchestrator/decision_engine.py','orchestrator/forecast.py','orchestrator/regime.py','telegram_bot/api.py','market_observability/client.py','batch_scheduler/cli.py','replay_lab/staged_replay.py','replay_lab/outcomes.py','replay_lab/backtest/engine.py','replay_lab/backtest/stats.py','replay_lab/baseline.py']
fs={k.replace(chr(92),'/'):v for k,v in d.items()}
for w in want:
    v=fs.get(w)
    if not v: print(w,'NOT IN REPORT'); continue
    s=v['summary']; print(f"{w:45s} lines {s['percent_covered']:5.1f}%  stmts {s['num_statements']:4d} missing {s['missing_lines']:4d}  branch {100*s['covered_branches']/max(1,s['num_branches']):5.1f}%")
v=fs['orchestrator/pipeline.py']; print('pipeline missing', v['missing_lines'])
print(sorted(k for k in fs if k.startswith(('telegram','market_obs','batch'))))
