// T-3182: a Test-a-day run far from live said only "finished". Its warnings come first in the row's sentence.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const run = over => ({runs: [{run_id: 'r1', session: '2026-11-04', state: 'DONE',
  summary: {status: 'CLEAR', alerts: 5, watch_only: 1, diff: null, warnings: [], ...over}}]});
const text = body => REVIEW.testDayView(body, {}, true).rows[0].text;

describe('test a day row', () => {
  it('says the warning before anything else', () => {
    const line = text(run({warnings: ['far from live: 5 alerts in this replay against 186 live']}));
    expect(line).toContain('finished · far from live: 5 alerts');
    expect(line.indexOf('far from live')).toBeLessThan(line.indexOf('5 alerts ·') === -1 ? line.length : line.lastIndexOf('5 alerts'));
  });
  it('T-3186: says the gaps in plain words, and that no data was lost', () => {
    const line = text(run({data_gaps: {plain: 'no data lost; 179 stocks never on the stream'}}));
    expect(line).toContain('no data lost; 179 stocks never on the stream');
    expect(line).not.toContain('data complete');
  });
  it('stays as it was without a warning, also for an older report that has none', () => {
    expect(text(run({}))).toContain('finished · 5 alerts');
    expect(text(run({warnings: undefined}))).toContain('finished · 5 alerts');
  });
});
