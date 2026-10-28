import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import stock from './fixtures/t2082-oct27-stock.json';
const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');
const now = Date.parse('2026-10-27T11:05:00+05:30');
const row = (item, ideas = []) => R.buildDesk({monitor: {view: 'desk', config: {}, active: [], waiting: [], alerts: [],
  queue: {items: [item]}}, ideas, history: []}, {now}).rows.find(r => r.key === `q:${item.event_id}`);
describe('T-2084 trigger history and below-entry copy agree', () => {
  it('the live-shaped triggered stock below entry waits for entry again', () => {
    const r = row(stock);
    expect(r.line2).toContain('triggered 09:30');
    expect(r.notTriggered).toBe('Below entry now - wait for 2,094.10 (share price)');
  });
  it('a pending trigger keeps not-triggered wording without inferring a past trigger from price', () => {
    const r = row({...stock, payload: {...stock.payload, event_type: 'IDEA'}}, [
      {idea_id: stock.payload.idea_id, status: 'PENDING', events: [{type: 'IDEA', at: stock.event_at}]}]);
    expect(r.line2).toContain('trigger set');
    expect(r.notTriggered).toBe('Not triggered — do not buy below 2,094.10 (share price)');
  });
  it('does not show a below-entry warning at entry or without a quote', () => {
    expect(row({...stock, equity_quote: {ltp: stock.payload.price}}).notTriggered).toBe('');
    expect(row({...stock, equity_quote: null}).notTriggered).toBe('');
  });
});
