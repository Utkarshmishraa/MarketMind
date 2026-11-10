'use client';
// Owner 9 Nov 2026 ("refactor, not change"): a family's long run by market trend, the loss filters and the real option
// prices, moved back from backtest-screens.js familyCards and BacktestScreens.jsx FamilyDetail (deleted in the 9 Nov
// Backtest rebuild) onto the new family detail. Every figure is the server's (the Families tab row: by_regime, and its
// recent block: loss_filter, real_option; core/ideas/backtest_summary.py); this file only words and draws them.
import {trendWord} from '@/lib/ui-core/nifty-plan.js';
import {moneyOrUnknown} from './model';
import own from './BacktestScreens.module.css';

const list = v => (Array.isArray(v) ? v : []);
const regimeName = code => (trendWord(code).known ? trendWord(code).text : 'Trend not known');
const count = n => Number(n || 0).toLocaleString('en-IN');
const fewWord = f => (f?.enough === false ? ' · too few to judge' : '');

// the old teaching lines (backtesting/teaching.js LEARN), one under each part
export const TREND_HELP = Object.freeze({
  regime: 'Market trend is the NIFTY daily trend at the previous close. A family that only loses in one trend is a rule '
    + 'question for that trend, not a reason to switch the family off.',
  lossFilter: 'The three loss filters (market agrees, cost share, late cut-off) hold back ideas before they reach you. '
    + 'If the held-back trades would have lost more than the kept ones, the filters are doing their job.',
  realOption: 'Real option prices exist only for contracts Kite still lists (about the last 2-3 months). The long run '
    + 'prices options with a model, so the real-option sample is the closest to what you would have paid.',
});

/** {regimes: [{key, text}], lossFilter: text | null, realOption: text | null} of one family row (old familyCards). */
export function familyTrend(raw, recentHead) {
  const ok = recentHead?.state === 'OK' ? recentHead : null;
  const win = ok?.windows || {};
  const recent = ok ? raw?.recent || null : null;
  const lf = recent?.loss_filter, real = recent?.real_option;
  return {
    regimes: list(raw?.by_regime).map(g => ({key: g.regime, text: `${regimeName(g.regime)}: ${moneyOrUnknown(g.expectancy_rs)} per trade · ${count(g.trades)} trades`})),
    lossFilter: !ok ? null : lf
      ? `Last ${lf.sessions} sessions: the loss filters held back ${count(lf.filtered_trades)} trades that would have made ${moneyOrUnknown(lf.filtered_expectancy_rs)} each; without the filters the average would be ${moneyOrUnknown(lf.old_rule?.expectancy_rs)} per trade.`
      : `Last ${win['60']?.sessions ?? 60} sessions: the loss filters held back no trade of this idea type.`,
    realOption: !ok ? null : real
      ? `${count(real.trades)} trades on real option prices, ${moneyOrUnknown(real.expectancy_rs)} each${fewWord(real)}.`
      : 'No trade on real option prices yet.',
  };
}

export default function FamilyTrend({raw, recent}) {
  const c = familyTrend(raw, recent);
  return <>
    {c.regimes.length ? <><h3 className={own.sub}>Long run by market trend</h3>
      <ul className={own.list} data-testid="backtest-regimes">{c.regimes.map(g => <li key={g.key} className={own.line}>{g.text}</li>)}</ul>
      <p className={own.line}>{TREND_HELP.regime}</p></> : null}
    {c.lossFilter ? <><h3 className={own.sub}>Loss filters</h3><p className={own.line} data-testid="backtest-loss-filter">{c.lossFilter}</p>
      <p className={own.line}>{TREND_HELP.lossFilter}</p></> : null}
    {c.realOption ? <><h3 className={own.sub}>Real option prices</h3><p className={own.line} data-testid="backtest-real-option">{c.realOption}</p>
      <p className={own.line}>{TREND_HELP.realOption}</p></> : null}
  </>;
}
