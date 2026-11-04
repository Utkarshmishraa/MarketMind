// T-2341 (KT-5 learning track): the Learn notes of Backtest › Idea families, shown only while the shell's Learn mode is
// on (header ? menu; components/shell/learn.js readLearn). Education about reading a backtest, never advice: the owner
// decides every trade. Sources: config/backtest.yaml gate_cache.development_only, validation.yaml split.holdout_fraction
// (D 5 Oct: the most recent 25% of sessions is the holdout), risk.yaml backtest_gate min_trades / min_sessions,
// T-1006 loss filters, D-011 (the backtest gate is advisory).

export const LEARN = {
  longRun: 'Why the long run hardly moves: it holds only the development sessions, about ten years of them. Each new '
    + 'session goes to the holdout, the untouched check, so one more day changes the long run by a fraction of a rupee. '
    + 'Watch the last 20 and 60 sessions to see what the newest days did.',
  recent: 'A recent window is small. Below the certification minimum (trades and sessions, risk.yaml backtest_gate) a '
    + 'good or bad run can be luck: read it as a direction to watch, not as proof.',
  regime: 'Market trend is the NIFTY daily trend at the previous close. A family that only loses in one trend is a rule '
    + 'question for that trend, not a reason to switch the family off.',
  lossFilter: 'The three loss filters (market agrees, cost share, late cut-off) hold back ideas before they reach you. '
    + 'If the held-back trades would have lost more than the kept ones, the filters are doing their job.',
  realOption: 'Real option prices exist only for contracts Kite still lists (about the last 2-3 months). The long run '
    + 'prices options with a model, so the real-option sample is the closest to what you would have paid.',
  advisory: 'The backtest verdict is advisory (an owner decision): it is shown on every card and never holds one back. Replay data, '
    + 'not live results.',
};
