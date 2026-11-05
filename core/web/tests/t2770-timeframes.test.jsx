// T-2770 (owner 5 Nov: "are we still only backtesting 5 minute?"): Backtest > Tuning and Paper > Performance show the
// strategy matrix by timeframe (tuning.by_timeframe / performance by_timeframe, core/ideas/tuning_progress.py) with a
// timeframe column, labelled MODELLED / RESEARCH, the live idea types' re-sampled rows named as live idea types.
// Behaviour on a fixed server body (no fetch, no pixels). Fails on the old code: no timeframe rows anywhere.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {timeframeModel, tuningModel} from '../components/backtesting/tuning-progress.js';
import {TimeframeTable} from '../components/backtesting/TuningProgress.jsx';

const BLOCK = {label: 'MODELLED / RESEARCH', note: 'the live idea cards keep their own 5-minute evidence',
  timeframes: [{timeframe: '30m', source: 'nightly 2026-11-05', variants: 40, promising: 3, supported: 0},
    {timeframe: 'D', source: 'study 2026-11-05', variants: 30, promising: 0, supported: 0}],
  rows: [
    {timeframe: '30m', variant: 'NIFTY BANK|ST(7,4)|30m', family: 'ST', live_family: false, status: 'PROMISING',
      selection_r: 0.18, oos_r: 0.05, trades: 900, oos_trades: 400, source: 'nightly 2026-11-05', label: 'MODELLED / RESEARCH'},
    {timeframe: '30m', variant: 'LIVE|STAGED_BREAKOUT CE|30m', family: 'LIVE STAGED_BREAKOUT CE', live_family: true,
      status: 'NOT PROVEN', selection_r: -0.1, oos_r: -0.2, trades: 3000, oos_trades: 1200, source: 'nightly 2026-11-05', label: 'MODELLED / RESEARCH'},
    {timeframe: 'D', variant: 'NIFTY 50|PDH|D', family: 'PDH', status: 'NOT PROVEN', selection_r: 0.01, oos_r: -0.02,
      trades: 300, oos_trades: 100, source: 'study 2026-11-05'}]};

describe('the strategy matrix by timeframe', () => {
  it('names each row by its timeframe, a live idea type as one, and keeps the research label', () => {
    const tf = timeframeModel(BLOCK);
    expect(tf.rows.map(r => r.timeframe)).toEqual(['30 min', '30 min', 'daily']);
    expect(tf.rows[0].what).toBe('NIFTY BANK · ST(7,4)');
    expect(tf.rows[1].live).toBe(true);
    expect(tf.rows[1].what).toBe('Live idea type: Staged breakout CE');
    expect(tf.rows[0].status).toBe('Paper test');
    expect(tf.label).toBe('MODELLED / RESEARCH');
    expect(tf.counts[0]).toContain('3 of 40 worth a paper test');
    expect(timeframeModel({rows: []})).toBeNull();
  });

  it('the Tuning so far card has a By timeframe row and the table has a timeframe column', () => {
    const v = tuningModel({tuning: {nights: {}, decisions: {}, families: [], studies: [], by_timeframe: BLOCK, live_cards: 'x'}});
    const row = v.rows.find(r => r.key === 'by-timeframe');
    expect(row.value).toBe('2 timeframes');
    expect(row.sentence).toMatch(/^MODELLED \/ RESEARCH/);
    const html = renderToStaticMarkup(<TimeframeTable tf={v.timeframes} />);
    expect(html).toContain('>Timeframe<');
    expect([...html.matchAll(/data-timeframe="([^"]+)"/g)].map(m => m[1])).toEqual(['30 min', '30 min', 'daily']);
    expect(html).toContain('MODELLED / RESEARCH');
    expect(renderToStaticMarkup(<TimeframeTable tf={null} />)).toBe('');
  });

  it('the forward paper candidate is watch only, never ready to take', () => {
    const fc = {trial: 'T-2770', start: '2026-11-05', ready_to_take: false, sessions: 2, trades: 2, net_per_trade: 90,
      label: 'PAPER TRIAL / SIMULATED · RESEARCH: watch only, never ready to take', rule: 'NIFTY BANK Supertrend(7,4) flip on 30-minute bars'};
    const v = tuningModel({tuning: {nights: {}, decisions: {}, families: [], studies: [], forward_candidate: fc}});
    const row = v.rows.find(r => r.key === 'forward-candidate');
    expect(row.value).toBe('Watch only');
    expect(row.sentence).toContain('never shows as ready to take');
    expect(row.sentence).toContain('+₹90 per trade');   // the shared money helper, never "Rs 90"
    expect(row.sentence).not.toMatch(/\bRs\b/);
    const odd = tuningModel({tuning: {nights: {}, decisions: {}, families: [], studies: [], forward_candidate: {...fc, ready_to_take: true}}});
    expect(odd.rows.find(r => r.key === 'forward-candidate')).toBeUndefined();   // a "ready" body is never shown as one
  });
});
