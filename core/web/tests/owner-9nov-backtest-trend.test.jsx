// Owner 9 Nov 2026 ("refactor, not change"; restore every lost feature): a Backtest family's detail shows again its long
// run by market trend, the loss filters and the real option prices (from the served Families row: by_regime and its
// recent block). Old behaviour (9 Nov rebuild): the new family detail had none of the three. SIMULATED rows, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import FamilyTrend, {familyTrend} from '../components/backtesting/family-trend.jsx';

const RECENT = {state: 'OK', windows: {20: {sessions: 20}, 60: {sessions: 60}}};
const RAW = {by_regime: [{regime: 'UP', expectancy_rs: 410, trades: 120}, {regime: 'DOWN', expectancy_rs: -150, trades: 80}],
  recent: {loss_filter: {sessions: 60, filtered_trades: 14, filtered_expectancy_rs: -320, old_rule: {expectancy_rs: 95}},
    real_option: {trades: 9, expectancy_rs: 210, enough: false}}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('Backtest family detail: trend, loss filters, real option prices (owner 9 Nov: restored)', () => {
  it('words each part from the served row', () => {
    const c = familyTrend(RAW, RECENT);
    expect(c.regimes).toHaveLength(2);
    expect(c.regimes[0].text).toMatch(/per trade · 120 trades$/);
    expect(c.lossFilter).toContain('held back 14 trades');
    expect(c.lossFilter).toContain('without the filters the average would be');
    expect(c.realOption).toBe('9 trades on real option prices, +₹210 each · too few to judge.');
  });

  it('draws the three parts; without the recent block it shows the long run by trend only', () => {
    const html = renderToStaticMarkup(<FamilyTrend raw={RAW} recent={RECENT} />);
    for (const id of ['backtest-regimes', 'backtest-loss-filter', 'backtest-real-option']) expect(html).toContain(`data-testid="${id}"`);
    expect(text(html)).toContain('Long run by market trend');
    const only = renderToStaticMarkup(<FamilyTrend raw={RAW} recent={{state: 'UNAVAILABLE'}} />);
    expect(only).toContain('data-testid="backtest-regimes"');
    expect(only).not.toContain('data-testid="backtest-loss-filter"');
    expect(familyTrend({recent: {}}, RECENT).lossFilter).toBe('Last 60 sessions: the loss filters held back no trade of this idea type.');
    expect(familyTrend({recent: {}}, RECENT).realOption).toBe('No trade on real option prices yet.');
  });
});
