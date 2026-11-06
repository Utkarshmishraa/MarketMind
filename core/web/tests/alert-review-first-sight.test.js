// Alert review 6 Nov 2026 (findings 1 and 2): a setup saved before a strike passed its quote check says so instead of reading as
// an index-levels row, an idea that failed the loss filters at posting reads "Not taken: <why>", and its cancellation reads
// NOT TAKEN, not CANCELLED. Fails on the old code. Every payload is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');

const NOW = Date.parse('2026-11-09T05:00:00Z');
const rowsOf = src => R.entryWaitRows({queueWatch: [], ideas: [], taken: new Set(), ...src}, {now: NOW, limits: {}, indices: [], quoteLimit: 60});

describe('first sight with no strike yet', () => {
  it('names the setup and says why there is no strike and no premium', () => {
    const item = {event_id: 'w1', category: 'WATCHLIST', event_at: '2026-11-09T04:32:00Z', symbol: 'RVNL',
      payload: {idea_id: 'i1', event_type: 'WATCHLIST', symbol: 'RVNL', contract: null,
        detail: {level: 300, spot: 299, option_type: 'PE', strike_pending: {text: 'No live option quote yet, so no strike is chosen and no premium is shown'}}}};
    const [row] = rowsOf({queueWatch: [item]});
    expect(row.name).toBe('RVNL PE setup');
    expect(row.sub).toContain('no premium is shown');
    expect(row.line2).toContain('no strike is chosen');
    expect(row.lvl).toContain('trigger');
  });

  it('an index-levels row is unchanged', () => {
    const item = {event_id: 'w2', category: 'INDEX_PLAN', event_at: '2026-11-09T04:32:00Z', symbol: 'NIFTY',
      payload: {event_type: 'INDEX_PLAN', symbol: 'NIFTY', contract: null, detail: {}}};
    const [row] = rowsOf({queueWatch: [{...item, category: 'WATCHLIST', payload: {...item.payload, event_type: 'WATCHLIST'}}]});
    expect(row.name).toBe('NIFTY levels');
    expect(row.line2).toBe('');
  });
});

describe('not taken at posting', () => {
  const idea = {idea_id: 'i2', status: 'PENDING', kind: 'OPTION', family: 'STAGED_BREAKDOWN', symbol: 'DIVISLAB', opened_session: '2026-11-09', entry: 50,
    contract: {tradingsymbol: 'DIVISLAB26NOV6000PE', option_type: 'PE'}, events: [{type: 'IDEA', at: '2026-11-09T04:31:00Z'}],
    silent_reasons: {not_taken: {reason: 'not_taken', why: 'round-trip cost of a T1 exit is 20% of the T1 reward (limit 7.5%)'}}};

  it('the waiting row says why', () => {
    const [row] = rowsOf({ideas: [idea]});
    expect(row.desk.reason).toContain('Not taken: round-trip cost');
  });

  it('a cancelled idea whose filter failed reads NOT TAKEN; an invalidated one stays CANCELLED', () => {
    const stage = events => R.ideaStage({idea_id: 'i3', status: 'CANCELLED', kind: 'OPTION', events}).label;
    expect(stage([{type: 'IDEA_CANCELLED', at: 'x', detail: {reason: 'LOSS_FILTER'}}])).toBe('NOT TAKEN');
    expect(stage([{type: 'IDEA_CANCELLED', at: 'x', detail: {reason: 'UNDERLYING_INVALIDATION'}}])).toBe('CANCELLED');
  });
});
