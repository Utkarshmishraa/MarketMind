// T-3877 (17 Nov 2026 in session, 11:13 IST: News › Insights said 'Your names: No open position, holding or idea today'
// while Trades listed 8 open legs, News 6 holdings and Ideas 7 ready): the served mood read had no names (ai's watch
// list came back empty). An empty read says it could not read your names and why; the positions, holdings and today's
// ideas the other pages read are still listed; never "no open position". A full read still lists the names.
// Fails on the old code: an empty read with watch_names OK always said 'No open position, holding or idea today.'
// SIMULATED reads.
import {describe, expect, it} from 'vitest';
import {insightsCards} from '../components/mood/insights-model';

const MINE = {positions: ['RELIANCE', 'NIFTY'], holdings: ['SBIN', 'ITC'], ideas: ['TCS', 'SBIN']};
const stock = symbol => ({symbol, kind: 'stock', parts: [{key: 'news', name: 'News flow', reading: 0, reason: 'no story',
  facts: {stories: 0, by_class: {}, tone: {}, window_hours: 24}}]});
const yours = (model, mine) => insightsCards({indices: [], extracted: [], news_flow: null, ...model}, mine).find(c => c.id === 'your-names');
const rows = c => Object.fromEntries(c.rows.map(r => [r.label, r.value]));

describe('T-3877 News › Insights "Your names"', () => {
  it('a watch answer with names lists them', () => {
    const c = yours({stocks: [stock('SBIN'), stock('TCS')], watch_names: 'OK'}, MINE);
    expect(c.na).toBe('');
    expect(rows(c)['Nothing new']).toBe('2: SBIN, TCS');
    expect(rows(c)['Not in this read']).toBe('RELIANCE, ITC');   // the index position is not a company name
    expect(rows(c)['Mood read']).toBeUndefined();
  });

  it('an empty watch answer while you hold names: says it could not read them and lists yours, never "no open position"', () => {
    const c = yours({stocks: [], watch_names: 'OK'}, MINE);
    expect(c.na).toBe('');
    expect(rows(c)['Mood read']).toBe('Could not read your names: the watch list came back empty.');
    expect(rows(c)['Not in this read']).toBe('RELIANCE, SBIN, ITC, TCS');
    expect(rows(c)['With news of their own']).toBeUndefined();   // no "none in 24 h" for names that were not read
    expect(JSON.stringify(c)).not.toMatch(/No open position/);
  });

  // T-4050 reopened (live 19 Nov 2026: 'Not in this read' was a wall of 60 to 91 symbols, most of them today's ideas)
  it('names every stock you hold or trade that the read misses; the ideas past the first few are a count', () => {
    const ideas = Array.from({length: 12}, (_, i) => `IDEA${i + 1}`);
    const c = yours({stocks: [stock('TCS')], watch_names: 'OK'}, {positions: ['RELIANCE'], holdings: ['SBIN', 'ITC'], ideas: ['TCS', ...ideas]});
    // old: 'RELIANCE, SBIN, ITC, IDEA1, ... IDEA12' (every one of them)
    expect(rows(c)['Not in this read']).toBe('RELIANCE, SBIN, ITC, IDEA1, IDEA2, IDEA3, IDEA4, IDEA5, IDEA6, IDEA7, IDEA8 and 4 more of today’s ideas');
  });

  it('an empty or failed watch answer with no names read elsewhere still says it could not read them', () => {
    expect(yours({stocks: [], watch_names: 'OK'}, {}).na).toBe('Could not read your names: the watch list came back empty.');
    expect(yours({stocks: [], watch_names: 'UNAVAILABLE'}, {}).na).toBe('Could not read your names: the watch list did not answer.');
    expect(JSON.stringify(yours({stocks: [], watch_names: 'OK'}, {}))).not.toMatch(/No open position/);
  });
});
