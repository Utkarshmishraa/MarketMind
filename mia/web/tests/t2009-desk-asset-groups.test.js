// T-2009 (owner 26 Oct: the Desk mixed stock and option buying ideas in one list): every Desk lane lists Options first,
// then Stocks, as two groups with their own counts. Fails on the old code: a lane had no `groups` and its rows kept one
// mixed order (an approved stock idea was also counted as an option: waitingRow had no segment). Every payload is SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');

export const NOW = Date.parse('2026-10-26T11:41:58+05:30');
const at = hm => new Date(Date.parse(`2026-10-26T${hm}:00+05:30`)).toISOString();
const optionCard = (id, sym, hm) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(hm),
  payload: {idea_id: id, event_type: 'ACTIVATED', symbol: sym, side: 'BUY', price: 100,
    contract: {tradingsymbol: `${sym}26O2725300CE`, exchange: 'NFO', display_name: `${sym} OCT 25300 CE (SIMULATED)`, underlying: sym}}});
const stockCard = (id, sym, hm) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', event_at: at(hm),
  payload: {idea_id: id, event_type: 'ACTIVATED', symbol: sym, side: 'BUY', kind: 'EQUITY', price: 1400}});
// one mixed source: My trades = 1 option + 1 stock position; Ready to take = option card, stock card (stock first by time)
// and an approved stock idea waiting for your buy
export const MIXED = {
  monitor: {view: 'desk', as_of: at('11:41'), config: {}, alerts: [],
    active: [
      {key: 'P1', position_id: 'P1', tradingsymbol: 'NIFTY26O2725200CE', name: 'NIFTY OCT 25200 CE (SIMULATED)', exchange: 'NFO', side: 'BUY',
        option_type: 'CE', quantity: 75, avg_price: 118.6, ltp: 121.4, opened_at: at('11:12')},
      {key: 'P2', position_id: 'P2', tradingsymbol: 'TCS', name: 'TCS (SIMULATED)', exchange: 'NSE', side: 'BUY', quantity: 10, avg_price: 3400, ltp: 3410, opened_at: at('11:20')},
    ],
    waiting: [{key: 'W1', idea_id: 'I-W1', tradingsymbol: 'INFY', approved_at: at('11:30'), lapse_at: at('15:15')}],
    queue: {items: [stockCard('I-S1', 'RELIANCE', '11:38'), optionCard('I-O1', 'NIFTY', '11:35')], blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}},
  ideas: [{idea_id: 'I-W1', symbol: 'INFY', kind: 'EQUITY', status: 'ACTIVE', side: 'BUY', entry: 1500, opened_session: '2026-10-26', entry_at: at('11:30')}],
  history: [],
  session: null,
};

const lane = (desk, id) => desk.lanes.find(l => l.id === id);
const counts = l => Object.fromEntries(l.groups.map(g => [g.id, g.total]));

describe('T-2009 Desk lanes split into Options and Stocks', () => {
  it('reads a row\'s group from its segment', () => {
    expect(R.assetOf({segment: 'FNO'})).toBe('option');
    expect(R.assetOf({segment: 'STOCK'})).toBe('stock');
    expect(R.assetOf({segment: 'equity'})).toBe('stock');
    expect(R.ASSET_GROUPS.map(g => [g.title, g.label])).toEqual([['Options', 'Option'], ['Stocks', 'Stock']]);
  });

  it('every lane has the two groups, Options first, and its rows follow the groups', () => {
    const desk = R.buildDesk(MIXED, {now: NOW});
    for (const l of desk.lanes) {
      expect(l.groups.map(g => g.id)).toEqual(['option', 'stock']);
      expect(l.rows.map(r => r.key)).toEqual(l.groups.flatMap(g => g.rows.map(r => r.key)));
      expect(l.groups.reduce((n, g) => n + g.total, 0)).toBe(l.total);
    }
    expect(counts(lane(desk, 'active'))).toEqual({option: 1, stock: 1});
    expect(lane(desk, 'active').groups[1].rows.map(r => r.positionId)).toEqual(['P2']);
    const decide = lane(desk, 'decide');
    expect(counts(decide)).toEqual({option: 1, stock: 2});
    expect(decide.groups[0].rows.map(r => r.ideaId)).toEqual(['I-O1']);
    expect(decide.groups[1].rows.map(r => r.ideaId).sort()).toEqual(['I-S1', 'I-W1']);
    expect(counts(lane(desk, 'watch'))).toEqual({option: 0, stock: 0});
  });

  it('an approved stock idea waiting for your buy is a Stock row on NSE', () => {
    const row = R.buildDesk(MIXED, {now: NOW}).lanes.flatMap(l => l.rows).find(r => r.ideaId === 'I-W1');
    expect([row.segment, row.exchange]).toEqual(['STOCK', 'NSE']);
  });
});
