// Research results card: a served label never shows a ticket id, a family key or a register slug.
import {describe, expect, it} from 'vitest';
import {plainServed, plainLine, edgeModel} from '../components/backtesting/works-model.js';
import {screenTokens} from '../lib/ui-core/plain-words.js';

describe('Research results card: served words are plain', () => {
  it('drops ticket ids, family keys and register slugs', () => {
    const raw = ['EMA 9 crosses EMA 21 (the T-3249 index rule, unchanged)', 'TRIAL_NIFTY_ORB60 PE', 'Retune (live My strategy dema-10-20-15-breakdown)',
      'Retune (research-status My strategy owner-p1-index-calls-late)', 'FAST TUNED VARIANT; every try counted in Holm / BH'];
    for (const t of raw) expect(screenTokens(plainServed(t))).toEqual([]);
    expect(plainServed('TRIAL_NIFTY_ORB60 PE')).not.toMatch(/ORB60|TRIAL_/);
    expect(plainLine('EMA 9 (the T-3249 index rule, unchanged) day')).not.toMatch(/T-3249/);
    expect(plainServed('Retune (live My strategy dema-10-20-15-breakdown)')).toBe('Retune (My strategy dema 10 20 15 breakdown)');
  });
  it('edge-search items are cleaned', () => {
    const m = edgeModel({groups: [{code: 'X', title: 'x', count: 1, items: [{key: 'k', name: 'TRIAL_BANKNIFTY_ST30 CE', conclusion: 'waiting (T-3500)', why: 'ok'}]}]});
    expect(JSON.stringify(m)).not.toMatch(/TRIAL_|T-3500/);
  });
});
