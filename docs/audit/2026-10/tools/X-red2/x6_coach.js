// Red team 2, attack X6: coach.js pure layer. Run: node D:/Projects/MarketMind/docs/audit/2026-10/tools/X-red2/x6_coach.js
// X6a: a card whose backtest is a LOSING one (n 120, Target 1 first 22%, expectancy -0.4R, CI excludes break-even)
//      gets checklist backtest = 'pass' (green) because backtestFacts() only tests n > 0 (coach.js:21-28).
// X6b: a pick in status ACTIVE (the board following an untaken pick) is coached as stage ENTERED
//      ("Entered: track the open trade") although the user holds nothing (coach.js stageFor 'pick').
const coach = require('D:/Projects/MarketMind/mia/orchestrator/dashboard/coach.js');
const item = {backtest: {primary: 'L1', layers: {L1: {symbol: {development: {n: 120, t1_rate: 0.22, expectancy: -0.4, ci_high: 0.29}}}}}};
const out = coach.evaluateChecklist({item, levels: {}, limits: {}});
console.log(JSON.stringify({case: 'X6a-losing-backtest', backtest: out.backtest}));
console.log(JSON.stringify({case: 'X6b-pick-ACTIVE', stage: coach.stageFor('pick', {status: 'ACTIVE'}),
  stage_triggered: coach.stageFor('pick', {status: 'TRIGGERED'})}));
