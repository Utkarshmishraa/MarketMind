// T-3728 reopened (live 19 Nov 2026, Option chain): for the first ~5 s after a page load the header strip read 'Prices not
// readable yet' and 'not recorded' for every index, a loading state that read like a data fault. Until the index read has
// answered, a row says it is being read (never 'not recorded'); a failed first read is still 'reading' inside a short
// grace after the page started, and 'not readable' only when it stays unanswered. Fixed clock, no pixels.
// Fails on the old code: every row was notRecorded and the first failure was 'unreadable' at once.
import {describe, expect, it} from 'vitest';
import {FIRST_READ_GRACE_MS, indicesView} from '../components/shell/market-panel.js';

const now = Date.parse('2026-11-19T11:00:00+05:30');

describe('the strip before its first index read has answered', () => {
  it('no index says not recorded while nothing has been read', () => {
    const v = indicesView({indices: null, startedAt: now - 1000}, now, {id: 'SESSION'});
    expect(v.state).toBe('loading');
    expect(v.rows.length).toBeGreaterThan(3);
    for (const r of v.rows) {
      expect(r.notRecorded, r.name).toBeUndefined();
      expect(r.last).toBe('—');
    }
    expect(v.rows[0].title).toBe(`${v.rows[0].name}: reading the price`);
    expect(v.warn).toBe('');
  });

  it('a failed first read inside the grace is still reading; past it, not readable', () => {
    const early = indicesView({indices: null, indicesError: 'Index feed unavailable', startedAt: now - 3000}, now, {id: 'SESSION'});
    expect(early).toMatchObject({state: 'loading', warn: ''});
    const late = indicesView({indices: null, indicesError: 'Index feed unavailable', startedAt: now - FIRST_READ_GRACE_MS - 1000}, now, {id: 'SESSION'});
    expect(late).toMatchObject({state: 'unreadable', warn: 'Prices not readable yet'});
    for (const r of late.rows) expect(r.notRecorded).toBeUndefined();
  });

  it('once the read has answered, an index with no price is still not recorded', () => {
    const at = new Date(now - 5000).toISOString();
    const body = {indices: [{symbol: 'NIFTY', last: 22687.65, percent_change: -0.54, timestamp: at}], vix: {current: 15.76, percent_change: 0.51},
      orchestrator: {observed_at: at}};
    const v = indicesView({indices: body, context: {staleSeconds: 60}, startedAt: now - 20000}, now, {id: 'SESSION'});
    expect(v.rows.some(r => r.notRecorded === true)).toBe(true);
  });
});
